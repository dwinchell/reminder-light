// Desk Reminder Light - prototype (REST client)
// Board: Arduino Nano ESP32
//
// States:  off = nothing to do | red = do it now | green = done
//
// The device is a CLIENT of your web app:
//   - every few seconds it polls   GET  <SERVER_URL>/api/light
//         expected reply (JSON):   {"state":"red","reminder_id":"abc123"}
//         state is "red", "green" or "off"; reminder_id is optional
//   - when you press the button while the light is red, it turns green
//     right away and reports   POST <SERVER_URL>/api/completions
//         body (JSON):           {"reminder_id":"abc123","source":"button"}
//     (retried until the server accepts it, so no completion is lost)
//
// Every request carries the header:  Authorization: Bearer <DEVICE_TOKEN>
// (the DEVICE token can only read state and report completions)
// Full contract: docs/api.md

#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>

// ---- Secrets: WIFI_SSID, WIFI_PASS, SERVER_URL, DEVICE_TOKEN ----
// Copy secrets.h.example to secrets.h (next to this file) and fill it in.
// secrets.h is gitignored so credentials never get committed.
#include "secrets.h"

// ---- Settings ----

const unsigned long POLL_INTERVAL_MS  = 10000;  // how often to ask the server
const unsigned long RETRY_INTERVAL_MS = 5000;   // retry a failed completion

// ---- Wiring (change if you wire differently) ----
// Each LED: pin -> resistor -> LED anode, LED cathode -> GND
// Button: one leg to pin, other leg to GND (internal pull-up used)
const int PIN_RED    = D2;
const int PIN_GREEN  = D3;
const int PIN_BUTTON = D4;

enum LightState { STATE_OFF, STATE_RED, STATE_GREEN };
LightState currentState = STATE_OFF;
String currentReminderId = "";

// A button press that still has to be reported to the server
bool pendingCompletion = false;
String pendingReminderId = "";
unsigned long lastRetryMs = 0;

unsigned long lastPollMs = 0;

WiFiClientSecure secureClient;
WiFiClient plainClient;

// Button debounce
bool lastButtonReading = HIGH;
bool buttonStable = HIGH;
unsigned long lastDebounceMs = 0;
const unsigned long DEBOUNCE_MS = 40;

const char* stateName(LightState s) {
  switch (s) {
    case STATE_RED:   return "red";
    case STATE_GREEN: return "green";
    default:          return "off";
  }
}

void applyState(LightState s) {
  currentState = s;
  digitalWrite(PIN_RED,   s == STATE_RED   ? HIGH : LOW);
  digitalWrite(PIN_GREEN, s == STATE_GREEN ? HIGH : LOW);
  Serial.print("State -> ");
  Serial.println(stateName(s));
}

// Very small JSON helper: returns the value of "key" as text, or "".
// Works for {"key":"text"} and {"key":123}. Fine for flat replies.
String jsonValue(const String& body, const char* key) {
  String needle = String("\"") + key + "\"";
  int k = body.indexOf(needle);
  if (k < 0) return "";
  int colon = body.indexOf(':', k + needle.length());
  if (colon < 0) return "";
  int i = colon + 1;
  while (i < (int)body.length() && body[i] == ' ') i++;
  bool quoted = (i < (int)body.length() && body[i] == '"');
  if (quoted) i++;
  int end = i;
  while (end < (int)body.length()) {
    char c = body[end];
    if (quoted ? (c == '"') : (c == ',' || c == '}' || c == ' ')) break;
    end++;
  }
  String v = body.substring(i, end);
  if (v == "null") return "";
  return v;
}

void beginRequest(HTTPClient& http, const String& url) {
  if (url.startsWith("https")) {
    // PROTOTYPE SHORTCUT: skips certificate checking. Before you rely on
    // this for real, load your server's root CA with
    // secureClient.setCACert(...) instead of setInsecure().
    secureClient.setInsecure();
    http.begin(secureClient, url);
  } else {
    http.begin(plainClient, url);
  }
  http.setTimeout(8000);
  http.addHeader("Authorization", String("Bearer ") + DEVICE_TOKEN);
}

// Ask the server what the light should show.
bool fetchState() {
  HTTPClient http;
  beginRequest(http, String(SERVER_URL) + "/api/light");
  int code = http.GET();
  if (code != 200) {
    Serial.print("Poll failed, HTTP ");
    Serial.println(code);
    http.end();
    return false;
  }
  String body = http.getString();
  http.end();

  String s = jsonValue(body, "state");
  s.toLowerCase();
  LightState next;
  if (s == "red")        next = STATE_RED;
  else if (s == "green") next = STATE_GREEN;
  else if (s == "off")   next = STATE_OFF;
  else {
    Serial.print("Unexpected reply: ");
    Serial.println(body);
    return false;
  }
  currentReminderId = jsonValue(body, "reminder_id");
  if (next != currentState) applyState(next);
  return true;
}

// Tell the server the reminder was completed with the button.
bool postCompletion(const String& reminderId) {
  HTTPClient http;
  beginRequest(http, String(SERVER_URL) + "/api/completions");
  http.addHeader("Content-Type", "application/json");
  String payload = String("{\"reminder_id\":\"") + reminderId +
                   "\",\"source\":\"button\"}";
  int code = http.POST(payload);
  http.end();
  Serial.print("Completion POST -> HTTP ");
  Serial.println(code);
  return code >= 200 && code < 300;
}

void connectWifi() {
  Serial.print("Connecting to WiFi");
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) {
    // Blink both LEDs while connecting
    digitalWrite(PIN_RED,   (millis() / 250) % 2);
    digitalWrite(PIN_GREEN, (millis() / 250) % 2);
    delay(50);
    Serial.print(".");
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("Connected. IP address: ");
    Serial.println(WiFi.localIP());
  } else {
    Serial.println("WiFi connect failed, will retry.");
  }
  applyState(currentState);  // restore LEDs
}

void checkButton() {
  bool reading = digitalRead(PIN_BUTTON);
  if (reading != lastButtonReading) {
    lastDebounceMs = millis();
    lastButtonReading = reading;
  }
  if (millis() - lastDebounceMs > DEBOUNCE_MS && reading != buttonStable) {
    buttonStable = reading;
    if (buttonStable == LOW) {          // pressed
      Serial.println("Button pressed");
      if (WiFi.status() != WL_CONNECTED) {
        // Deliberate: no state change while offline. The blinking LEDs
        // tell the user something is wrong. See docs/decisions/0007.
        Serial.println("Ignored: no WiFi");
      } else if (currentState == STATE_RED) {  // mark reminder as done
        applyState(STATE_GREEN);
        pendingCompletion = true;
        pendingReminderId = currentReminderId;
        lastRetryMs = 0;                // report it right away
      }
    }
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_RED, OUTPUT);
  pinMode(PIN_GREEN, OUTPUT);
  pinMode(PIN_BUTTON, INPUT_PULLUP);
  applyState(STATE_OFF);

  // Quick LED self-test: red, then green
  applyState(STATE_RED);   delay(400);
  applyState(STATE_GREEN); delay(400);
  applyState(STATE_OFF);

  connectWifi();
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    connectWifi();
  }

  checkButton();

  unsigned long now = millis();

  if (pendingCompletion) {
    // Report the button press first; don't let a poll overwrite the
    // green light until the server knows about it.
    if (WiFi.status() == WL_CONNECTED &&
        (lastRetryMs == 0 || now - lastRetryMs >= RETRY_INTERVAL_MS)) {
      lastRetryMs = now ? now : 1;
      if (postCompletion(pendingReminderId)) {
        pendingCompletion = false;
        lastPollMs = 0;                 // refresh state right after
      }
    }
  } else if (WiFi.status() == WL_CONNECTED &&
             (lastPollMs == 0 || now - lastPollMs >= POLL_INTERVAL_MS)) {
    lastPollMs = now ? now : 1;
    fetchState();
  }

  delay(5);
}
