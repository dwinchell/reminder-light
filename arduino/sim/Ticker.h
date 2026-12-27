// Fake ESP32 Ticker: sim.cpp calls the function whenever the virtual clock passes a
// multiple of the interval, also while the sketch waits for Wi-Fi or a request.
#pragma once

#include "Arduino.h"

class Ticker {
 public:
  void attach_ms(uint32_t ms, void (*callback)());
};
