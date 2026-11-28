from math import isqrt

from sqlalchemy import Connection, text

from .inputs import Pickup, Vessel


_DISTANCE_SQUARED = """
    (x_m - :x)::bigint * (x_m - :x) + (y_m - :y)::bigint * (y_m - :y)
"""
_ELIGIBLE = """
    SELECT vessel_id, x_m, y_m, travel_budget_m,
           position <-> point(CAST(:x AS float8), CAST(:y AS float8)) AS distance_m,
           (""" + _DISTANCE_SQUARED + """) AS distance_squared_m2
    FROM dispatch_vessels
    WHERE zone = :zone AND status = 'available'
      AND capacity_kg >= :load AND draft_cm + :clearance <= :depth
      AND vessel_id <> ALL(CAST(:reserved AS text[]))
      AND 4 * (""" + _DISTANCE_SQUARED + """) <= travel_budget_m::bigint * travel_budget_m
"""
_NEAREST = _ELIGIBLE + """
    ORDER BY position <-> point(CAST(:x AS float8), CAST(:y AS float8))
    LIMIT :nearest_count
"""
_EXPAND_BOUNDARY = _ELIGIBLE + """
      AND position <@ box(
          point(:west_m, :south_m),
          point(:east_m, :north_m)
      )
      AND (""" + _DISTANCE_SQUARED + """) <= :boundary_squared_m2
"""


def create_spatial_index(connection: Connection, vessels: list[Vessel]) -> None:
    connection.execute(text("DROP TABLE IF EXISTS dispatch_vessels"))
    connection.execute(text("""
        CREATE TEMP TABLE dispatch_vessels (
            vessel_id text PRIMARY KEY, zone text NOT NULL, status text NOT NULL,
            capacity_kg integer NOT NULL, draft_cm integer NOT NULL, travel_budget_m integer NOT NULL,
            x_m integer NOT NULL, y_m integer NOT NULL, position point NOT NULL
        ) ON COMMIT DROP
    """))
    connection.execute(text("""
        INSERT INTO dispatch_vessels VALUES (
            :vessel_id, :zone, :status, :capacity_kg, :draft_cm, :travel_budget_m,
            :x_m, :y_m, point(:x_m, :y_m)
        )
    """), [vessel.model_dump() for vessel in vessels])
    connection.execute(text("CREATE INDEX dispatch_position_gist ON dispatch_vessels USING gist (position)"))
    connection.execute(text("ANALYZE dispatch_vessels"))
    # Small demonstration snapshots otherwise often favor a sequential table scan.
    connection.execute(text("SET LOCAL enable_seqscan = off"))


def nearest_candidates(
    connection: Connection,
    pickup: Pickup,
    clearance_cm: int,
    nearest_count: int,
    reserved: set[str],
) -> tuple[list[dict], list[str]]:
    parameters = {
        "x": pickup.x_m, "y": pickup.y_m, "zone": pickup.zone,
        "load": pickup.load_kg, "depth": pickup.depth_cm, "clearance": clearance_cm,
        "reserved": sorted(reserved), "nearest_count": nearest_count,
    }
    explain = connection.execute(text("EXPLAIN (COSTS OFF) " + _NEAREST), parameters)
    plan = [row[0].strip() for row in explain]
    rows = connection.execute(text(_NEAREST), parameters).mappings().all()
    if len(rows) == nearest_count:
        # Geometrically equal distances can differ in their floating-point representation.
        boundary_squared = max(row["distance_squared_m2"] for row in rows)
        radius_ceiling = 1 + isqrt(boundary_squared - 1) if boundary_squared else 0
        parameters.update(
            boundary_squared_m2=boundary_squared,
            west_m=pickup.x_m - radius_ceiling,
            south_m=pickup.y_m - radius_ceiling,
            east_m=pickup.x_m + radius_ceiling,
            north_m=pickup.y_m + radius_ceiling,
        )
        rows = connection.execute(text(_EXPAND_BOUNDARY), parameters).mappings().all()
    return [dict(row) for row in rows], plan
