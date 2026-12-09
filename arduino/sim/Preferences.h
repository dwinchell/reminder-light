// Fake ESP32 Preferences (NVS) for the PC simulation. Keeps string keys in a file named
// by SIM_NVS_FILE, so a stored token survives a simulated power cut (process restart).
// Without SIM_NVS_FILE it keeps them in memory only.
#pragma once

#include "Arduino.h"

class Preferences {
 public:
  bool begin(const char* name, bool readOnly = false);
  void end() {}
  String getString(const char* key, const String& defaultValue = String());
  size_t putString(const char* key, const String& value);
  bool remove(const char* key);
};
