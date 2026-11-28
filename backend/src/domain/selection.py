from math import sqrt

from .inputs import Pickup


def rank_candidates(pickup: Pickup, candidates: list[dict]) -> list[dict]:
    ranked = []
    for candidate in candidates:
        dx = candidate["x_m"] - pickup.x_m
        dy = candidate["y_m"] - pickup.y_m
        distance_squared = dx * dx + dy * dy
        distance = sqrt(distance_squared)
        # Reconcile index distance evidence with exact integer coordinate arithmetic.
        if candidate["distance_squared_m2"] != distance_squared or abs(candidate["distance_m"] - distance) > 1e-8:
            raise RuntimeError("空间索引距离与船位坐标不一致")
        ranked.append({
            "vessel_id": candidate["vessel_id"],
            "distance_squared_m2": distance_squared,
            "distance_m": round(distance, 3),
            "round_trip_budget_after_m": round(candidate["travel_budget_m"] - 2 * distance, 3),
            "travel_budget_m": candidate["travel_budget_m"],
        })
    return sorted(ranked, key=lambda item: (
        item["distance_squared_m2"], -item["travel_budget_m"], item["vessel_id"]
    ))
