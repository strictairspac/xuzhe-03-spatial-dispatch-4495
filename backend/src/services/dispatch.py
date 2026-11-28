from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from src.constants import Action
from src.database import engine
from src.domain.eligibility import eligible_vessel_ids
from src.domain.engine import compute_with_connection
from src.domain.inputs import Payload
from src.encoding import checksum, new_id, now_ms
from src.models import dispatch_orders, dispatches
from src.repositories.audit import record
from src.repositories.dispatches import find_by_batch, live_holds, read_orders

# Confirmation serializes on the candidate vessels a batch could touch. Every
# transaction takes its advisory locks in sorted order, so batches that share a
# candidate queue up while batches with disjoint candidates proceed together.
_LOCK = text("SELECT pg_advisory_xact_lock(hashtextextended(:vessel_id, 0))")


def candidate_vessels(payload: Payload) -> list[str]:
    candidates = set()
    for pickup in payload.pickups:
        candidates |= eligible_vessel_ids(pickup, payload.vessels, payload.clearance_cm)
    return sorted(candidates)


def _present(connection, row) -> dict:
    evidence = row["evidence"]
    orders = read_orders(connection, row["id"])
    return {
        "id": row["id"],
        "batch_id": row["batch_id"],
        "run_id": row["run_id"],
        "actor": row["actor"],
        "checksum": row["checksum"],
        "created_at_ms": row["created_at_ms"],
        "assigned": evidence["assigned"],
        "unassigned": evidence["unassigned"],
        "evidence": evidence,
        "orders": [
            {
                "pickup_id": order["pickup_id"],
                "ordinal": order["ordinal"],
                "vessel_id": order["vessel_id"],
                "zone": order["zone"],
                "distance_squared_m2": order["distance_squared_m2"],
                "distance_m": order["distance_m"],
                "round_trip_budget_after_m": order["round_trip_budget_after_m"],
                "travel_budget_m": order["travel_budget_m"],
                "status": "held" if order["reserved_vessel_id"] else "returned",
                "released_at_ms": order["released_at_ms"],
            }
            for order in orders
        ],
        "held_vessels": sorted(
            order["reserved_vessel_id"] for order in orders if order["reserved_vessel_id"]
        ),
    }


def read_dispatch(dispatch_id: str):
    with engine.connect() as connection:
        row = connection.execute(
            dispatches.select().where(dispatches.c.id == dispatch_id)
        ).mappings().first()
        return _present(connection, row) if row else None


def find_dispatch_for_batch(batch_id: str):
    with engine.connect() as connection:
        row = find_by_batch(connection, batch_id)
        return _present(connection, row) if row else None


def list_dispatches(limit: int, offset: int) -> list[dict]:
    query = (
        dispatches.select()
        .order_by(dispatches.c.created_at_ms.desc(), dispatches.c.id.desc())
        .limit(limit).offset(offset)
    )
    with engine.connect() as connection:
        rows = connection.execute(query).mappings().all()
        return [
            {key: row[key] for key in (
                "id", "batch_id", "run_id", "actor", "checksum", "created_at_ms",
            )}
            | {
                "assigned": row["evidence"]["assigned"],
                "unassigned": row["evidence"]["unassigned"],
            }
            for row in rows
        ]


def _insert(connection, batch_id: str, run_id: str | None, actor: str, payload: Payload):
    # One batch confirms once. The batch lock serializes retries even when the
    # batch has no candidate vessels to lock below.
    connection.execute(_LOCK, {"vessel_id": f"batch:{batch_id}"})
    candidates = candidate_vessels(payload)
    # Deterministic lock order keeps concurrent confirmations from deadlocking.
    for vessel_id in candidates:
        connection.execute(_LOCK, {"vessel_id": vessel_id})

    existing = find_by_batch(connection, batch_id)
    if existing:
        return _present(connection, existing), False

    # Only vessels actually held now need to be excluded; the engine replans the
    # whole batch against those idle-vessel constraints.
    blocked = live_holds(connection, candidates)
    evidence = compute_with_connection(connection, payload, blocked)

    row = {
        "id": new_id(), "batch_id": batch_id, "run_id": run_id, "actor": actor,
        "checksum": checksum(evidence), "evidence": evidence, "created_at_ms": now_ms(),
    }
    connection.execute(dispatches.insert().values(**row))
    orders = []
    for ordinal, item in enumerate(evidence["dispatch"]):
        chosen = item["chosen"]
        if chosen is None:
            continue
        orders.append({
            "dispatch_id": row["id"], "pickup_id": item["pickup_id"], "ordinal": ordinal,
            "vessel_id": chosen["vessel_id"], "zone": _zone(payload, item["pickup_id"]),
            "distance_squared_m2": chosen["distance_squared_m2"],
            "distance_m": chosen["distance_m"],
            "round_trip_budget_after_m": chosen["round_trip_budget_after_m"],
            "travel_budget_m": chosen["travel_budget_m"],
            "reserved_vessel_id": chosen["vessel_id"], "released_at_ms": None,
        })
    if orders:
        connection.execute(dispatch_orders.insert(), orders)
    record(connection, actor, Action.DISPATCH, row["id"])
    return _present(connection, find_by_batch(connection, batch_id)), True


def _zone(payload: Payload, pickup_id: str) -> str:
    return next(pickup.zone for pickup in payload.pickups if pickup.pickup_id == pickup_id)


def confirm_dispatch(batch: dict, actor: str, run_id: str | None = None) -> tuple[dict, bool]:
    """Confirm a batch once. Returns the stored result and whether it is new.

    Re-confirming the same batch with a different trial dispatch returns the
    original result untouched; the batch, not the run, is the unit of idempotency.
    """
    payload = Payload.model_validate(batch["payload"])
    try:
        with engine.begin() as connection:
            return _insert(connection, batch["id"], run_id, actor, payload)
    except IntegrityError:
        # A concurrent confirmation for the same batch inserted first. Nothing
        # was half-committed: dispatches and their orders share one transaction.
        with engine.connect() as connection:
            existing = find_by_batch(connection, batch["id"])
            if existing is None:
                raise
            return _present(connection, existing), False


def return_vessels(dispatch_id: str, actor: str, vessel_ids: list[str] | None = None) -> dict | None:
    """Release the occupation held by this dispatch only.

    Released orders keep their record; only the live hold is cleared, so another
    batch may then claim the vessel while returning never touches other batches.
    """
    with engine.begin() as connection:
        row = connection.execute(
            dispatches.select().where(dispatches.c.id == dispatch_id)
        ).mappings().first()
        if row is None:
            return None
        held = [order["reserved_vessel_id"] for order in read_orders(connection, dispatch_id)
                if order["reserved_vessel_id"]]
        # Same lock order as confirmation, so releasing serializes with a batch
        # that is about to claim one of these vessels.
        for vessel_id in sorted(held):
            connection.execute(_LOCK, {"vessel_id": vessel_id})
        statement = dispatch_orders.update().where(
            dispatch_orders.c.dispatch_id == dispatch_id,
            dispatch_orders.c.reserved_vessel_id.is_not(None),
        )
        if vessel_ids is not None:
            statement = statement.where(dispatch_orders.c.vessel_id.in_(vessel_ids))
        released = connection.execute(statement.values(
            released_at_ms=now_ms(), reserved_vessel_id=None,
        )).rowcount
        if released:
            record(connection, actor, Action.RETURN, dispatch_id)
        return _present(connection, row)
