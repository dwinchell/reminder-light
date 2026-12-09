// secrets.h for the PC simulation. The test build copies this file next to the sketch
// copy as secrets.h. It holds no real credentials: the server URL and enrollment token
// come from the environment the test sets (SIM_SERVER_URL, SIM_ENROLLMENT_TOKEN).
#pragma once

#include <cstdlib>

inline const char* sim_env(const char* name, const char* fallback) {
  const char* v = std::getenv(name);
  return (v && *v) ? v : fallback;
}

const char* WIFI_SSID = "sim-wifi";
const char* WIFI_PASS = "sim-pass";
const char* SERVER_URL = sim_env("SIM_SERVER_URL", "http://127.0.0.1:8080");
const char* ENROLLMENT_TOKEN = sim_env("SIM_ENROLLMENT_TOKEN", "sim-enrollment-token");
