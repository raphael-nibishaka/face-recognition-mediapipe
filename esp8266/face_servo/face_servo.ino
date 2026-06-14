#include <Arduino.h>
#include <ESP8266WiFi.h>

// Vision payloads are ~500+ bytes; default PubSubClient buffer is 256.
#define MQTT_MAX_PACKET_SIZE 1024
#include <PubSubClient.h>

#include <Servo.h>
#include <ArduinoJson.h>

// ========== EDIT THESE FOR YOUR NETWORK ==========
const char* WIFI_SSID = "MW40V_11E5";
const char* WIFI_PASSWORD = "raphael159";
const char* MQTT_BROKER = "192.168.1.150";  // Your PC IP running backend
const uint16_t MQTT_PORT = 1883;
const char* SERVO_TOPIC = "vision/retinators/servo";       // lightweight real-time commands
const char* MOVEMENT_TOPIC = "vision/retinators/movement"; // full dashboard payload
// =================================================

// Servo on D5 (GPIO14) — assessment wiring
const int SERVO_PIN = 5;
const int MIN_ANGLE = 15;
const int MAX_ANGLE = 165;
const int HOME_ANGLE = 90;
const int SEARCH_STEP = 2;
const int TRACK_STEP = 2;
const unsigned long SEARCH_INTERVAL_MS = 20;
const unsigned long TRACK_INTERVAL_MS = 25;

enum ControlMode { MODE_SEARCH, MODE_TRACK, MODE_HOLD };

WiFiClient wifiClient;
PubSubClient mqttClient(wifiClient);
Servo faceServo;

ControlMode controlMode = MODE_HOLD;
int currentAngle = HOME_ANGLE;
int searchDirection = 1;
unsigned long lastMoveAt = 0;
String currentCommand = "STOP";

const char* modeName(ControlMode mode) {
  switch (mode) {
    case MODE_SEARCH: return "SEARCH";
    case MODE_TRACK: return "TRACK";
    case MODE_HOLD: return "HOLD";
    default: return "?";
  }
}

void printCommandStatus(const String& command) {
  Serial.print("RX: ");
  Serial.print(command);
  Serial.print(" | mode=");
  Serial.print(modeName(controlMode));
  Serial.print(" | angle=");
  Serial.println(currentAngle);
}

bool isScanCommand(const String& command) {
  return command == "SCAN" || command == "SEARCH";
}

bool isStopCommand(const String& command) {
  return command == "STOP" || command == "CENTERED";
}

bool isLeftCommand(const String& command) {
  return command == "LEFT" || command == "MOVE_LEFT";
}

bool isRightCommand(const String& command) {
  return command == "RIGHT" || command == "MOVE_RIGHT";
}

void applyAngle(int angle) {
  currentAngle = constrain(angle, MIN_ANGLE, MAX_ANGLE);
  faceServo.write(currentAngle);
}

void handleServoCommand(const String& command) {
  currentCommand = command;

  if (isScanCommand(command)) {
    controlMode = MODE_SEARCH;
    printCommandStatus(command);
    return;
  }

  if (command == "OUT_OF_FRAME") {
    controlMode = MODE_HOLD;
    printCommandStatus(command);
    return;
  }

  if (isStopCommand(command)) {
    controlMode = MODE_HOLD;
    printCommandStatus(command);
    return;
  }

  controlMode = MODE_TRACK;

  if (isLeftCommand(command)) {
    if (millis() - lastMoveAt >= TRACK_INTERVAL_MS) {
      applyAngle(currentAngle - TRACK_STEP);
      lastMoveAt = millis();
    }
    printCommandStatus(command);
    return;
  }

  if (isRightCommand(command)) {
    if (millis() - lastMoveAt >= TRACK_INTERVAL_MS) {
      applyAngle(currentAngle + TRACK_STEP);
      lastMoveAt = millis();
    }
    printCommandStatus(command);
    return;
  }

  printCommandStatus(command);
}

void runSearchSweep() {
  if (millis() - lastMoveAt < SEARCH_INTERVAL_MS) {
    return;
  }

  int nextAngle = currentAngle + (searchDirection * SEARCH_STEP);
  if (nextAngle >= MAX_ANGLE) {
    nextAngle = MAX_ANGLE;
    searchDirection = -1;
  } else if (nextAngle <= MIN_ANGLE) {
    nextAngle = MIN_ANGLE;
    searchDirection = 1;
  }

  applyAngle(nextAngle);
  lastMoveAt = millis();
}

void onMqttMessage(char* topic, byte* payload, unsigned int length) {
  StaticJsonDocument<64> filter;
  filter["motor_command"] = true;
  filter["servo_command"] = true;

  StaticJsonDocument<128> doc;
  DeserializationError error = deserializeJson(
    doc, payload, length, DeserializationOption::Filter(filter)
  );
  if (error) {
    Serial.print("MQTT JSON error (");
    Serial.print(length);
    Serial.print(" bytes): ");
    Serial.println(error.c_str());
    return;
  }

  const char* motorCommand = doc["motor_command"];
  if (motorCommand != nullptr) {
    handleServoCommand(String(motorCommand));
    return;
  }

  const char* servoCommand = doc["servo_command"];
  if (servoCommand != nullptr) {
    handleServoCommand(String(servoCommand));
  }
}

void connectWifi() {
  Serial.print("WiFi connecting to ");
  Serial.println(WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  int attempts = 0;
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
    attempts++;
    if (attempts > 60) {
      Serial.println("\nWiFi failed — check SSID/password");
      return;
    }
  }

  Serial.println();
  Serial.print("WiFi OK — IP: ");
  Serial.println(WiFi.localIP());
}

void connectMqtt() {
  mqttClient.setServer(MQTT_BROKER, MQTT_PORT);
  mqttClient.setCallback(onMqttMessage);
  mqttClient.setBufferSize(MQTT_MAX_PACKET_SIZE);

  Serial.print("MQTT connecting to ");
  Serial.print(MQTT_BROKER);
  Serial.print(":");
  Serial.println(MQTT_PORT);

  while (!mqttClient.connected()) {
    String clientId = "face-servo-" + String(ESP.getChipId(), HEX);
    if (mqttClient.connect(clientId.c_str())) {
      mqttClient.subscribe(SERVO_TOPIC);
      mqttClient.subscribe(MOVEMENT_TOPIC);
      Serial.print("MQTT OK — subscribed: ");
      Serial.print(SERVO_TOPIC);
      Serial.print(" + ");
      Serial.println(MOVEMENT_TOPIC);
      return;
    }
    Serial.print("MQTT retry... ");
    Serial.println(mqttClient.state());
    delay(2000);
  }
}

void setup() {
  Serial.begin(115200);
  delay(100);

  Serial.println();
  Serial.println("=== FaceLocking ESP8266 Servo ===");
  Serial.println("Baud: 115200");
  Serial.println("Servo pin: D5 (GPIO14)");
  Serial.println("Commands: LEFT, RIGHT, STOP, SCAN, OUT_OF_FRAME");
  Serial.println();

  faceServo.attach(SERVO_PIN);
  applyAngle(HOME_ANGLE);
  delay(300);
  controlMode = MODE_HOLD;

  WiFi.setSleepMode(WIFI_NONE_SLEEP);  // lower WiFi latency for real-time servo

  connectWifi();
  connectMqtt();

  Serial.println("Ready — waiting for MQTT commands...");
  Serial.println();
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    connectWifi();
  }

  if (!mqttClient.connected()) {
    connectMqtt();
  }

  mqttClient.loop();

  if (controlMode == MODE_SEARCH) {
    runSearchSweep();
  }
}
