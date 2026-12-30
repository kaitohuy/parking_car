"""Flask MJPEG + ALPR + MQTT Smart Parking Vision Server."""

import glob
import os
import time
import cv2
from flask import Flask, Response, jsonify, render_template

from alpr_pipeline import ALPRPipeline
from database import get_recent_events, init_db, log_vehicle_event
from mqtt_client import BarrierMqttClient

app = Flask(__name__)

# Configuration (override via environment variables)
MQTT_BROKER = os.getenv("MQTT_BROKER", "localhost")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
TOPIC_BARRIER = os.getenv("TOPIC_BARRIER", "parking/hanoi/barrier")
VIDEO_SOURCE = os.getenv("VIDEO_SOURCE", "0")  # "0" for webcam or path to sample_media/

BASE_DIR = os.path.dirname(__file__)
ONNX_MODEL = os.path.join(BASE_DIR, "models", "yolov8n.onnx")
PT_MODEL = os.path.join(BASE_DIR, "models", "yolov8n.pt")
MODEL_PATH = ONNX_MODEL if os.path.exists(ONNX_MODEL) else PT_MODEL

COOLDOWN_TIME = 4.0
SKIP_FRAMES = 3

init_db()
mqtt_client = BarrierMqttClient(MQTT_BROKER, MQTT_PORT, TOPIC_BARRIER)
mqtt_client.connect()
pipeline = ALPRPipeline(MODEL_PATH, conf_threshold=0.35)


def open_frame_source(source: str):
    if os.path.isdir(source):
        files = []
        for ext in ("*.jpg", "*.jpeg", "*.png", "*.bmp"):
            files.extend(glob.glob(os.path.join(source, ext)))
        files.sort()
        if not files:
            return None, []
        return "folder", files
    idx = int(source) if source.isdigit() else source
    cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW) if isinstance(idx, int) else cv2.VideoCapture(idx)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    return "video", cap


def generate_frames():
    source_type, handle = open_frame_source(VIDEO_SOURCE)
    if source_type is None:
        return

    frame_idx = 0
    present_score = 0
    last_sent_time = 0.0
    last_detections = []
    last_infer_ms = 0.0
    folder_idx = 0

    try:
        while True:
            if source_type == "folder":
                frame = cv2.imread(handle[folder_idx])
                folder_idx = (folder_idx + 1) % len(handle)
                time.sleep(0.4)
                if frame is None:
                    continue
            else:
                ok, frame = handle.read()
                if not ok:
                    break
                frame = cv2.flip(frame, 1)

            frame_idx += 1
            if frame_idx % SKIP_FRAMES == 0 or not last_detections:
                # Run OCR only when triggering or periodically to keep CPU latency low
                should_ocr = (time.time() - last_sent_time > COOLDOWN_TIME)
                last_detections, last_infer_ms = pipeline.process_frame(frame, run_ocr=should_ocr)

            frame_has_car = len(last_detections) > 0
            for det in last_detections:
                x1, y1, x2, y2 = det.bbox
                cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 2)
                label = f"{det.vehicle_type} {det.confidence:.2f} | {det.plate_text}"
                cv2.putText(frame, label, (x1, max(20, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 2)

            present_score = min(present_score + 1, 5) if frame_has_car else max(present_score - 1, 0)
            car_present = present_score >= 2

            now = time.time()
            status_text = "NO VEHICLE"
            if car_present:
                status_text = "VEHICLE DETECTED"
                if now - last_sent_time > COOLDOWN_TIME:
                    mqtt_client.publish_open()
                    top_det = last_detections[0]
                    log_vehicle_event(top_det.vehicle_type, top_det.plate_text, top_det.confidence, last_infer_ms)
                    last_sent_time = now

            overlay = frame.copy()
            cv2.rectangle(overlay, (10, 10), (360, 60), (20, 20, 20), -1)
            frame = cv2.addWeighted(overlay, 0.4, frame, 0.6, 0)
            cv2.putText(frame, f"{status_text} ({last_infer_ms:.0f}ms)", (20, 42), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)

            display = cv2.resize(frame, (480, 360))
            ok, buf = cv2.imencode(".jpg", display, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
            if not ok:
                continue

            yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + buf.tobytes() + b"\r\n"
    finally:
        if source_type == "video":
            handle.release()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/video_feed")
def video_feed():
    return Response(generate_frames(), mimetype="multipart/x-mixed-replace; boundary=frame")


@app.route("/api/logs")
def api_logs():
    return jsonify(get_recent_events(15))


@app.route("/api/health")
def api_health():
    return jsonify({"status": "ok", "model": os.path.basename(MODEL_PATH), "mqtt_connected": mqtt_client.connected})


if __name__ == "__main__":
    app.run(debug=False, host="0.0.0.0", port=5000)
