// Desk Reminder Light - prototype (REST client)
// Board: Arduino Nano ESP32
//
// Light:  off = nothing due (waiting) | red = do it now (firing)
//         green = done (confirmed)
//
// The device is a CLIENT of the server (contract: docs/api-v2.md, docs/openapi.yaml):
//   - Pairing: with no token stored, it asks to be paired with
//         POST <SERVER_URL>/api/devices/claims   {"device_id":"rl-<mac>"}
//     using the shared ENROLLMENT_TOKEN, every 10 s, until you approve it on the
//     server. Red and green alternate meanwhile. The token it gets is kept in flash
//     (Preferences), so it survives power cuts and reflashing.
//   - Then every few seconds it polls   GET  <SERVER_URL>/api/status
//         reply (JSON):   {"status":"firing"}  (waiting / firing / confirmed / error)
//   - When you press the button while the light is red, it turns green right away
//     and reports   POST <SERVER_URL>/api/confirmations   {"device_id":"rl-<mac>"}
//     (retried until the server accepts it, so no confirmation is lost)
//   - If the server answers 401 to its token (the device was deleted), it forgets
//     the token and pairs again.

#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <Preferences.h>

// ---- Secrets: WIFI_SSID, WIFI_PASS, SERVER_URL, ENROLLMENT_TOKEN ----
// Copy secrets.h.example to secrets.h (next to this file) and fill it in.
// secrets.h is gitignored so credentials never get committed. It holds only values
// shared by every light; each light's own token lives in flash.
#include "secrets.h"

// ---- Settings ----

const unsigned long POLL_INTERVAL_MS  = 10000;  // how often to ask the server
const unsigned long RETRY_INTERVAL_MS = 5000;   // retry a failed confirmation
const unsigned long CLAIM_INTERVAL_MS = 10000;  // repeat the pairing claim
const unsigned long PAIR_BLINK_MS     = 500;    // red/green alternation while pairing

// ---- Wiring (change if you wire differently) ----
// Each LED: pin -> resistor -> LED anode, LED cathode -> GND
// Button: one leg to pin, other leg to GND (internal pull-up used)
const int PIN_RED    = D2;
const int PIN_GREEN  = D3;
const int PIN_BUTTON = D4;

enum LightState { STATE_OFF, STATE_RED, STATE_GREEN };
LightState currentState = STATE_OFF;

String deviceId;     // "rl-" + factory MAC, lowercase hex
String deviceToken;  // empty until paired
Preferences prefs;

// A button press that still has to be reported to the server
bool pendingConfirmation = false;
unsigned long lastRetryMs = 0;

unsigned long lastPollMs = 0;
unsigned long lastClaimMs = 0;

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

void showLeds(LightState s) {
  digitalWrite(PIN_RED,   s == STATE_RED   ? HIGH : LOW);
  digitalWrite(PIN_GREEN, s == STATE_GREEN ? HIGH : LOW);
}

void applyState(LightState s) {
  currentState = s;
  showLeds(s);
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

// "rl-" plus the factory MAC in the usual byte order, e.g. rl-a1b2c3d4e5f6.
String makeDeviceId() {
  uint64_t mac = ESP.getEfuseMac();  // first MAC byte is the lowest byte
  const char* hex = "0123456789abcdef";
  String id = "rl-";
  for (int i = 0; i < 6; i++) {
    uint8_t b = (uint8_t)(mac >> (8 * i));
    id += hex[b >> 4];
    id += hex[b & 0x0f];
  }
  return id;
}

bool isPaired() { return deviceToken.length() > 0; }

void storeToken(const String& token) {
  deviceToken = token;
  prefs.putString("token", token);
}

// The server no longer accepts our token: forget it and pair again.
void forgetToken() {
  Serial.println("Token rejected (401): forgetting it and pairing again");
  deviceToken = "";
  prefs.remove("token");
  pendingConfirmation = false;
  lastClaimMs = 0;                    // claim right away
  applyState(STATE_OFF);
}

void beginRequest(HTTPClient& http, const String& url, const String& token) {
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
  http.addHeader("Authorization", String("Bearer ") + token);
}

String deviceIdBody() {
  return String("{\"device_id\":\"") + deviceId + "\"}";
}

// Ask to be paired. Stores the token once the server has approved this light.
void claimDevice() {
  HTTPClient http;
  beginRequest(http, String(SERVER_URL) + "/api/devices/claims", ENROLLMENT_TOKEN);
  http.addHeader("Content-Type", "application/json");
  int code = http.POST(deviceIdBody());
  String body = code > 0 ? http.getString() : String();
  http.end();

  if (code == 202) {
    Serial.print("Waiting for approval of ");
    Serial.println(deviceId);
  } else if (code == 200) {
    String token = jsonValue(body, "token");
    if (token.length() == 0) {
      Serial.print("Unexpected reply: ");
      Serial.println(body);
      return;
    }
    storeToken(token);
    Serial.println("Paired: token stored");
    applyState(STATE_OFF);
    lastPollMs = 0;                   // poll right away
  } else if (code == 409) {
    Serial.println("Claim refused (409): already paired. Delete this device on the server to pair again");
  } else if (code == 401 || code == 403) {
    Serial.print("Claim refused, HTTP ");
    Serial.print(code);
    Serial.println(": check ENROLLMENT_TOKEN");
  } else {
    Serial.print("Claim failed, HTTP ");
    Serial.println(code);
  }
}

// Ask the server what the light should show.
bool fetchStatus() {
  HTTPClient http;
  beginRequest(http, String(SERVER_URL) + "/api/status", deviceToken);
  int code = http.GET();
  if (code == 401) {
    http.end();
    forgetToken();
    return false;
  }
  if (code != 200) {
    Serial.print("Poll failed, HTTP ");
    Serial.println(code);
    http.end();
    return false;
  }
  String body = http.getString();
  http.end();

  String s = jsonValue(body, "status");
  LightState next;
  if (s == "firing")         next = STATE_RED;
  else if (s == "confirmed") next = STATE_GREEN;
  else if (s == "waiting")   next = STATE_OFF;
  else if (s == "error") {
    // Server fault: keep showing the last state, like an unreachable server.
    Serial.println("Server reports status error");
    return false;
  } else {
    Serial.print("Unexpected reply: ");
    Serial.println(body);
    return false;
  }
  if (next != currentState) applyState(next);
  return true;
}

// Tell the server the firing reminders were confirmed with the button.
// Returns true when there is nothing left to retry.
bool postConfirmation() {
  HTTPClient http;
  beginRequest(http, String(SERVER_URL) + "/api/confirmations", deviceToken);
  http.addHeader("Content-Type", "application/json");
  int code = http.POST(deviceIdBody());
  String body = code > 0 ? http.getString() : String();
  http.end();
  Serial.print("Confirmation POST -> HTTP ");
  Serial.println(code);

  if (code >= 200 && code < 300) {
    Serial.print("Confirmed: ");
    Serial.println(jsonValue(body, "confirmed"));
    return true;
  }
  if (code == 401) {
    forgetToken();
    return true;
  }
  if (code >= 400 && code < 500) {
    // The server will never accept this request; retrying cannot help.
    Serial.print("Confirmation dropped: ");
    Serial.println(body);
    return true;
  }
  return false;                       // network error or 5xx: retry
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
  showLeds(currentState);  // restore LEDs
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
      } else if (!isPaired()) {
        Serial.println("Ignored: not paired");
      } else if (currentState == STATE_RED) {  // confirm the reminders
        applyState(STATE_GREEN);
        pendingConfirmation = true;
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

  deviceId = makeDeviceId();
  prefs.begin("reminder", false);
  deviceToken = prefs.getString("token", "");
  Serial.print("Device id: ");
  Serial.println(deviceId);
  Serial.println(isPaired() ? "Token found" : "No token: pairing");

  connectWifi();
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    connectWifi();
  }

  checkButton();

  unsigned long now = millis();

  if (!isPaired()) {
    // Pairing pattern: red and green take turns.
    showLeds((now / PAIR_BLINK_MS) % 2 ? STATE_GREEN : STATE_RED);
    if (WiFi.status() == WL_CONNECTED &&
        (lastClaimMs == 0 || now - lastClaimMs >= CLAIM_INTERVAL_MS)) {
      lastClaimMs = now ? now : 1;
      claimDevice();
    }
  } else if (pendingConfirmation) {
    // Report the button press first; don't let a poll overwrite the
    // green light until the server knows about it.
    if (WiFi.status() == WL_CONNECTED &&
        (lastRetryMs == 0 || now - lastRetryMs >= RETRY_INTERVAL_MS)) {
      lastRetryMs = now ? now : 1;
      if (postConfirmation()) {
        pendingConfirmation = false;
        lastPollMs = 0;                 // refresh state right after
      }
    }
  } else if (WiFi.status() == WL_CONNECTED &&
             (lastPollMs == 0 || now - lastPollMs >= POLL_INTERVAL_MS)) {
    lastPollMs = now ? now : 1;
    fetchStatus();
  }

  delay(5);
}
