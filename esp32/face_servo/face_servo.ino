#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include <ESP32Servo.h>
#include <ArduinoJson.h>
#include "config.h"

// --- Servo (GPIO13 works on most ESP32 dev boards) ---
const int SERVO_PIN = 13;
const int MIN_ANGLE = 15;
const int MAX_ANGLE = 165;
const int HOME_ANGLE = 90;
const int SEARCH_STEP = 2;
const int TRACK_STEP = 2;
const unsigned long SEARCH_INTERVAL_MS = 25;
const unsigned long TRACK_INTERVAL_MS = 40;

enum ControlMode { MODE_SEARCH, MODE_TRACK, MODE_HOLD };

WiFiClient wifiClient;
PubSubClient mqttClient(wifiClient);
Servo faceServo;

ControlMode controlMode = MODE_HOLD;
int currentAngle = HOME_ANGLE;
int searchDirection = 1;
unsigned long lastMoveAt = 0;

void applyAngle(int angle) {
  currentAngle = constrain(angle, MIN_ANGLE, MAX_ANGLE);
  faceServo.write(currentAngle);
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

void handleServoCommand(const String& command) {
  if (isScanCommand(command)) {
    controlMode = MODE_SEARCH;
    return;
  }

  if (command == "OUT_OF_FRAME") {
    controlMode = MODE_HOLD;
    return;
  }

  if (isStopCommand(command)) {
    controlMode = MODE_HOLD;
    return;
  }

  controlMode = MODE_TRACK;

  if (isLeftCommand(command)) {
    if (millis() - lastMoveAt >= TRACK_INTERVAL_MS) {
      applyAngle(currentAngle - TRACK_STEP);
      lastMoveAt = millis();
    }
    return;
  }

  if (isRightCommand(command)) {
    if (millis() - lastMoveAt >= TRACK_INTERVAL_MS) {
      applyAngle(currentAngle + TRACK_STEP);
      lastMoveAt = millis();
    }
  }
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
  StaticJsonDocument<768> doc;
  DeserializationError error = deserializeJson(doc, payload, length);
  if (error) {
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

String clientId() {
  uint64_t chipId = ESP.getEfuseMac();
  return "face-servo-" + String((uint32_t)chipId, HEX);
}

void connectMqtt() {
  mqttClient.setServer(MQTT_BROKER, MQTT_PORT);
  mqttClient.setCallback(onMqttMessage);
  mqttClient.setBufferSize(1024);

  while (!mqttClient.connected()) {
    if (mqttClient.connect(clientId().c_str())) {
      mqttClient.subscribe(MOVEMENT_TOPIC);
      Serial.println("MQTT connected");
      return;
    }
    Serial.println("MQTT retry...");
    delay(2000);
  }
}

void connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("WiFi connecting");
  while (WiFi.status() != WL_CONNECTED) {
    Serial.print(".");
    delay(500);
  }
  Serial.println();
  Serial.print("WiFi IP: ");
  Serial.println(WiFi.localIP());
}

void setup() {
  Serial.begin(115200);
  delay(200);

  faceServo.setPeriodHertz(50);
  faceServo.attach(SERVO_PIN, MIN_ANGLE, MAX_ANGLE);
  applyAngle(HOME_ANGLE);
  delay(300);

  connectWifi();
  connectMqtt();
  controlMode = MODE_HOLD;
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
