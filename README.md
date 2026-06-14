# The Retinators — AI-Powered Single-Speaker Face Recognition and Camera Tracking System

**BENAX Technologies Ltd** — Intelligent Robotics Assessment

A complete system that enrolls a single authorized speaker, locks onto that identity in real time, ignores all other faces, tracks horizontal position, publishes motor commands over **MQTT**, and drives a **servo-mounted camera** via **ESP8266** (or ESP32 / Arduino).

---

## 1. Project Description

This solution automatically follows a designated speaker during presentations, lectures, or video calls. Unlike generic face trackers that follow any face, it **locks onto one pre-enrolled speaker** and continues tracking that person even when audience members or co-presenters appear in frame.

### 1.1 System Components

| Component | Technology | Role |
|-----------|------------|------|
| **PC / Laptop** | Python 3.10+, OpenCV, MediaPipe, ArcFace ONNX | Video capture, detection, recognition, tracking, command generation |
| **MQTT broker** | Embedded Aedes (port 1883) in `backend/server.js` | Wi-Fi messaging between PC, ESP8266, and dashboard |
| **ESP8266** | Arduino + PubSubClient | MQTT subscriber → PWM servo control (**D5 / GPIO14**) |
| **Servo motor** | Standard hobby servo | Horizontal camera pan |
| **Dashboard** | Web UI at `http://localhost:8080` | Live status, confidence, motor commands (MQTT → WebSocket bridge) |

### 1.2 System Features

| Feature | Implementation |
|---------|----------------|
| **Speaker enrollment** | `src/enroll.py` — 10–30 samples (default 15), ArcFace embeddings, local storage in `data/db/<name>/` |
| **Single-identity lock** | `src/face_locking.py` — only the enrolled `--name` is locked; others labeled and ignored |
| **Face tracking** | Nose keypoint offset + **deadband** (`center_band`) + **EMA smoothing** |
| **Motor commands** | `SCAN`, `LEFT`, `RIGHT`, `STOP`, `OUT_OF_FRAME` |
| **Re-acquisition** | `LOST` (brief occlusion) → `SCAN` (search sweep) → `LOCKED` when speaker returns |
| **Evidence logging** | CSV session log in `data/logs/` — speaker ID, confidence, timestamp, motor command |

---

## 2. Assessment Activity Mapping

### Activity 1 — Speaker Face Enrollment

```powershell
python src/enroll.py --name raphael --samples 20
```

- Captures **10–30** facial images (default **15**)
- Generates ArcFace embeddings → `data/db/<name>/embeddings.npy`
- Stores samples + `meta.json` locally
- Post-enrollment verification built in

### Activity 2 — Single-Identity Recognition (Speaker Lock)

```powershell
python src/recognize.py
```

- Detects all faces per frame (`src/detect.py`)
- Embeds with ArcFace (`src/embedder.py`)
- Compares against enrolled gallery (`src/face_db.py`)
- Locks only the authorized speaker (`src/face_locking.py`)
- Displays identity + confidence on screen and dashboard

### Activity 3 — Face Tracking and Command Generation

```mermaid
flowchart TD
  A[USB Camera Frame] --> B[Face Detection\nMediaPipe]
  B --> C[ArcFace Embedding]
  C --> D{Matches enrolled\nspeaker?}
  D -->|No| E[Ignore / label only]
  D -->|Yes| F[Lock + Track bbox]
  F --> G[Compute horizontal offset\nsmoothed + deadband]
  G --> H{Offset}
  H -->|Left| I[LEFT]
  H -->|Right| J[RIGHT]
  H -->|Center| K[STOP]
  H -->|Lost| L[OUT_OF_FRAME]
  H -->|Not found| M[SCAN]
  I --> N[Publish MQTT]
  J --> N
  K --> N
  L --> N
  M --> N
  N --> O[ESP8266 Servo]
```

| Tracking error | Motor command | Lock status |
|----------------|---------------|-------------|
| Speaker not visible | `SCAN` | `SEARCHING` |
| Briefly occluded | `OUT_OF_FRAME` | `LOST` |
| Face centered | `STOP` | `LOCKED` |
| Face left of center | `LEFT` | `LOCKED` |
| Face right of center | `RIGHT` | `LOCKED` |

**Smoothing & deadband:**
- Deadband: ±12% of frame center (`actions.py` → `center_band`)
- Smoothing: exponential moving average on nose offset (`OFFSET_SMOOTHING_ALPHA = 0.35`)
- Command rate limit: 80 ms minimum between serial sends (`servo_serial.py`)

### Activity 4 — MQTT Embedded Motor Control

**Firmware:** `esp8266/face_servo/face_servo.ino`

1. Configure WiFi + `MQTT_BROKER` (your PC LAN IP)
2. Subscribe to `vision/retinators/movement`
3. Read `motor_command` from JSON payload
4. Drive servo on **D5 (GPIO14)**
5. Safe angle limits: 15°–165°

Also supported: `esp32/face_servo/` and `arduino/face_servo/` (USB serial).

### Activity 5 — System Validation and Evidence Logging

Every vision session writes a CSV log:

```
data/logs/<speaker>_session_<timestamp>.csv
```

| Column | Description |
|--------|-------------|
| `timestamp` | UTC ISO-8601 |
| `speaker_id` | Enrolled speaker name |
| `confidence_score` | ArcFace cosine similarity (0 when not locked) |
| `lock_status` | `SEARCHING`, `LOCKED`, `LOST` |
| `motor_command` | `SCAN`, `LEFT`, `RIGHT`, `STOP`, `OUT_OF_FRAME` |
| `horizontal_offset` | Smoothed nose offset from frame center |
| `faces_detected` | Total faces in frame |

A companion JSON summary is written when the session ends.

**Demo scenarios to validate:**
- Multiple faces in frame → only speaker locked
- Speaker moves left/right → servo follows
- Temporary occlusion → `OUT_OF_FRAME` then `SCAN` then re-lock
- Dashboard + CSV log as evidence

---

## 3. Hardware Requirements

| Item | Notes |
|------|-------|
| FalkonEye V1 USB camera (or any USB webcam) | On 2-DOF stand |
| Servo motor | Horizontal pan |
| ESP8266 dev board | MQTT + servo PWM on **D5/GPIO14** |
| Jumper wires, USB cables | Power and signal |
| PC / laptop | AI pipeline + MQTT broker |

---

## 4. Software Requirements

| Requirement | This project |
|-------------|--------------|
| Python 3.10+ | ✅ |
| OpenCV | `opencv-python` |
| Face recognition (or equivalent) | ArcFace ONNX (`models/embedder_arcface.onnx`) |
| MQTT broker | Embedded in `backend/server.js` (Aedes, port 1883) |
| Paho-MQTT | `paho-mqtt` |
| NumPy | ✅ |
| Pandas / CSV logging | `pandas` + `csv` (`session_logger.py`) |

---

## 5. Quick Start

### Install

```powershell
.\scripts\setup.ps1
```

### Enroll speaker (Activity 1)

```powershell
python src/enroll.py --name raphael --samples 20
```

### Run system

**Terminal 1 — Backend + MQTT + Dashboard:**

```powershell
.\scripts\start-backend.ps1
```

Open **http://localhost:8080/**

**Terminal 2 — Vision node:**

```powershell
.\scripts\start-vision.ps1 -Name raphael -Mirror
```

Session logs appear in `data/logs/` automatically.

### Flash ESP8266 (Activity 4)

1. Open `esp8266/face_servo/face_servo.ino`
2. Set `WIFI_SSID`, `WIFI_PASSWORD`, `MQTT_BROKER` (PC IP)
3. Servo signal → **D5 (GPIO14)**
4. Upload via Arduino IDE

---

## 6. Project Structure

```
FaceLocking/
├── src/
│   ├── vision_node.py       # Main: recognize → track → command → MQTT + CSV log
│   ├── enroll.py            # Activity 1: speaker enrollment
│   ├── recognize.py         # Activity 2: multi-face recognition demo
│   ├── face_locking.py      # Single-speaker lock + re-acquisition
│   ├── actions.py           # Offset, deadband, smoothing
│   ├── detect.py            # MediaPipe face detection
│   ├── embedder.py          # ArcFace ONNX
│   ├── face_db.py           # Enrollment storage
│   ├── mqtt_publisher.py    # MQTT telemetry
│   ├── session_logger.py    # Activity 5: CSV evidence logs
│   └── servo_serial.py      # Motor command generation
├── backend/server.js        # Dashboard + MQTT broker + WebSocket bridge
├── dashboard/index.html       # The Retinators live UI
├── esp8266/face_servo/      # Assessment firmware (ESP8266)
├── esp32/face_servo/        # Alternative ESP32 firmware
├── arduino/face_servo/      # USB serial fallback
├── data/
│   ├── db/<name>/           # Enrolled speaker templates
│   └── logs/                # Session CSV evidence
├── models/
│   ├── embedder_arcface.onnx
│   └── blaze_face_short_range.tflite
└── scripts/                 # setup, start, verify helpers
```

---

## 7. MQTT Topics

Namespace: **`retinators`**

| Topic | Payload highlights |
|-------|-------------------|
| `vision/retinators/movement` | `speaker_id`, `confidence_score`, `motor_command`, `status`, `faces` |
| `vision/retinators/heartbeat` | Vision node online/offline |
| `vision/retinators/snapshot` | Locked face JPEG (base64) |

---

## 8. Vision Node Options

```powershell
python src/vision_node.py --name raphael --mqtt-broker localhost --mqtt-team retinators
```

| Flag | Default | Description |
|------|---------|-------------|
| `--name` | required | Enrolled speaker to lock onto |
| `--samples` | — | (enroll only) 10–30 recommended |
| `--camera-index` | `0` | Webcam index |
| `--no-mirror` | off | Use when camera is mounted on servo |
| `--serial-port COM3` | none | Arduino USB path |
| `--invert-servo` | off | Reverse pan direction |
| `--no-mqtt` | off | Disable dashboard publishing |
| `--no-log` | off | Disable CSV session logging |

---

## 9. Troubleshooting

| Issue | Solution |
|-------|----------|
| Dashboard offline | Use `http://localhost:8080/`, not `file://` |
| ESP8266 not moving | Set `MQTT_BROKER` to PC LAN IP; confirm topic `vision/retinators/movement` |
| Wrong pan direction | Add `--invert-servo` |
| Low recognition confidence | Re-enroll with `--samples 25`; try `--match-threshold 0.40` |
| No log file | Check `data/logs/`; do not pass `--no-log` |

Verify setup:

```powershell
python scripts/verify_setup.py
```

---

## 10. Team

**The Retinators** — Intelligent Robotics, BENAX Technologies Ltd assessment project.
