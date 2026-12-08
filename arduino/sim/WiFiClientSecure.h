// Fake WiFiClientSecure. The simulation has no TLS: an https SERVER_URL fails every
// request with -1 (see HTTPClient in sim.cpp). Use an http:// URL in tests.
#pragma once

#include "WiFi.h"

class WiFiClientSecure : public WiFiClient {
 public:
  void setInsecure() {}
  bool isSecure() const override { return true; }
};
