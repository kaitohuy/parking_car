"""Two-stage ALPR pipeline: Vehicle Detection (YOLO/ONNX) + Rule-Based Plate Preprocessing + OCR."""

import os
import re
import time
from dataclasses import dataclass
from typing import List, Optional, Tuple
import cv2
import numpy as np
from ultralytics import YOLO

try:
    import easyocr
    HAS_EASYOCR = True
except ImportError:
    HAS_EASYOCR = False

TARGET_CLASSES = {2: "Car", 5: "Bus", 7: "Truck"}
VN_PLATE_REGEX = re.compile(r"[0-9]{2}[A-Z]{1,2}[0-9]{4,5}")


@dataclass
class DetectionResult:
    vehicle_type: str
    confidence: float
    bbox: Tuple[int, int, int, int]
    plate_text: str


class ALPRPipeline:
    def __init__(self, model_path: str, conf_threshold: float = 0.35) -> None:
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"Model file not found: {model_path}")
        self.model = YOLO(model_path)
        self.conf_threshold = conf_threshold
        self.ocr_reader = easyocr.Reader(["en"], gpu=False, verbose=False) if HAS_EASYOCR else None

    @staticmethod
    def extract_plate_candidate_roi(vehicle_crop: np.ndarray) -> np.ndarray:
        """Rule-based preprocessing to locate and enhance license plate region."""
        h, w = vehicle_crop.shape[:2]
        # Focus on lower 60% of detected vehicle where plates typically reside
        roi = vehicle_crop[int(h * 0.35):h, :]
        if roi.size == 0:
            return vehicle_crop

        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        filtered = cv2.bilateralFilter(gray, 9, 75, 75)
        clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
        enhanced = clahe.apply(filtered)

        edges = cv2.Canny(enhanced, 50, 150)
        contours, _ = cv2.findContours(edges, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
        contours = sorted(contours, key=cv2.contourArea, reverse=True)[:10]

        for cnt in contours:
            peri = cv2.arcLength(cnt, True)
            approx = cv2.approxPolyDP(cnt, 0.03 * peri, True)
            if len(approx) == 4:
                x, y, cw, ch = cv2.boundingRect(approx)
                aspect = cw / float(max(ch, 1))
                if 1.2 <= aspect <= 5.0 and cw > 40 and ch > 15:
                    plate_crop = enhanced[y:y + ch, x:x + cw]
                    return cv2.adaptiveThreshold(
                        plate_crop, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 15, 4
                    )

        return enhanced

    def read_plate_text(self, vehicle_crop: np.ndarray) -> str:
        """Run OCR on preprocessed plate ROI and normalize against VN plate pattern."""
        if self.ocr_reader is None or vehicle_crop.size == 0:
            return "N/A"

        processed = self.extract_plate_candidate_roi(vehicle_crop)
        texts = self.ocr_reader.readtext(processed, detail=0, paragraph=True)
        raw = "".join(texts).upper()
        cleaned = re.sub(r"[^A-Z0-9]", "", raw)
        match = VN_PLATE_REGEX.search(cleaned)
        if match:
            return match.group(0)
        return cleaned[:10] if len(cleaned) >= 5 else "UNREADABLE"

    def process_frame(self, frame: np.ndarray, run_ocr: bool = True) -> Tuple[List[DetectionResult], float]:
        t0 = time.perf_counter()
        results = self.model(frame, imgsz=320, conf=self.conf_threshold, verbose=False)
        detections: List[DetectionResult] = []

        for box in results[0].boxes:
            cls_id = int(box.cls[0])
            conf = float(box.conf[0])
            if cls_id not in TARGET_CLASSES or conf < self.conf_threshold:
                continue

            x1, y1, x2, y2 = map(int, box.xyxy[0])
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(frame.shape[1], x2), min(frame.shape[0], y2)

            plate_text = "DETECTED"
            if run_ocr:
                crop = frame[y1:y2, x1:x2]
                plate_text = self.read_plate_text(crop)

            detections.append(
                DetectionResult(
                    vehicle_type=TARGET_CLASSES[cls_id],
                    confidence=conf,
                    bbox=(x1, y1, x2, y2),
                    plate_text=plate_text,
                )
            )

        infer_ms = (time.perf_counter() - t0) * 1000.0
        return detections, infer_ms
