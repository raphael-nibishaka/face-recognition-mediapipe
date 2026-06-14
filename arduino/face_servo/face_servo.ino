#include <Servo.h>

// Servo signal pin (PWM-capable pin on Arduino Uno/Nano).
const int SERVO_PIN = 9;

// Sweep limits for search mode.
const int MIN_ANGLE = 15;
const int MAX_ANGLE = 165;
const int HOME_ANGLE = 90;

// Movement step sizes in degrees.
const int SEARCH_STEP = 2;
const int TRACK_STEP = 2;

// Timing.
const unsigned long SEARCH_INTERVAL_MS = 25;
const unsigned long TRACK_INTERVAL_MS = 40;

enum ControlMode { MODE_SEARCH, MODE_TRACK, MODE_HOLD };

Servo faceServo;

ControlMode controlMode = MODE_HOLD;
int currentAngle = HOME_ANGLE;
int searchDirection = 1;
String inputBuffer = "";
String lastCommand = "STOP";

unsigned long lastMoveAt = 0;

const char* modeName(ControlMode mode) {
  switch (mode) {
    case MODE_SEARCH: return "SEARCH";
    case MODE_TRACK: return "TRACK";
    case MODE_HOLD: return "HOLD";
    default: return "UNKNOWN";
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

void applyAngle(int angle) {
  currentAngle = constrain(angle, MIN_ANGLE, MAX_ANGLE);
  faceServo.write(currentAngle);
}

void startSearchMode() {
  controlMode = MODE_SEARCH;
}

void startHoldMode() {
  controlMode = MODE_HOLD;
}

void startTrackMode() {
  controlMode = MODE_TRACK;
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

void handleCommand(const String& command) {
  lastCommand = command;

  if (isScanCommand(command)) {
    startSearchMode();
    printCommandStatus(command);
    return;
  }

  if (command == "OUT_OF_FRAME") {
    startHoldMode();
    printCommandStatus(command);
    return;
  }

  if (isStopCommand(command)) {
    startHoldMode();
    printCommandStatus(command);
    return;
  }

  startTrackMode();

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

void readSerialCommands() {
  while (Serial.available() > 0) {
    char incoming = Serial.read();
    if (incoming == '\n' || incoming == '\r') {
      if (inputBuffer.length() > 0) {
        handleCommand(inputBuffer);
        inputBuffer = "";
      }
      continue;
    }
    inputBuffer += incoming;
  }
}

void setup() {
  Serial.begin(115200);
  while (!Serial) {
    ;
  }

  faceServo.attach(SERVO_PIN);
  applyAngle(HOME_ANGLE);
  delay(500);
  startHoldMode();

  Serial.println();
  Serial.println("=== FaceLocking Arduino Servo ===");
  Serial.println("Baud: 115200");
  Serial.println("Pin: 9");
  Serial.println("Commands: LEFT, RIGHT, STOP, SCAN, OUT_OF_FRAME");
  Serial.println("Ready.");
  Serial.println();
}

void loop() {
  readSerialCommands();

  if (controlMode == MODE_SEARCH) {
    runSearchSweep();
  }
}
