"""Confirmation tests: they need a reachable PostgreSQL database.

Run from ``backend`` with ``DATABASE_URL`` pointing at a disposable database::

    DATABASE_URL=postgresql+psycopg://user@/db?host=/tmp pytest -q tests
"""

import os
import threading
from uuid import uuid4

import pytest
from sqlalchemy import select, text

os.environ.setdefault("COMPOSE_PROJECT_NAME", "xuzhe-03-spatial-dispatch")
os.environ.setdefault("JWT_SECRET", "test-signing-secret-at-least-32-characters")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("DEMO_PASSWORD", "Xuzhe-lab-2026")
os.environ.setdefault("SEED_DEMO", "false")
if "DATABASE_URL" not in os.environ:
    pytest.skip("DATABASE_URL is required for dispatch tests", allow_module_level=True)

from src.database import engine  # noqa: E402
from src.encoding import now_ms  # noqa: E402
from src.models import dispatch_orders, dispatches, inputs, metadata, users  # noqa: E402
from src.repositories.audit import record  # noqa: E402
from src.services import dispatch as service  # noqa: E402


ACTOR = "operator@test.local"


@pytest.fixture(autouse=True)
def clean_database():
    metadata.drop_all(engine)
    metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(users.insert().values(
            email=ACTOR, role="operator", password_hash="0:0",
        ))
    yield
    metadata.drop_all(engine)


def vessel(vessel_id, x, y, zone="N", **extra):
    return {
        "vessel_id": vessel_id, "zone": zone, "x_m": x, "y_m": y,
        "status": "available", "capacity_kg": 300, "draft_cm": 20,
        "travel_budget_m": 400,
    } | extra


def pickup(pickup_id, x, y, zone="N", **extra):
    return {
        "pickup_id": pickup_id, "zone": zone, "x_m": x, "y_m": y,
        "urgency": 3, "reported_minute": 400, "load_kg": 100, "depth_cm": 100,
    } | extra


def make_batch(vessels, pickups):
    from src.domain.inputs import Payload

    payload = Payload.model_validate({"vessels": vessels, "pickups": pickups}).model_dump(mode="json")
    row = {
        "id": str(uuid4()), "label": "test", "owner": ACTOR, "payload": payload,
        "checksum": "0" * 64, "is_demo": False, "created_at_ms": now_ms(),
    }
    with engine.begin() as connection:
        connection.execute(inputs.insert().values(**row))
    return row


def order_map(dispatch):
    return {order["pickup_id"]: order["vessel_id"] for order in dispatch["orders"]}


def test_later_batch_replans_onto_idle_vessel():
    vessels = [vessel("A", 0, 0), vessel("B", 10, 0)]
    first, created = service.confirm_dispatch(make_batch(vessels, [pickup("X", 0, 0)]), ACTOR)
    second, _ = service.confirm_dispatch(make_batch(vessels, [pickup("Y", 1, 0)]), ACTOR)
    assert created and order_map(first) == {"X": "A"}
    assert order_map(second) == {"Y": "B"}
    assert second["evidence"]["blocked_vessels"] == ["A"]


def test_disjoint_batches_confirm_independently():
    vessels = [vessel("N-1", 0, 0), vessel("S-1", 0, 0, zone="S")]
    north, _ = service.confirm_dispatch(make_batch(vessels, [pickup("NX", 0, 0)]), ACTOR)
    south, _ = service.confirm_dispatch(make_batch(vessels, [pickup("SX", 0, 0, zone="S")]), ACTOR)
    assert north["held_vessels"] == ["N-1"]
    assert south["held_vessels"] == ["S-1"]
    assert "blocked_vessels" not in south["evidence"]


def test_same_batch_retry_returns_original_dispatch():
    batch = make_batch([vessel("A", 0, 0)], [pickup("X", 0, 0)])
    original, created = service.confirm_dispatch(batch, ACTOR)
    retry, again = service.confirm_dispatch(batch, ACTOR)
    assert created and not again
    assert retry["id"] == original["id"]
    assert retry["checksum"] == original["checksum"]
    with engine.connect() as connection:
        assert connection.execute(select(text("count(*)")).select_from(dispatches)).scalar() == 1


def test_failure_leaves_nothing_and_retry_commits_whole_batch(monkeypatch):
    batch = make_batch(
        [vessel("A", 0, 0), vessel("B", 30, 0)],
        [pickup("P1", 0, 0, urgency=5), pickup("P2", 30, 0, urgency=1)],
    )

    def boom(*_args, **_kwargs):
        raise RuntimeError("committed audit failed")

    original = service.record
    monkeypatch.setattr(service, "record", boom)
    with pytest.raises(RuntimeError):
        service.confirm_dispatch(batch, ACTOR)
    monkeypatch.setattr(service, "record", original)

    with engine.connect() as connection:
        assert connection.execute(select(text("count(*)")).select_from(dispatches)).scalar() == 0
        assert connection.execute(select(text("count(*)")).select_from(dispatch_orders)).scalar() == 0

    dispatch, created = service.confirm_dispatch(batch, ACTOR)
    assert created and order_map(dispatch) == {"P1": "A", "P2": "B"}


def test_return_releases_only_this_dispatch():
    vessels = [vessel("A", 0, 0), vessel("B", 10, 0), vessel("C", 20, 0)]
    first, _ = service.confirm_dispatch(make_batch(vessels, [pickup("X", 0, 0)]), ACTOR)
    second, _ = service.confirm_dispatch(make_batch(vessels, [pickup("Y", 0, 0)]), ACTOR)
    service.return_vessels(first["id"], ACTOR)
    assert service.read_dispatch(first["id"])["held_vessels"] == []
    assert service.read_dispatch(second["id"])["held_vessels"] == ["B"]
    released = service.read_dispatch(first["id"])["orders"]
    assert [order["status"] for order in released] == ["returned"]
    assert released[0]["vessel_id"] == "A"  # the order record survives the release


def test_returned_vessel_becomes_available_to_another_batch():
    vessels = [vessel("A", 0, 0)]
    first, _ = service.confirm_dispatch(make_batch(vessels, [pickup("X", 0, 0)]), ACTOR)
    service.return_vessels(first["id"], ACTOR)
    later, _ = service.confirm_dispatch(make_batch(vessels, [pickup("Y", 0, 0)]), ACTOR)
    assert later["held_vessels"] == ["A"]


def test_concurrent_shared_vessel_books_only_once():
    vessels = [vessel("A", 0, 0)]
    batches = [make_batch(vessels, [pickup(f"P{i}", 0, 0)]) for i in range(8)]
    results = []

    def work(batch):
        results.append(service.confirm_dispatch(batch, ACTOR))

    threads = [threading.Thread(target=work, args=(batch,)) for batch in batches]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    holders = [result[0]["held_vessels"] for result in results]
    assert sum(1 for held in holders if held) == 1
    with engine.connect() as connection:
        live = connection.execute(text(
            "SELECT count(*) FROM dispatch_orders WHERE reserved_vessel_id IS NOT NULL"
        )).scalar()
    assert live == 1


def test_concurrent_same_batch_creates_one_dispatch():
    batch = make_batch([vessel("A", 0, 0)], [pickup("X", 0, 0)])
    results = []

    def work():
        results.append(service.confirm_dispatch(batch, ACTOR))

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len({result[0]["id"] for result in results}) == 1
    assert sum(1 for _, created in results if created) == 1
