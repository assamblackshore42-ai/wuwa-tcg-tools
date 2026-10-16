from pathlib import Path

import cv2
import numpy as np
import pytest

from wuwatcg_assistant.automatic import CardCalibration, MotionDetector
from wuwatcg_assistant.card_zones import automatic_card_regions, card_zone_rects
from wuwatcg_assistant.catalog import CardCatalog
from wuwatcg_assistant.recognition import RecognitionEngine, decode_image


@pytest.fixture(scope="module")
def indexed_card():
    catalog = CardCatalog.load(Path(__file__).resolve().parents[1] / "assets" / "cards")
    card = catalog.by_code("BP01-050")
    engine = RecognitionEngine(CardCatalog((card,)))
    engine.build_index()
    image = decode_image(card.variants[0].image_path)
    return engine, cv2.resize(image, (100, 140))


@pytest.mark.parametrize(
    "center, expected",
    [
        ((750, 155), True),  # action
        ((170, 235), True),  # concerto
        ((750, 515), True),  # leader
        ((460, 580), True),  # left back
        ((1040, 580), True),  # right back
        ((160, 650), False),  # character deck
        ((1330, 650), False),  # action deck
        ((1330, 325), False),  # trash
        ((310, 600), False),  # gap, with part of the card inside a back zone
    ],
)
def test_motion_and_matching_are_limited_to_play_zones(indexed_card, center, expected):
    engine, image = indexed_card
    regions = automatic_card_regions((1500, 820))
    before = np.full((820, 1500, 3), 35, dtype=np.uint8)
    after = before.copy()
    x, y = center
    after[y - 70 : y + 70, x - 50 : x + 50] = image
    detector = MotionDetector(CardCalibration((1500, 820), (100, 140)), allowed_regions=regions)
    detector.update(before, 0)
    detector.update(before, 0.6)
    detector.update(after, 1)
    observation = detector.update(after, 1.6)
    assert bool(observation.proposals) == expected
    # A broad search crop must still exclude cards outside the allowed zones.
    result = engine.recognize(after, None, allowed_regions=regions)
    assert result.is_confident == expected
    assert bool(result.candidates) == expected
    # Manual recognition remains available even for the excluded areas.
    assert engine.recognize(after, (float(x), float(y))).is_confident


@pytest.mark.parametrize("frame_size", [(1500, 820), (1280, 720), (640, 480), (720, 1280)])
def test_scaled_zone_geometry_matches_video_overlay(qtbot, frame_size):
    from wuwatcg_assistant.ui import VideoWidget

    width, height = frame_size
    widget = VideoWidget()
    qtbot.addWidget(widget)
    widget.resize(900, 700)
    widget.set_frame(np.zeros((height, width, 3), dtype=np.uint8))
    target = widget._target_rect()
    source_zones = card_zone_rects(width, height)
    display_zones = card_zone_rects(target.width(), target.height())
    for (_, source), (_, display) in zip(source_zones, display_zones, strict=True):
        x, y, w, h = source
        assert display == pytest.approx(
            (
                x * target.width() / width,
                y * target.height() / height,
                w * target.width() / width,
                h * target.height() / height,
            )
        )


def test_outside_motion_does_not_invalidate_pending_region():
    regions = automatic_card_regions((1500, 820))
    detector = MotionDetector(CardCalibration((1500, 820), (100, 140)), allowed_regions=regions)
    frame = np.full((820, 1500, 3), 35, dtype=np.uint8)
    detector.update(frame, 0)
    detector.update(frame, 0.6)
    # This neighborhood crosses the trash area, which must not delay a match.
    neighborhood = ((900.0, 100.0), (1450.0, 100.0), (1450.0, 780.0), (900.0, 780.0))
    revision = detector.region_revision(neighborhood)
    frame[255:395, 1280:1380] = 200
    observation = detector.update(frame, 1)
    assert observation.state == "watching"
    assert detector.is_region_still(neighborhood)
    assert detector.region_revision(neighborhood) == revision
