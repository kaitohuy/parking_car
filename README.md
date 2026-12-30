# Smart Parking ALPR & IoT Barrier System (`parking_car`)

Hệ thống bãi đỗ xe thông minh kết hợp **Thị giác máy (YOLOv8 + Rule-Based Plate Preprocessing + OCR)**, **SQLite Logging**, và **Node IoT ESP32** (4× cảm biến siêu âm HC-SR04 có Hysteresis/Debounce, Servo Barrier, Buzzer) giao tiếp qua **MQTT**.

## Minh họa Giao diện AI Smart Garage & ALPR Log

![AI Smart Garage Web UI](docs/images/parking_ui_live.png)

## Pipeline xử lý ALPR

```mermaid
flowchart LR
    SRC["Camera / Simulation Folder"] --> S1["Stage 1: YOLOv8n / ONNX Vehicle Detection"]
    S1 --> S2["Stage 2: Rule-Based Plate ROI (Bilateral + CLAHE + Contour + Threshold)"]
    S2 --> S3["Stage 3: EasyOCR + Regex Biển số VN"]
    S3 --> DB["SQLite Vehicle Logs"]
    S3 -- "MQTT 'OPEN'" --> ESP["ESP32 Barrier (Servo + 4x HC-SR04 + Buzzer)"]
```

## Cấu trúc thư mục

- `firmware/`: Code ESP32 (`smart_parking_esp32.ino`) + `config.example.h`.
- `vision_server/`:
  - `app.py`: Flask MJPEG stream (`/video_feed`), API log (`/api/logs`), Healthcheck (`/api/health`).
  - `alpr_pipeline.py`: Pipeline nhận diện xe + tiền xử lý ảnh biển số + OCR.
  - `database.py`: Lưu lịch sử xe vào/ra bằng SQLite.
  - `mqtt_client.py`: Giao tiếp MQTT điều khiển barrier (có fallback offline).
  - `models/`: Chứa `yolov8n.pt` (hoặc `yolov8n.onnx`).
  - `templates/`, `static/`: Web Dashboard theo dõi trực tiếp.
- `sample_media/`: Thư mục chứa ảnh/video mẫu để chạy Simulation Mode.

## Hướng dẫn chạy nhanh

1. **Cài đặt thư viện Python:**
   ```bash
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. **Chạy Vision Server:**
   ```bash
   cd vision_server
   python app.py
   ```
   *(Để chạy Simulation Mode không cần webcam, đặt biến môi trường `VIDEO_SOURCE=../sample_media`)*.

3. **Nạp Firmware ESP32:**
   - Sao chép `firmware/config.example.h` thành `firmware/config.h` và cấu hình Wi-Fi + MQTT Broker.
   - Mở `firmware/smart_parking_esp32.ino` bằng Arduino IDE và nạp cho ESP32.
