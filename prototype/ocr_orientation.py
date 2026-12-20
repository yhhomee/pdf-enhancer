"""Retain the reading direction that pinned RapidOCR 3.10 otherwise discards."""
import numpy as np
from rapidocr import RapidOCR
from rapidocr.main import RapidOCRError
from rapidocr.utils.process_img import apply_vertical_padding, map_boxes_to_original
from .geometry import quad_axis, quad_basis


def reading_rotation(box, classification, threshold: float) -> int:
    """Clockwise reading axis in O, matching crop rot90 + the applied 180 flip."""
    q = np.asarray(box, dtype=float)
    width = int(max(np.linalg.norm(q[0]-q[1]), np.linalg.norm(q[2]-q[3])))
    height = int(max(np.linalg.norm(q[0]-q[3]), np.linalg.norm(q[1]-q[2])))
    if width <= 0 or height <= 0:
        raise ValueError('Degenerate OCR crop for direction mapping')
    label, score = classification
    if label not in {'0','180'} or not np.isfinite(float(score)) or not 0 <= float(score) <= 1:
        raise ValueError('Invalid OCR orientation classifier result')
    rotation = quad_axis(q) + (90 if height/width >= 1.5 else 0)
    if label == '180' and float(score) > threshold:
        rotation += 180
    return rotation % 360


class OrientedRapidOCR(RapidOCR):
    def detect_and_crop(self, img, op_record):
        # Mirror RapidOCR 3.10's detector stage, filtering before it constructs
        # OpenCV perspective crops or computes reading directions.
        self.detection_warnings = []
        detector = self._load_det_model()
        if self.cfg.Global.use_vertical_padding:
            img, op_record = apply_vertical_padding(img, op_record, self.width_height_ratio, self.min_height)
        else:
            op_record['padding_1'] = {'top': 0, 'left': 0}
        result = detector(img)
        if result.boxes is None:
            raise RapidOCRError("The text detection result is empty")
        keep = []
        for index, quad in enumerate(result.boxes):
            if quad_basis(quad) is None:
                self.detection_warnings.append(f'OCR detection {index+1}: skipped degenerate box before recognition')
            else:
                keep.append(index)
        if not keep:
            raise RapidOCRError("The text detection result is empty after geometry filtering")
        result.boxes = result.boxes[keep]
        return self.crop_text_regions(img, result.boxes), result

    def build_final_output(self, ori_img, det_res, cls_res, rec_res, cropped_img_list, op_record):
        records = []
        if det_res.boxes is not None and rec_res.txts is not None:
            n = len(det_res.boxes)
            classifications = cls_res.cls_res if self.cfg.Global.use_cls else [('0', 0.0)] * n
            if classifications is None or len(classifications) != n or len(rec_res.txts) != n or len(rec_res.scores) != n:
                raise ValueError('OCR orientation/detection/recognition count mismatch')
            mapped = map_boxes_to_original(det_res.boxes.copy(), op_record, *ori_img.shape[:2])
            for box, mapped_box, text, score, classification in zip(
                    det_res.boxes, mapped, rec_res.txts, rec_res.scores, classifications):
                rotation = reading_rotation(box, classification, float(self.cfg.Cls.cls_thresh))
                records.append((mapped_box.copy(), text, float(score), rotation, float(classification[1])))
        result = super().build_final_output(ori_img, det_res, cls_res, rec_res, cropped_img_list, op_record)
        if not hasattr(result, 'txts'):
            return result
        result.rotations_cw, result.orientation_scores = [], []
        index = 0
        if result.boxes is not None and result.txts is not None:
            for box, text, score in zip(result.boxes, result.txts, result.scores):
                # Parent filters empty and low-confidence records but retains order.
                # Text+score disambiguate identical detection boxes removed earlier.
                while index < len(records):
                    mapped_box, original_text, original_score, rotation, orientation_score = records[index]
                    index += 1
                    if np.array_equal(box, mapped_box) and text == original_text and float(score) == original_score:
                        result.rotations_cw.append(rotation)
                        result.orientation_scores.append(orientation_score)
                        break
                else:
                    raise ValueError('Cannot associate OCR direction with retained detection')
        return result
