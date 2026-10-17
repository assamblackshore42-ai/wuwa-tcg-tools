"""Shared playmat geometry for overlays and automatic recognition."""

from .recognition import Polygon

# Reference playmat coordinates, viewed from the player's side.
# Keep one common scale so card slots retain their shape on any camera aspect ratio.
CARD_ZONE_LAYOUT: tuple[tuple[str, tuple[float, float, float, float]], ...] = (
    ("zone_concerto", (50, 40, 240, 390)),
    ("zone_character_deck", (50, 520, 220, 260)),
    ("zone_action", (370, 40, 760, 230)),
    ("zone_leader", (645, 320, 210, 390)),
    ("zone_back_left", (350, 385, 220, 395)),
    ("zone_back_right", (930, 385, 220, 395)),
    ("zone_trash", (1220, 205, 220, 240)),
    ("zone_action_deck", (1220, 520, 220, 260)),
)


AUTO_ZONE_KEYS = frozenset(
    {"zone_action", "zone_concerto", "zone_leader", "zone_back_left", "zone_back_right"}
)
DEFAULT_AUTO_ZONE_KEYS = frozenset({"zone_action"})


def card_zone_rects(
    width: float, height: float
) -> tuple[tuple[str, tuple[float, float, float, float]], ...]:
    scale = min(width / 1500, height / 820)
    left = (width - 1500 * scale) / 2
    top = (height - 820 * scale) / 2
    return tuple(
        (key, (left + x * scale, top + y * scale, w * scale, h * scale))
        for key, (x, y, w, h) in CARD_ZONE_LAYOUT
    )


def automatic_card_regions(
    frame_size: tuple[int, int], enabled_zones: frozenset[str] = DEFAULT_AUTO_ZONE_KEYS
) -> tuple[Polygon, ...]:
    """Keep the existing geometry; an empty selection disables all automatic regions."""
    return tuple(
        ((x, y), (x + w, y), (x + w, y + h), (x, y + h))
        for key, (x, y, w, h) in card_zone_rects(*frame_size)
        if key in AUTO_ZONE_KEYS and key in enabled_zones
    )
