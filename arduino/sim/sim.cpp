// PC simulation of the Arduino Nano ESP32 running ReminderLight.ino.
//
// Built together with a copy of the sketch (see test_integration.py). It calls setup(),
// prints "@ok ..." and then reads commands from stdin, one per line:
//
//   run <ms>          call loop() until the virtual clock has advanced <ms>
//   button down|up    hold or release the button (active LOW, like INPUT_PULLUP)
//   wifi down|up      take the network away or give it back
//   trace on|off      print "[led] t=<ms> red=<0|1> green=<0|1>" whenever the LEDs
//                     show something new (held for at least one delay())
//   state             report only
//   quit              exit
//
// Every command is answered with one line:  @ok t=<ms> red=<0|1> green=<0|1>
// (unknown commands with "@err ..."). Anything else on stdout is the sketch's Serial
// output or a "[sim] ..." log line. Time is virtual: only delay() advances millis(),
// so a 10 s poll interval takes no real time; HTTP requests are real.

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <sstream>
#include <string>

#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
typedef SOCKET sock_t;
#define SIM_BAD_SOCKET INVALID_SOCKET
#define sim_close closesocket
#else
#include <netdb.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
typedef int sock_t;
#define SIM_BAD_SOCKET (-1)
#define sim_close close
#endif

#include "Arduino.h"
#include "HTTPClient.h"
#include "WiFi.h"

// Provided by the sketch copy (setup/loop) and by the footer the build appends to it
// (pin numbers, so they stay defined only in ReminderLight.ino).
void setup();
void loop();
int sim_pin_red();
int sim_pin_green();
int sim_pin_button();

// ---- Output ----

static bool g_atLineStart = true;

static void out(const char* s) {
  if (!*s) return;
  fputs(s, stdout);
  fflush(stdout);
  g_atLineStart = s[strlen(s) - 1] == '\n';
}

static void outLine(const std::string& s) {
  if (!g_atLineStart) out("\n");
  out((s + "\n").c_str());
}

SerialPort Serial;
void SerialPort::print(const char* s) { out(s); }

// ---- Clock and pins ----

static unsigned long g_now = 0;
static int g_level[64];
static bool g_buttonDown = false;
static bool g_trace = false;

// Trace only LED states that last (are held across a delay), as a person would see them,
// not the zero-time step between the two digitalWrite() calls in applyState().
static int g_tracedRed = -1, g_tracedGreen = -1;

unsigned long millis() { return g_now; }
void delay(unsigned long ms) {
  int red = g_level[sim_pin_red()], green = g_level[sim_pin_green()];
  if (g_trace && (red != g_tracedRed || green != g_tracedGreen)) {
    outLine("[led] t=" + std::to_string(g_now) + " red=" + std::to_string(red) +
            " green=" + std::to_string(green));
    g_tracedRed = red;
    g_tracedGreen = green;
  }
  g_now += ms;
}

void pinMode(uint8_t, uint8_t) {}
void digitalWrite(uint8_t pin, uint8_t val) {
  if (pin < 64) g_level[pin] = val ? HIGH : LOW;
}
int digitalRead(uint8_t pin) {
  if (pin == sim_pin_button()) return g_buttonDown ? LOW : HIGH;
  return pin < 64 ? g_level[pin] : LOW;
}

// ---- WiFi ----

static bool g_wifiUp = true;
static bool g_wifiBegun = false;
static unsigned long g_wifiBegunAt = 0;
static const unsigned long WIFI_JOIN_MS = 300;  // virtual time to join

WiFiClass WiFi;

wl_status_t WiFiClass::begin(const char*, const char*) {
  g_wifiBegun = true;
  g_wifiBegunAt = g_now;
  return status();
}

wl_status_t WiFiClass::status() {
  if (g_wifiBegun && g_wifiUp && g_now - g_wifiBegunAt >= WIFI_JOIN_MS) return WL_CONNECTED;
  return WL_DISCONNECTED;
}

IPAddress WiFiClass::localIP() { return IPAddress(192, 168, 1, 50); }

// ---- HTTPClient over real sockets ----

bool HTTPClient::begin(WiFiClient& client, const String& url) {
  secure_ = client.isSecure();
  headers_.clear();
  body_ = String();
  std::string u = url.str();
  size_t schemeEnd = u.find("://");
  valid_ = schemeEnd != std::string::npos;
  if (!valid_) return false;
  std::string rest = u.substr(schemeEnd + 3);
  size_t slash = rest.find('/');
  std::string hostport = rest.substr(0, slash);
  path_ = slash == std::string::npos ? "/" : rest.substr(slash);
  size_t colon = hostport.find(':');
  host_ = hostport.substr(0, colon);
  port_ = colon == std::string::npos ? (secure_ ? 443 : 80) : atoi(hostport.c_str() + colon + 1);
  return true;
}

void HTTPClient::end() { headers_.clear(); }

void HTTPClient::addHeader(const String& name, const String& value) {
  headers_.emplace_back(name.str(), value.str());
}

int HTTPClient::GET() { return send("GET", nullptr); }
int HTTPClient::POST(const String& payload) { return send("POST", &payload); }

static void setSocketTimeout(sock_t s, unsigned ms) {
#ifdef _WIN32
  DWORD t = ms;
#else
  timeval t{(time_t)(ms / 1000), (suseconds_t)((ms % 1000) * 1000)};
#endif
  setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, (const char*)&t, sizeof t);
  setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, (const char*)&t, sizeof t);
}

int HTTPClient::send(const char* method, const String* payload) {
  body_ = String();
  int code = HTTPC_ERROR_CONNECTION_REFUSED;
  std::string what = std::string(method) + " " + path_;

  if (!valid_ || WiFi.status() != WL_CONNECTED) {
    code = HTTPC_ERROR_NOT_CONNECTED;
  } else if (secure_) {
    outLine("[sim] https is not simulated; use an http:// SERVER_URL");
  } else {
    addrinfo hints{};
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_STREAM;
    addrinfo* res = nullptr;
    sock_t s = SIM_BAD_SOCKET;
    if (getaddrinfo(host_.c_str(), std::to_string(port_).c_str(), &hints, &res) == 0 && res) {
      s = socket(res->ai_family, res->ai_socktype, res->ai_protocol);
      if (s != SIM_BAD_SOCKET && connect(s, res->ai_addr, (int)res->ai_addrlen) != 0) {
        sim_close(s);
        s = SIM_BAD_SOCKET;
      }
      freeaddrinfo(res);
    }
    if (s != SIM_BAD_SOCKET) {
      setSocketTimeout(s, timeoutMs_);
      std::ostringstream req;
      req << method << " " << path_ << " HTTP/1.1\r\n"
          << "Host: " << host_ << ":" << port_ << "\r\n"
          << "User-Agent: ESP32HTTPClient\r\n"
          << "Connection: close\r\n";
      for (auto& h : headers_) req << h.first << ": " << h.second << "\r\n";
      if (payload) req << "Content-Length: " << payload->length() << "\r\n";
      req << "\r\n";
      if (payload) req << payload->str();
      std::string data = req.str();

      if (::send(s, data.data(), (int)data.size(), 0) != (int)data.size()) {
        code = HTTPC_ERROR_SEND_PAYLOAD_FAILED;
      } else {
        std::string resp;
        char buf[1024];
        bool timedOut = false;
        size_t headerEnd = std::string::npos;
        long contentLength = -1;
        for (;;) {
          int n = recv(s, buf, sizeof buf, 0);
          if (n == 0) break;
          if (n < 0) { timedOut = true; break; }
          resp.append(buf, n);
          if (headerEnd == std::string::npos) {
            headerEnd = resp.find("\r\n\r\n");
            if (headerEnd != std::string::npos) {
              std::string head = resp.substr(0, headerEnd);
              for (auto& c : head) c = (char)tolower((unsigned char)c);
              size_t cl = head.find("\r\ncontent-length:");
              if (cl != std::string::npos) contentLength = atol(head.c_str() + cl + 17);
            }
          }
          if (headerEnd != std::string::npos && contentLength >= 0 &&
              resp.size() >= headerEnd + 4 + (size_t)contentLength)
            break;
        }
        if (headerEnd == std::string::npos) {
          code = timedOut ? HTTPC_ERROR_READ_TIMEOUT : HTTPC_ERROR_CONNECTION_LOST;
        } else {
          size_t sp = resp.find(' ');
          code = sp != std::string::npos && sp < headerEnd ? atoi(resp.c_str() + sp + 1)
                                                           : HTTPC_ERROR_CONNECTION_LOST;
          std::string body = resp.substr(headerEnd + 4);
          if (contentLength >= 0 && body.size() > (size_t)contentLength) body.resize(contentLength);
          body_ = String(body);
        }
      }
      sim_close(s);
    }
  }
  outLine("[sim] " + what + " -> " + std::to_string(code));
  return code;
}

// ---- Command loop ----

static void reply() {
  outLine("@ok t=" + std::to_string(g_now) + " red=" + std::to_string(g_level[sim_pin_red()]) +
          " green=" + std::to_string(g_level[sim_pin_green()]));
}

int main() {
#ifdef _WIN32
  WSADATA wsa;
  WSAStartup(MAKEWORD(2, 2), &wsa);
#endif
  setup();
  reply();

  std::string line;
  while (std::getline(std::cin, line)) {
    if (!line.empty() && line.back() == '\r') line.pop_back();
    std::istringstream in(line);
    std::string cmd, arg;
    in >> cmd >> arg;
    if (cmd == "run") {
      unsigned long target = g_now + strtoul(arg.c_str(), nullptr, 10);
      while (g_now < target) loop();
    } else if (cmd == "button" && (arg == "down" || arg == "up")) {
      g_buttonDown = arg == "down";
    } else if (cmd == "wifi" && (arg == "down" || arg == "up")) {
      g_wifiUp = arg == "up";
    } else if (cmd == "trace" && (arg == "on" || arg == "off")) {
      g_trace = arg == "on";
    } else if (cmd == "state") {
    } else if (cmd == "quit") {
      break;
    } else {
      outLine("@err unknown command: " + line);
      continue;
    }
    reply();
  }
#ifdef _WIN32
  WSACleanup();
#endif
  return 0;
}
