from collections import Counter

from .inputs import Pickup, Vessel


def rejection_counts(
    pickup: Pickup,
    vessels: list[Vessel],
    clearance_cm: int,
    reserved: set[str],
) -> dict[str, int]:
    counts = Counter()
    for vessel in vessels:
        dx = vessel.x_m - pickup.x_m
        dy = vessel.y_m - pickup.y_m
        if vessel.zone != pickup.zone:
            counts["outside_zone"] += 1
        elif vessel.status != "available":
            counts["out_of_service"] += 1
        elif vessel.vessel_id in reserved:
            counts["already_assigned"] += 1
        elif vessel.capacity_kg < pickup.load_kg:
            counts["insufficient_capacity"] += 1
        elif vessel.draft_cm + clearance_cm > pickup.depth_cm:
            counts["insufficient_depth"] += 1
        elif 4 * (dx * dx + dy * dy) > vessel.travel_budget_m ** 2:
            counts["insufficient_range"] += 1
    return dict(sorted(counts.items()))
