from sqlalchemy import (
    JSON, BigInteger, Boolean, Column, Float, ForeignKey, Index, Integer, MetaData, String, Table, Text,
    UniqueConstraint,
)


metadata = MetaData()
users = Table(
    "users", metadata,
    Column("email", String(160), primary_key=True),
    Column("role", String(16), nullable=False),
    Column("password_hash", String(256), nullable=False),
)
inputs = Table(
    "input_batches", metadata,
    Column("id", String(36), primary_key=True),
    Column("label", String(100), nullable=False),
    Column("owner", String(160), ForeignKey("users.email"), nullable=False),
    Column("checksum", String(64), nullable=False),
    Column("payload", JSON, nullable=False),
    Column("is_demo", Boolean, nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
)
runs = Table(
    "runs", metadata,
    Column("id", String(36), primary_key=True),
    Column("input_id", String(36), ForeignKey("input_batches.id"), nullable=False),
    Column("actor", String(160), ForeignKey("users.email"), nullable=False),
    Column("status", String(16), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    Column("finished_at_ms", BigInteger),
    Column("attempts", Integer, nullable=False),
    Column("claim", String(36)),
    Column("lease_at_ms", BigInteger),
    Column("error", Text),
    Index("runs_claim_order", "status", "created_at_ms"),
)
results = Table(
    "run_evidence", metadata,
    Column("run_id", String(36), ForeignKey("runs.id"), primary_key=True),
    Column("checksum", String(64), nullable=False),
    Column("evidence", JSON, nullable=False),
)
dispatches = Table(
    "dispatches", metadata,
    Column("id", String(36), primary_key=True),
    Column("batch_id", String(36), ForeignKey("input_batches.id"), nullable=False),
    Column("run_id", String(36), ForeignKey("runs.id")),
    Column("actor", String(160), ForeignKey("users.email"), nullable=False),
    Column("checksum", String(64), nullable=False),
    Column("evidence", JSON, nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    UniqueConstraint("batch_id", name="dispatches_batch_id_key"),
)
dispatch_orders = Table(
    "dispatch_orders", metadata,
    Column("dispatch_id", String(36), ForeignKey("dispatches.id"), primary_key=True),
    Column("pickup_id", String(40), primary_key=True),
    Column("ordinal", Integer, nullable=False),
    Column("vessel_id", String(40), nullable=False),
    Column("zone", String(40), nullable=False),
    Column("distance_squared_m2", BigInteger, nullable=False),
    Column("distance_m", Float, nullable=False),
    Column("round_trip_budget_after_m", Float, nullable=False),
    Column("travel_budget_m", Integer, nullable=False),
    # Non-null only while this order still holds the vessel. Release clears it,
    # so the unique constraint keeps at most one live hold per vessel while
    # still letting the released order stay on the record.
    Column("reserved_vessel_id", String(40)),
    Column("released_at_ms", BigInteger),
    UniqueConstraint("reserved_vessel_id", name="dispatch_orders_live_vessel_key"),
    Index("dispatch_orders_dispatch", "dispatch_id", "ordinal"),
)
audits = Table(
    "audit_events", metadata,
    Column("id", String(36), primary_key=True),
    Column("actor", String(160), ForeignKey("users.email"), nullable=False),
    Column("action", String(24), nullable=False),
    Column("subject", String(36), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    Index("audit_created", "created_at_ms"),
)
