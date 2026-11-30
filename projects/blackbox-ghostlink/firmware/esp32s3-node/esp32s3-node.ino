/* BLACKBOX ESP32-S3 node heartbeat / radio-independent local telemetry.
   Compatible with Arduino ESP32 core (board must have working Wi-Fi).
   No external sensor library is required. Reports actual firmware uptime,
   RSSI and free heap; those are device diagnostic metrics, NOT hazard detectors.
   Never hardcode passwords in files committed to a repository.
*/
#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>
#include <Preferences.h>
#include <sodium.h>
#include <time.h>
#include "secrets.h"

#ifndef BLACKBOX_WIFI_SSID
#error "Create secrets.h using secrets.example.h and configure credentials."
#endif
#ifndef BLACKBOX_NODE_ID
#error "BLACKBOX_NODE_ID is required"
#endif

static const uint32_t POST_INTERVAL_MS = 60000;
uint32_t lastPost = 0;

void connectWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  WiFi.mode(WIFI_STA);
  WiFi.begin(BLACKBOX_WIFI_SSID, BLACKBOX_WIFI_PASSWORD);
  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && (millis() - start) < 12000) {
    delay(200);
  }
}

void postTelemetry() {
  if (WiFi.status() != WL_CONNECTED) return;
  if (time(nullptr) < 1700000000) return;  // TLS requires a clock (RTC or local NTP).
  WiFiClientSecure client;
  client.setCACert(BLACKBOX_CA);
  HTTPClient http;
  if (!http.begin(client, BLACKBOX_SERVER_URL)) {
    Serial.println("HTTP init failed");
    return;
  }
  http.setConnectTimeout(5000);  // Bound a missing gateway's impact.
  http.setTimeout(5000);
  http.setReuse(false);
  http.addHeader("Content-Type", "application/json");
  Preferences prefs;
  if (!prefs.begin("bb-telemetry", false)) return;
  uint64_t seq = prefs.getULong64("seq", 0) + 1;
  bool saved = seq > 0 && prefs.putULong64("seq", seq) == sizeof(seq);
  prefs.end();
  if (!saved) return;
  String payload = String("{\"node_id\":\"") + BLACKBOX_NODE_ID +
    "\",\"seq\":" + String((unsigned long long)seq) + ",\"values\":{\"uptime_s\":" + String(millis()/1000) +
    ",\"wifi_rssi_dbm\":" + String(WiFi.RSSI()) +
    ",\"heap_free_bytes\":" + String(ESP.getFreeHeap()) + "}}";
  uint8_t seed[crypto_sign_SEEDBYTES], secretKey[crypto_sign_SECRETKEYBYTES], publicKey[crypto_sign_PUBLICKEYBYTES];
  if (sodium_hex2bin(seed, sizeof(seed), BLACKBOX_SEED_HEX, strlen(BLACKBOX_SEED_HEX),
                     nullptr, nullptr, nullptr) != 0) return;
  crypto_sign_seed_keypair(publicKey, secretKey, seed);
  constexpr char domain[] = "BLACKBOX/telemetry/v1";  // Include its NUL terminator in the signature.
  uint8_t message[512], signature[crypto_sign_BYTES];
  size_t size = sizeof(domain) + payload.length();
  if (size > sizeof(message)) return;
  memcpy(message, domain, sizeof(domain));
  memcpy(message + sizeof(domain), payload.c_str(), payload.length());
  int signedOk = crypto_sign_detached(signature, nullptr, message, size, secretKey);
  sodium_memzero(seed, sizeof(seed));
  sodium_memzero(secretKey, sizeof(secretKey));
  if (signedOk != 0) return;
  char hex[2 * crypto_sign_BYTES + 1];
  sodium_bin2hex(hex, sizeof(hex), signature, sizeof(signature));
  http.addHeader("X-Node-Signature", hex);
  const int result = http.POST(payload);
  Serial.print("BLACKBOX HTTP: "); Serial.println(result);
  http.end();
}

void setup() {
  Serial.begin(115200);
  delay(500);
  connectWifi();
  configTime(0, 0, BLACKBOX_LAN_CLOCK);
  if (sodium_init() < 0) ESP.restart();
  // Report at startup only if network is accessible.
  postTelemetry();
  lastPost = millis();
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) connectWifi();
  if (millis() - lastPost >= POST_INTERVAL_MS) {
    lastPost = millis();
    postTelemetry();
  }
  delay(100);
}
