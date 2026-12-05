"""Small horizontal crate placements for paired MuJoCo evaluations."""

BASKET_SHIFTS_MM = {
    "A": {"red": [3, -2, 0], "blue": [-2, 1, 0]},
    "B": {"red": [-3, 2, 0], "black": [2, -1, 0]},
}


def shift_baskets(station, profile):
    offsets = BASKET_SHIFTS_MM[profile]
    for basket in station["baskets"]:
        if basket["name"] in offsets:
            basket["position_m"] = [
                position + shift / 1000
                for position, shift in zip(basket["position_m"], offsets[basket["name"]], strict=True)
            ]
    return offsets
