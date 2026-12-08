// Fake ESP32 HTTPClient: plain HTTP/1.1 over a real TCP socket, so the simulated
// device talks to a real server. Error codes match the ESP32 core where it matters.
#pragma once

#include <utility>
#include <vector>

#include "WiFi.h"

#define HTTPC_ERROR_CONNECTION_REFUSED (-1)
#define HTTPC_ERROR_SEND_PAYLOAD_FAILED (-3)
#define HTTPC_ERROR_NOT_CONNECTED (-4)
#define HTTPC_ERROR_CONNECTION_LOST (-5)
#define HTTPC_ERROR_READ_TIMEOUT (-11)

class HTTPClient {
 public:
  bool begin(WiFiClient& client, const String& url);
  void end();
  void setTimeout(uint16_t ms) { timeoutMs_ = ms; }
  void addHeader(const String& name, const String& value);
  int GET();
  int POST(const String& payload);
  String getString() { return body_; }

 private:
  int send(const char* method, const String* payload);

  bool secure_ = false;
  bool valid_ = false;
  std::string host_, path_;
  int port_ = 80;
  uint16_t timeoutMs_ = 5000;
  std::vector<std::pair<std::string, std::string>> headers_;
  String body_;
};
