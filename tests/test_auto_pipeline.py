from pathlib import Path

import cv2
import numpy as np

from wuwatcg_assistant.automatic import CardCalibration, MotionDetector
from wuwatcg_assistant.catalog import CardCatalog
from wuwatcg_assistant.recognition import RecognitionEngine, decode_image


def test_changed_region_recognizes_new_card_and_ignores_unchanged_neighbor() -> None:
    assets = Path(__file__).resolve().parents[1] / "assets" / "cards"
    catalog = CardCatalog.load(assets)
    first = catalog.by_code("BP01-050")
    second = catalog.by_code("BP01-049")
    engine = RecognitionEngine(CardCatalog((first, second)))
    engine.build_index()
    first_image = decode_image(first.variants[0].image_path)
    height = round(first_image.shape[0] * 150 / first_image.shape[1])
    first_image = cv2.resize(first_image, (150, height))
    second_image = cv2.resize(decode_image(second.variants[0].image_path), (150, height))
    before = np.full((480, 800, 3), 35, dtype=np.uint8)
    before[100 : 100 + height, 40:190] = first_image
    manual = engine.recognize(before, (115.0, 150.0))
    assert manual.is_confident
    calibration = CardCalibration.from_polygon(manual.primary.polygon, (800, 480))
    detector = MotionDetector(calibration)
    detector.update(before, 0)
    detector.update(before, 0.6)

    after = before.copy()
    after[100 : 100 + height, 500:650] = second_image
    assert detector.update(after, 1).state == "moving"
    event = detector.update(after, 1.6)
    assert len(event.regions) == 1
    result = engine.recognize(
        after,
        None,
        region=event.regions[0],
        card_size=calibration.card_size,
        change_mask=event.change_mask,
    )
    assert result.is_confident
    assert result.primary.card.code == second.code
    # Cropping must preserve camera coordinates in the returned polygon.
    assert abs(min(point[0] for point in result.primary.polygon) - 500) < 10

    # The same difference after removing that card must not select the old card
    # elsewhere, even if both positions lie within the proposed ROI.
    whole_view = ((0.0, 0.0), (800.0, 0.0), (800.0, 480.0), (0.0, 480.0))
    removed = engine.recognize(
        before,
        None,
        region=whole_view,
        card_size=calibration.card_size,
        change_mask=event.change_mask,
    )
    assert removed.primary is None
