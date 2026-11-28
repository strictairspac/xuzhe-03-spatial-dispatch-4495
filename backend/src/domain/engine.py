from collections.abc import Iterable

from sqlalchemy import Connection, Engine

from .eligibility import rejection_counts
from .inputs import Payload
from .selection import rank_candidates
from .spatial_index import create_spatial_index, nearest_candidates


def compute_with_connection(
    connection: Connection,
    payload: Payload,
    blocked: Iterable[str] = (),
) -> dict:
    """按原规则在当前事务内排出一份派单。

    ``blocked`` 是已被其他派单占用的船号。它们与本次调度中已占用的船位同等看待，
    因此后确认的批次会避开这些船、改用空闲船重算。
    """
    blocked = frozenset(blocked)
    pickups = sorted(
        payload.pickups, key=lambda pickup: (-pickup.urgency, pickup.reported_minute, pickup.pickup_id)
    )
    reserved = set(blocked)
    dispatch = []
    chosen_count = 0
    create_spatial_index(connection, payload.vessels)
    for pickup in pickups:
        excluded = rejection_counts(pickup, payload.vessels, payload.clearance_cm, reserved)
        candidates, plan = nearest_candidates(
            connection, pickup, payload.clearance_cm, payload.nearest_limit, reserved
        )
        ranked = rank_candidates(pickup, candidates)
        winner = ranked[0] if ranked else None
        if winner:
            reserved.add(winner["vessel_id"])
            chosen_count += 1
        dispatch.append({
            "pickup_id": pickup.pickup_id,
            "chosen": winner,
            "nearest_candidates": ranked,
            "boundary_tie": len(ranked) > payload.nearest_limit,
            "rejected_vessels": excluded,
            "query_plan": plan,
        })
    evidence = {
        "dispatch": dispatch,
        "assigned": chosen_count,
        "unassigned": len(dispatch) - chosen_count,
    }
    if blocked:
        evidence["blocked_vessels"] = sorted(blocked)
    return evidence


def compute(payload: Payload, db: Engine, blocked: Iterable[str] = ()) -> dict:
    with db.begin() as connection:
        return compute_with_connection(connection, payload, blocked)
