// Fake ESP32 WiFi for the PC simulation. The test turns the network on and off with
// the "wifi up" / "wifi down" commands (see sim.cpp).
#pragma once

#include "Arduino.h"

#define WIFI_STA 1

typedef enum {
  WL_IDLE_STATUS = 0,
  WL_NO_SSID_AVAIL = 1,
  WL_CONNECTED = 3,
  WL_CONNECT_FAILED = 4,
  WL_DISCONNECTED = 6
} wl_status_t;

class WiFiClass {
 public:
  bool mode(int) { return true; }
  wl_status_t begin(const char* ssid, const char* pass);
  wl_status_t status();
  IPAddress localIP();
};
extern WiFiClass WiFi;

class WiFiClient {
 public:
  virtual ~WiFiClient() {}
  virtual bool isSecure() const { return false; }
};
