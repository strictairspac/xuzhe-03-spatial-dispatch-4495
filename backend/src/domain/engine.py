from sqlalchemy import Engine

from .eligibility import rejection_counts
from .inputs import Payload
from .selection import rank_candidates
from .spatial_index import create_spatial_index, nearest_candidates


def compute(payload: Payload, db: Engine) -> dict:
    pickups = sorted(
        payload.pickups, key=lambda pickup: (-pickup.urgency, pickup.reported_minute, pickup.pickup_id)
    )
    reserved = set()
    dispatch = []
    with db.begin() as connection:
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
            dispatch.append({
                "pickup_id": pickup.pickup_id,
                "chosen": winner,
                "nearest_candidates": ranked,
                "boundary_tie": len(ranked) > payload.nearest_limit,
                "rejected_vessels": excluded,
                "query_plan": plan,
            })
    return {
        "dispatch": dispatch,
        "assigned": len(reserved),
        "unassigned": len(dispatch) - len(reserved),
    }
