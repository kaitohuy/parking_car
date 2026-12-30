/*
 * PROJECT: SMART PARKING SYSTEM (ESP32 + HC-SR04 + SERVO + MQTT)
 * AUTHOR: User & Gemini AI
 * DATE: Nov 2025
 * VERSION: 2.0 (Clean Code & Refactored)
 */

#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include <ESP32Servo.h>
#include <ArduinoJson.h> 

#if __has_include("config.h")
  #include "config.h"
#else
  #include "config.example.h"
#endif

// Các Topic MQTT
const char* TOPIC_SENSOR    = "parking/hanoi/sensors"; // Gửi data
const char* TOPIC_CMD       = "parking/hanoi/barrier"; // Nhận lệnh

// ============================================================
// 2. CẤU HÌNH PHẦN CỨNG & THÔNG SỐ (HARDWARE SETTINGS)
// ============================================================

// --- CHÂN KẾT NỐI (PINS) ---
const int PIN_SERVO         = 15;
const int PIN_BUZZER        = 4;

// --- CẤU HÌNH SERVO BARRIER ---
const int BARRIER_OPEN_DEG  = 90;   // Góc mở
const int BARRIER_CLOSE_DEG = 0;    // Góc đóng
const int BARRIER_HOLD_MS   = 3000; // Thời gian giữ mở (ms)

// --- CẤU HÌNH KHOẢNG CÁCH (DISTANCE THRESHOLDS) ---
const int DIST_DETECT_CAR   = 10;   // < 10cm: Báo lên Web là CÓ XE
const int DIST_ALARM_BUZZER = 5;    // < 5cm:  Còi kêu cảnh báo (Ngưỡng mới)
const int DIST_RESET_EMPTY  = 15;   // > 15cm: Reset về trạng thái TRỐNG

const int SENSOR_MAX_DIST   = 400;  // Lọc nhiễu đo xa
const int READ_DELAY_MS     = 30;   // Tốc độ quét cảm biến
const int DEBOUNCE_COUNT    = 10;   // Số lần đo ổn định để chốt trạng thái

// ============================================================
// 3. KHAI BÁO BIẾN & CẤU TRÚC (GLOBAL VARIABLES)
// ============================================================
WiFiClient espClient;
PubSubClient client(espClient);
Servo myBarrier;

// Biến trạng thái Barrier
bool isBarrierOpen = false;
unsigned long barrierTimer = 0;
unsigned long lastMqttRetry = 0;

// Cấu trúc dữ liệu cho 1 Slot đỗ xe
struct ParkingSlot {
  int id;
  int trigPin;
  int echoPin;
  bool isOccupied;      // Trạng thái chính thức (để gửi Web)
  long currentDist;     // Khoảng cách thực tế (để tính toán)
  
  // Biến hỗ trợ lọc nhiễu (Debounce)
  int stableCount;      
  bool tempStatus;      
};

// Khởi tạo 4 Slot (Theo sơ đồ dây hiện tại)
const int NUM_SLOTS = 4;
ParkingSlot slots[NUM_SLOTS] = {
  {1, 23, 22, false, 0, 0, false}, 
  {2, 21, 19, false, 0, 0, false}, 
  {3, 18, 5,  false, 0, 0, false}, 
  {4, 17, 16, false, 0, 0, false}  
};

// ============================================================
// 4. CÁC HÀM XỬ LÝ LOGIC (LOGIC FUNCTIONS)
// ============================================================

// Hàm đo khoảng cách cơ bản từ HC-SR04
long readDistanceCm(int trig, int echo) {
  digitalWrite(trig, LOW); delayMicroseconds(2);
  digitalWrite(trig, HIGH); delayMicroseconds(10);
  digitalWrite(trig, LOW);
  
  long duration = pulseIn(echo, HIGH, 25000); // Timeout 25ms
  if (duration == 0) return SENSOR_MAX_DIST;
  return duration * 0.034 / 2;
}

// Hàm xử lý dữ liệu cảm biến (Đo + Lọc nhiễu + Cập nhật trạng thái)
void updateSlotState(int index) {
  long dist = readDistanceCm(slots[index].trigPin, slots[index].echoPin);
  
  // Giới hạn giá trị đo
  if (dist > SENSOR_MAX_DIST) dist = SENSOR_MAX_DIST;
  slots[index].currentDist = dist;
  
  // --- LOGIC 1: Xác định trạng thái Tức thời ---
  bool instantStatus = slots[index].isOccupied;
  
  if (dist > 0 && dist < DIST_DETECT_CAR) {
    instantStatus = true;  // Phát hiện có vật cản
  } else if (dist > DIST_RESET_EMPTY) {
    instantStatus = false; // Vật cản đã đi xa
  }

  // --- LOGIC 2: Bộ lọc chống rung (Debounce) ---
  if (instantStatus != slots[index].isOccupied) {
    if (instantStatus == slots[index].tempStatus) {
      slots[index].stableCount++;
    } else {
      slots[index].stableCount = 0;
      slots[index].tempStatus = instantStatus;
    }

    // Chỉ cập nhật trạng thái chính thức khi ổn định đủ số lần
    if (slots[index].stableCount >= DEBOUNCE_COUNT) {
      slots[index].isOccupied = instantStatus;
      slots[index].stableCount = 0;
    }
  } else {
    slots[index].stableCount = 0;
  }
}

// Hàm xử lý Còi báo động (Dựa trên ngưỡng DIST_ALARM_BUZZER)
void updateBuzzerState() {
  bool dangerDetected = false;
  
  for (int i = 0; i < NUM_SLOTS; i++) {
    // Nếu có bất kỳ xe nào tiến quá gần (< 5cm)
    if (slots[i].currentDist > 0 && slots[i].currentDist < DIST_ALARM_BUZZER) {
      dangerDetected = true;
      break; 
    }
  }

  if (dangerDetected) {
    digitalWrite(PIN_BUZZER, HIGH); // Kêu liên tục
  } else {
    digitalWrite(PIN_BUZZER, LOW);  // Tắt
  }
}

// ============================================================
// 5. CÁC HÀM MẠNG & MQTT (NETWORK FUNCTIONS)
// ============================================================

void connectWiFi() {
  delay(10);
  Serial.print("\nConnecting to WiFi: "); Serial.println(WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  
  int retry = 0;
  while (WiFi.status() != WL_CONNECTED && retry < 20) {
    delay(500); Serial.print(".");
    retry++;
  }
  
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("\nWiFi Connected! IP: "); Serial.println(WiFi.localIP());
  } else {
    Serial.println("\nWiFi Connection Failed (Offline Mode)");
  }
}

void publishSensorData() {
  if (!client.connected()) return;

  StaticJsonDocument<200> doc;
  for (int i = 0; i < NUM_SLOTS; i++) {
    String key = "s" + String(slots[i].id);
    doc[key] = slots[i].isOccupied ? 1 : 0;
  }
  
  char buffer[256];
  serializeJson(doc, buffer);
  client.publish(TOPIC_SENSOR, buffer);
  Serial.print(">> MQTT SENT: "); Serial.println(buffer);
}

// Xử lý khi nhận lệnh từ Server
void onMqttMessage(char* topic, byte* payload, unsigned int length) {
  String msg = "";
  for (int i = 0; i < length; i++) msg += (char)payload[i];
  // Serial.print("CMD Received: "); Serial.println(msg); // Comment bớt cho đỡ rác log

  if (String(topic) == TOPIC_CMD) {
    if (msg == "OPEN") {
      // MẤU CHỐT: Luôn reset timer để gia hạn thời gian mở
      barrierTimer = millis(); 
      
      // Chỉ thực hiện hành động mở NẾU cổng đang đóng
      if (!isBarrierOpen) {
        myBarrier.write(BARRIER_OPEN_DEG);
        isBarrierOpen = true;
        
        // Chỉ kêu Bíp 1 lần khi bắt đầu mở
        digitalWrite(PIN_BUZZER, HIGH);
        delay(100);
        digitalWrite(PIN_BUZZER, LOW);
        Serial.println(">>> OPEN BARRIER (First Time)");
      } else {
        // Nếu cổng đang mở rồi thì chỉ log nhẹ (Keep Alive)
        Serial.println(">>> KEEP OPEN (Extending Timer)");
      }
    }
  }
}

// Hàm kết nối lại MQTT (Non-blocking)
void maintainMqttConnection() {
  if (WiFi.status() != WL_CONNECTED) return;

  if (!client.connected()) {
    if (millis() - lastMqttRetry > 5000) {
      lastMqttRetry = millis();
      Serial.print("Connecting MQTT...");
      
      String clientId = "ESP32-Parking-" + String(random(0xffff), HEX);
      if (client.connect(clientId.c_str())) {
        Serial.println(" CONNECTED!");
        client.subscribe(TOPIC_CMD);
      } else {
        Serial.print(" Failed rc="); Serial.println(client.state());
      }
    }
  } else {
    client.loop();
  }
}

// ============================================================
// 6. MAIN SETUP
// ============================================================
void setup() {
  Serial.begin(115200);
  Serial.println("\n--- SMART PARKING SYSTEM INITIALIZING ---");

  // 1. Setup Buzzer
  pinMode(PIN_BUZZER, OUTPUT);
  digitalWrite(PIN_BUZZER, LOW);
  
  // Test Buzzer Startup
  Serial.println("Testing Buzzer...");
  digitalWrite(PIN_BUZZER, HIGH); delay(300); digitalWrite(PIN_BUZZER, LOW);

  // 2. Setup Servo
  ESP32PWM::allocateTimer(0);
  myBarrier.setPeriodHertz(50);
  myBarrier.attach(PIN_SERVO, 500, 2500);
  myBarrier.write(BARRIER_CLOSE_DEG);

  // 3. Setup Sensors
  for (int i = 0; i < NUM_SLOTS; i++) {
    pinMode(slots[i].trigPin, OUTPUT);
    pinMode(slots[i].echoPin, INPUT);
    digitalWrite(slots[i].trigPin, LOW);
  }

  // 4. Setup Network
  connectWiFi();
  client.setServer(MQTT_SERVER, MQTT_PORT);
  client.setCallback(onMqttMessage);
  
  Serial.println("--- SYSTEM READY ---");
}

// ============================================================
// 7. MAIN LOOP
// ============================================================
void loop() {
  // 1. Duy trì kết nối mạng (Chạy nền)
  maintainMqttConnection();

  bool statusChanged = false;

  // 2. Quét lần lượt các cảm biến
  for (int i = 0; i < NUM_SLOTS; i++) {
    bool oldStatus = slots[i].isOccupied;
    
    updateSlotState(i); // Đo đạc và xử lý chống rung
    
    if (slots[i].isOccupied != oldStatus) {
      statusChanged = true;
      Serial.print("Slot "); Serial.print(slots[i].id);
      Serial.println(slots[i].isOccupied ? " -> BUSY" : " -> FREE");
    }

    // 3. Kiểm tra Còi báo động (Real-time, không chờ debounce)
    updateBuzzerState();

    delay(READ_DELAY_MS); // Delay nhỏ giữa các lần đo
  }

  // 4. Gửi dữ liệu nếu có thay đổi
  if (statusChanged) {
    publishSensorData();
  }

  // 5. Logic tự đóng Barrier
  if (isBarrierOpen && (millis() - barrierTimer > BARRIER_HOLD_MS)) {
    myBarrier.write(BARRIER_CLOSE_DEG);
    isBarrierOpen = false;
    Serial.println("Auto Closing Barrier");
  }
}