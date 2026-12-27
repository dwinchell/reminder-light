// Desk Reminder Light - prototype. Board: Arduino Nano ESP32.
//
// One LED:
//   dark                     = nothing to do
//   steady, even blinking    = a reminder is firing
//   one short flash, pause   = no connection (no Wi-Fi, or the server cannot be reached)
//   three quick flashes, pause = the server answered with an error
//
// Every 10 seconds it asks the server for the status. Pressing the button while a
// reminder is firing confirms it. Server API: docs/api-v2.md.

#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <Ticker.h>
#include "secrets.h"  // Wi-Fi, SERVER_URL, ENROLLMENT_TOKEN; copy secrets.h.example

const int PIN_LED    = D2;  // pin -> 220 ohm resistor -> LED -> GND
const int PIN_BUTTON = D4;  // pin -> button -> GND

const unsigned long CHECK_INTERVAL_MS = 10000;  // how often to ask the server

// ---- The light ----

// Each character is 100 ms: # is on, . is off. All are 20 long and repeat every 2 s.
const char OFF[]           = "....................";
const char FIRING[]        = "#####.....#####.....";
const char NO_CONNECTION[] = "#...................";
const char SERVER_ERROR[]  = "#..#..#.............";

const char* volatile pattern = NO_CONNECTION;  // until the server has answered
volatile bool pressed = false;                 // a button press to report

// Runs every 50 ms from a timer, so the light keeps its rhythm and the button works
// while the rest of the sketch waits for Wi-Fi or the server.
Ticker ticker;
void tick() {
  if (pattern == FIRING && digitalRead(PIN_BUTTON) == LOW) {
    pressed = true;
    pattern = OFF;  // stop blinking right away; the next status check has the last word
  }
  digitalWrite(PIN_LED, pattern[millis() / 100 % 20] == '#' ? HIGH : LOW);
}

// ---- Talking to the server ----

String deviceId;     // "rl-" + factory MAC
String deviceToken;  // empty until this light is paired; kept in flash
Preferences prefs;

// Send one request: a POST if there is a body, else a GET. Returns the HTTP code, or a
// negative number if no answer came.
int request(const char* path, const String& token, const String& body, String& reply) {
  static WiFiClient plainClient;
  static WiFiClientSecure secureClient;
  secureClient.setInsecure();  // prototype only: the certificate is not checked

  HTTPClient http;
  String url = String(SERVER_URL) + path;
  if (url.startsWith("https")) http.begin(secureClient, url);
  else                         http.begin(plainClient, url);
  http.setTimeout(8000);
  http.addHeader("Authorization", String("Bearer ") + token);
  http.addHeader("Content-Type", "application/json");
  int code = body.length() > 0 ? http.POST(body) : http.GET();
  reply = code > 0 ? http.getString() : String();
  http.end();

  Serial.print(path);
  Serial.print(" -> HTTP ");
  Serial.println(code);
  return code;
}

// The value of a text field in a flat JSON reply, or "".
String jsonText(const String& json, const char* key) {
  int keyAt = json.indexOf(String("\"") + key + "\":");
  if (keyAt < 0) return "";
  int start = json.indexOf('"', json.indexOf(':', keyAt));
  int end = json.indexOf('"', start + 1);
  if (start < 0 || end < 0) return "";
  return json.substring(start + 1, end);
}

String deviceIdBody() { return String("{\"device_id\":\"") + deviceId + "\"}"; }

// Ask for this light's own token. The server hands it out once you approve the light.
void askToPair() {
  String reply;
  int code = request("/api/devices/claims", ENROLLMENT_TOKEN, deviceIdBody(), reply);
  String token = code == 200 ? jsonText(reply, "token") : String();
  if (token.length() > 0) {
    deviceToken = token;
    prefs.putString("token", token);
    Serial.println("Paired");
    return;
  }
  pattern = code < 0 ? NO_CONNECTION : SERVER_ERROR;
  if (code == 202) Serial.println("Waiting for you to approve " + deviceId);
  if (code == 401) Serial.println("Check ENROLLMENT_TOKEN in secrets.h");
  if (code == 409) Serial.println("Already paired: delete " + deviceId + " on the server first");
}

// Ask for the status and show it.
void checkStatus() {
  String reply;
  int code = request("/api/status", deviceToken, "", reply);
  String status = code == 200 ? jsonText(reply, "status") : String();
  if (code < 0)                                        pattern = NO_CONNECTION;
  else if (status == "firing")                         pattern = FIRING;
  else if (status == "waiting" || status == "confirmed") pattern = OFF;
  else                                                 pattern = SERVER_ERROR;
  Serial.println("Status: " + status);

  if (code == 401) {  // this light was deleted on the server: pair again
    Serial.println("Token rejected, pairing again");
    deviceToken = "";
    prefs.remove("token");
  }
}

// ---- Main program ----

void connectWifi() {
  pattern = NO_CONNECTION;
  Serial.println("Connecting to Wi-Fi");
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) delay(50);
  Serial.println(WiFi.status() == WL_CONNECTED ? "Connected" : "No Wi-Fi, trying again");
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_LED, OUTPUT);
  pinMode(PIN_BUTTON, INPUT_PULLUP);

  digitalWrite(PIN_LED, HIGH);  // on for a second, to show that the LED works
  delay(1000);
  ticker.attach_ms(50, tick);

  uint64_t mac = ESP.getEfuseMac();
  const uint8_t* m = (const uint8_t*)&mac;
  char id[16];
  snprintf(id, sizeof id, "rl-%02x%02x%02x%02x%02x%02x", m[0], m[1], m[2], m[3], m[4], m[5]);
  deviceId = id;
  Serial.println("Device id: " + deviceId);

  prefs.begin("reminder", false);
  deviceToken = prefs.getString("token", "");
}

void loop() {
  static unsigned long lastCheckMs = 0;
  static bool checkNow = true;

  if (WiFi.status() != WL_CONNECTED) {
    connectWifi();
    checkNow = true;
    return;
  }

  if (pressed) {
    // If this fails the reminder is still firing, so the light starts blinking again.
    String reply;
    pressed = false;
    request("/api/confirmations", deviceToken, deviceIdBody(), reply);
    checkNow = true;
  }

  if (checkNow || millis() - lastCheckMs >= CHECK_INTERVAL_MS) {
    checkNow = false;
    lastCheckMs = millis();
    if (deviceToken.length() == 0) askToPair();
    if (deviceToken.length() > 0) checkStatus();
  }
  delay(10);
}
