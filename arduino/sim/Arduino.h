// Fake Arduino core for running ReminderLight.ino on a PC (integration tests only).
// Implements just what the sketch uses. See docs/testing.md, "Simulated device".
#pragma once

#include <cstdint>
#include <string>

// ---- Pins ----
// Nano ESP32 D2..D4 map to GPIO5..GPIO7. The values only need to be distinct here.
static const uint8_t D2 = 5;
static const uint8_t D3 = 6;
static const uint8_t D4 = 7;

#define HIGH 1
#define LOW 0
#define INPUT 0x01
#define OUTPUT 0x03
#define INPUT_PULLUP 0x05

void pinMode(uint8_t pin, uint8_t mode);
void digitalWrite(uint8_t pin, uint8_t val);
int digitalRead(uint8_t pin);

// ---- Time (virtual clock: only delay() advances it) ----
unsigned long millis();
void delay(unsigned long ms);

// ---- String (subset of Arduino's String) ----
class String {
 public:
  String() {}
  String(const char* s) : s_(s ? s : "") {}
  String(const std::string& s) : s_(s) {}
  explicit String(char c) : s_(1, c) {}
  explicit String(int v) : s_(std::to_string(v)) {}

  unsigned int length() const { return (unsigned int)s_.size(); }
  const char* c_str() const { return s_.c_str(); }
  char operator[](unsigned int i) const { return i < s_.size() ? s_[i] : 0; }

  int indexOf(char c, unsigned int from = 0) const { return pos(s_.find(c, from)); }
  int indexOf(const String& t, unsigned int from = 0) const { return pos(s_.find(t.s_, from)); }
  String substring(unsigned int from, unsigned int to) const {
    if (from > to) { unsigned int t = from; from = to; to = t; }
    if (from >= s_.size()) return String();
    return String(s_.substr(from, to - from));
  }
  String substring(unsigned int from) const { return substring(from, length()); }
  bool startsWith(const String& p) const { return s_.compare(0, p.s_.size(), p.s_) == 0; }
  void toLowerCase() {
    for (auto& c : s_) if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
  }

  String& operator+=(const String& o) { s_ += o.s_; return *this; }
  String& operator+=(const char* o) { s_ += o ? o : ""; return *this; }
  String& operator+=(char c) { s_ += c; return *this; }

  friend String operator+(const String& a, const String& b) { return String(a.s_ + b.s_); }
  friend String operator+(const String& a, const char* b) { return String(a.s_ + (b ? b : "")); }
  friend String operator+(const String& a, char b) { return String(a.s_ + b); }

  bool operator==(const String& o) const { return s_ == o.s_; }
  bool operator==(const char* o) const { return s_ == (o ? o : ""); }
  bool operator!=(const String& o) const { return s_ != o.s_; }
  bool operator!=(const char* o) const { return !(*this == o); }

  const std::string& str() const { return s_; }

 private:
  static int pos(size_t p) { return p == std::string::npos ? -1 : (int)p; }
  std::string s_;
};

// ---- IPAddress ----
class IPAddress {
 public:
  IPAddress(uint8_t a = 0, uint8_t b = 0, uint8_t c = 0, uint8_t d = 0) : o_{a, b, c, d} {}
  String toString() const {
    return String(std::to_string(o_[0]) + "." + std::to_string(o_[1]) + "." +
                  std::to_string(o_[2]) + "." + std::to_string(o_[3]));
  }

 private:
  uint8_t o_[4];
};

// ---- Serial (writes to stdout) ----
class SerialPort {
 public:
  void begin(unsigned long) {}
  void print(const char* s);
  void print(const String& s) { print(s.c_str()); }
  void print(char c) { char b[2] = {c, 0}; print(b); }
  void print(int v) { print(std::to_string(v).c_str()); }
  void print(long v) { print(std::to_string(v).c_str()); }
  void print(unsigned int v) { print(std::to_string(v).c_str()); }
  void print(unsigned long v) { print(std::to_string(v).c_str()); }
  void print(const IPAddress& ip) { print(ip.toString()); }
  void println() { print("\n"); }
  template <typename T>
  void println(const T& v) { print(v); println(); }
};
extern SerialPort Serial;

// ---- ESP (only the factory MAC; set with SIM_MAC, 12 hex digits in MAC order) ----
class EspClass {
 public:
  uint64_t getEfuseMac();
};
extern EspClass ESP;
