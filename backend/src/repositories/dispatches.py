from sqlalchemy import select

from src.models import dispatch_orders, dispatches


def find_by_batch(connection, batch_id: str):
    """Return the committed dispatch for a batch, if it was already confirmed."""
    return connection.execute(
        select(dispatches).where(dispatches.c.batch_id == batch_id)
    ).mappings().first()


def find_by_id(connection, dispatch_id: str):
    return connection.execute(
        select(dispatches).where(dispatches.c.id == dispatch_id)
    ).mappings().first()


def read_orders(connection, dispatch_id: str):
    query = (
        select(dispatch_orders)
        .where(dispatch_orders.c.dispatch_id == dispatch_id)
        .order_by(dispatch_orders.c.ordinal)
    )
    return [dict(row) for row in connection.execute(query).mappings()]


def live_holds(connection, vessel_ids) -> dict[str, str]:
    """Map each held vessel to the dispatch currently holding it."""
    vessel_ids = list(vessel_ids)
    if not vessel_ids:
        return {}
    query = select(
        dispatch_orders.c.reserved_vessel_id, dispatch_orders.c.dispatch_id
    ).where(dispatch_orders.c.reserved_vessel_id.in_(vessel_ids))
    return {row[0]: row[1] for row in connection.execute(query).all()}
