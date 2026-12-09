// Desk Reminder Light - prototype (REST client)
// Board: Arduino Nano ESP32
//
// Light (docs/decisions/0009-light-display-for-reminders-api.md):
//   steady green          = waiting (nothing due)
//   blinking red          = firing (do it now)
//   blinking green        = confirmed (done)
//   both blink together   = error (no Wi-Fi, server unreachable or reporting an error)
//   red and green in turn = pairing
//
// The device is a CLIENT of the server (contract: docs/api-v2.md, docs/openapi.yaml):
//   - Pairing: with no token stored, it asks to be paired with
//         POST <SERVER_URL>/api/devices/claims   {"device_id":"rl-<mac>"}
//     using the shared ENROLLMENT_TOKEN, every 10 s, until you approve it on the
//     server. Red and green take turns meanwhile. The token it gets is kept in flash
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
const unsigned long BLINK_MS          = 500;    // on (or off) time of every blink pattern

// ---- Wiring (change if you wire differently) ----
// Each LED: pin -> resistor -> LED anode, LED cathode -> GND
// Button: one leg to pin, other leg to GND (internal pull-up used)
const int PIN_RED    = D2;
const int PIN_GREEN  = D3;
const int PIN_BUTTON = D4;

// What the server last said (or what a button press made it locally).
enum Status { STATUS_WAITING, STATUS_FIRING, STATUS_CONFIRMED };
Status currentStatus = STATUS_WAITING;
// True while the last exchange with the server failed; the light then shows the
// error pattern until an exchange succeeds again.
bool serverError = false;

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

enum Pattern { PAT_WAITING, PAT_FIRING, PAT_CONFIRMED, PAT_ERROR, PAT_PAIRING };

const char* patternName(Pattern p) {
  switch (p) {
    case PAT_FIRING:    return "firing (blinking red)";
    case PAT_CONFIRMED: return "confirmed (blinking green)";
    case PAT_ERROR:     return "error (both blinking)";
    case PAT_PAIRING:   return "pairing (red and green in turn)";
    default:            return "waiting (green)";
  }
}

bool isPaired();

Pattern currentPattern() {
  if (WiFi.status() != WL_CONNECTED || serverError) return PAT_ERROR;
  if (!isPaired()) return PAT_PAIRING;
  if (currentStatus == STATUS_FIRING) return PAT_FIRING;
  if (currentStatus == STATUS_CONFIRMED) return PAT_CONFIRMED;
  return PAT_WAITING;
}

// Drive the LEDs for pattern p at the current time. Call it often.
void showPattern(Pattern p) {
  bool phase = (millis() / BLINK_MS) % 2 == 0;  // first half of each blink: on
  bool red = false, green = false;
  switch (p) {
    case PAT_WAITING:   green = true; break;
    case PAT_FIRING:    red = phase; break;
    case PAT_CONFIRMED: green = phase; break;
    case PAT_ERROR:     red = green = phase; break;
    case PAT_PAIRING:   red = phase; green = !phase; break;
  }
  digitalWrite(PIN_RED,   red   ? HIGH : LOW);
  digitalWrite(PIN_GREEN, green ? HIGH : LOW);
}

// Show the current pattern; log it when it changes.
Pattern shownPattern = PAT_WAITING;
bool patternLogged = false;
void updateLeds() {
  Pattern p = currentPattern();
  if (!patternLogged || p != shownPattern) {
    shownPattern = p;
    patternLogged = true;
    Serial.print("Light -> ");
    Serial.println(patternName(p));
  }
  showPattern(p);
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
  serverError = false;
  currentStatus = STATUS_WAITING;
  lastClaimMs = 0;                    // claim right away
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

  // Anything but "pending" or "approved" is an error the user must see.
  serverError = true;
  if (code == 202) {
    serverError = false;
    Serial.print("Waiting for approval of ");
    Serial.println(deviceId);
  } else if (code == 200) {
    String token = jsonValue(body, "token");
    if (token.length() == 0) {
      Serial.print("Unexpected reply: ");
      Serial.println(body);
      return;
    }
    serverError = false;
    storeToken(token);
    Serial.println("Paired: token stored");
    currentStatus = STATUS_WAITING;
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
    serverError = true;
    return false;
  }
  String body = http.getString();
  http.end();

  String s = jsonValue(body, "status");
  if (s == "firing")         currentStatus = STATUS_FIRING;
  else if (s == "confirmed") currentStatus = STATUS_CONFIRMED;
  else if (s == "waiting")   currentStatus = STATUS_WAITING;
  else {
    if (s == "error") {
      Serial.println("Server reports status error");
    } else {
      Serial.print("Unexpected reply: ");
      Serial.println(body);
    }
    // Keep the last status, so a press still confirms once the server recovers.
    serverError = true;
    return false;
  }
  serverError = false;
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

  serverError = false;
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
  serverError = true;
  return false;                       // network error or 5xx: retry
}

void connectWifi() {
  Serial.print("Connecting to WiFi");
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) {
    updateLeds();                     // error pattern: both blink while there is no Wi-Fi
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
  updateLeds();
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
        // Deliberate: no state change while offline. The error pattern
        // tells the user something is wrong. See docs/decisions/0007.
        Serial.println("Ignored: no WiFi");
      } else if (!isPaired()) {
        Serial.println("Ignored: not paired");
      } else if (currentStatus == STATUS_FIRING) {  // confirm the reminders
        // Last status from the server was firing. This also works while the
        // server is unreachable: the confirmation is retried until it arrives.
        currentStatus = STATUS_CONFIRMED;
        updateLeds();                   // show it before the request, which can take seconds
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

  // Quick LED self-test: red, then green, then off
  Serial.println("Self-test: red");
  digitalWrite(PIN_RED, HIGH);  digitalWrite(PIN_GREEN, LOW);  delay(400);
  Serial.println("Self-test: green");
  digitalWrite(PIN_RED, LOW);   digitalWrite(PIN_GREEN, HIGH); delay(400);
  digitalWrite(PIN_GREEN, LOW);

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

  updateLeds();
  delay(5);
}
