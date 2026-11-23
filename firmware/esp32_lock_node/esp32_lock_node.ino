// ESP32-B: NUT KHOA. Hoi host moi 0.4 giay; chi mo relay khi nhan lenh "open" co chu ky HMAC hop le.
// Mat ket noi host / chu ky sai -> relay GIU NGUYEN (dong, an toan).
//
// Day: Relay IN->GPIO26 (kich muc LOW), VCC->5V(VIN), GND | LED->(330ohm)->GPIO23 | Buzzer(+)->GPIO19

#include <WiFi.h>
#include <HTTPClient.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include "mbedtls/md.h"
#include "secrets.h"

const int RELAY_PIN = 26;
const int LED_PIN = 23;
const int BUZZER_PIN = 19;
const bool BUZZER_ENABLED = false;   // false = tam tat bip thuong (chi dung den LED); doi thanh true de bat lai
const bool ALARM_BUZZER = true;      // coi BAO DONG dung chung (nuoc / dot nhap / thu) van keu
const unsigned long ALARM_STALE_MS = 5000;   // mat lien lac host qua lau -> tu tat coi
const bool RELAY_ACTIVE_LOW = true;
const unsigned long OPEN_TIME_MS = 3000;
const unsigned long POLL_MS = 400;

LiquidCrystal_I2C lcd(0x27, 16, 2);   // dia chi I2C 0x27 (that co the la 0x3F)
bool lcdOk = false;
String lastL1, lastL2;
unsigned long lastHostOk = 0;

// chi ve lai khi noi dung doi, tranh nhap nhay
void show(const String& l1, const String& l2 = "") {
  if (l1 == lastL1 && l2 == lastL2) return;
  lastL1 = l1; lastL2 = l2;
  Serial.println("LCD: " + l1 + " | " + l2);
  if (!lcdOk) return;
  lcd.clear();
  lcd.setCursor(0, 0); lcd.print(l1.substring(0, 16));
  lcd.setCursor(0, 1); lcd.print(l2.substring(0, 16));
}

bool doorOpen = false;
unsigned long doorCloseAt = 0;
unsigned long lastPoll = 0;
long lastCmdId = 0;
int alarmCode = 0;               // 0 im, 1 nuoc nguy hiem, 2 dot nhap, 3 thu coi
unsigned long alarmSeen = 0, sirenFlip = 0;
bool sirenOn = false;

String hmacHex(const String& msg) {
  // HMAC-SHA256 theo RFC 2104, dung ham SHA256 cua mbedtls
  const mbedtls_md_info_t* info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
  const uint8_t* key = (const uint8_t*)DEVICE_KEY;
  size_t keyLen = strlen(DEVICE_KEY);
  uint8_t k[64] = {0};
  if (keyLen > 64) mbedtls_md(info, key, keyLen, k);
  else memcpy(k, key, keyLen);

  uint8_t ipad[64], opad[64], inner[32], out[32];
  for (int i = 0; i < 64; i++) { ipad[i] = k[i] ^ 0x36; opad[i] = k[i] ^ 0x5c; }

  mbedtls_md_context_t ctx;
  mbedtls_md_init(&ctx);
  mbedtls_md_setup(&ctx, info, 0);
  mbedtls_md_starts(&ctx);
  mbedtls_md_update(&ctx, ipad, 64);
  mbedtls_md_update(&ctx, (const uint8_t*)msg.c_str(), msg.length());
  mbedtls_md_finish(&ctx, inner);
  mbedtls_md_starts(&ctx);
  mbedtls_md_update(&ctx, opad, 64);
  mbedtls_md_update(&ctx, inner, 32);
  mbedtls_md_finish(&ctx, out);
  mbedtls_md_free(&ctx);

  String s;
  for (int i = 0; i < 32; i++) {
    char b[3];
    sprintf(b, "%02x", out[i]);
    s += b;
  }
  return s;
}

void relay(bool on) { digitalWrite(RELAY_PIN, (on != RELAY_ACTIVE_LOW) ? HIGH : LOW); }

void beep(int ms) {
  if (!BUZZER_ENABLED) { delay(ms); return; }   // giu nguyen nhip thoi gian khi tat coi
  digitalWrite(BUZZER_PIN, HIGH);
  delay(ms);
  digitalWrite(BUZZER_PIN, LOW);
}

String baseUrl() { return String("http://") + HOST_IP + ":" + HOST_PORT; }

void ack(long id, const String& nonce) {
  HTTPClient http;
  http.setConnectTimeout(2000);
  http.setTimeout(2000);
  http.begin(baseUrl() + "/ack");
  http.addHeader("Content-Type", "application/x-www-form-urlencoded");
  String body = "cmd=" + String(id) + "&nonce=" + nonce + "&sig=" + hmacHex("ack|" + nonce + "|" + String(id));
  http.POST(body);
  http.end();
}

void openDoor(long id, const String& nonce) {
  relay(true);
  digitalWrite(LED_PIN, HIGH);
  doorOpen = true;
  doorCloseAt = millis() + OPEN_TIME_MS;
  Serial.printf("MO KHOA (lenh #%ld)\n", id);
  show("MO KHOA", "Lenh #" + String(id));
  beep(300);
  ack(id, nonce);
}

void sirenTick() {
  if (alarmCode > 0 && millis() - alarmSeen > ALARM_STALE_MS) alarmCode = 0;
  if (alarmCode == 0) {
    if (sirenOn) { digitalWrite(BUZZER_PIN, LOW); if (!doorOpen) digitalWrite(LED_PIN, LOW); sirenOn = false; }
    return;
  }
  unsigned long period = alarmCode == 1 ? 250 : (alarmCode == 2 ? 500 : 150);
  if (millis() - sirenFlip < period) return;
  sirenFlip = millis();
  sirenOn = !sirenOn;
  if (ALARM_BUZZER) digitalWrite(BUZZER_PIN, sirenOn ? HIGH : LOW);
  if (!doorOpen) digitalWrite(LED_PIN, sirenOn ? HIGH : LOW);
}

void pollHost() {
  if (WiFi.status() != WL_CONNECTED) return;
  String nonce = String(esp_random(), HEX) + String(esp_random(), HEX);
  String url = baseUrl() + "/poll?v=2&nonce=" + nonce + "&sig=" + hmacHex("poll|" + nonce);

  HTTPClient http;
  http.setConnectTimeout(1500);
  http.setTimeout(1500);
  http.begin(url);
  int code = http.GET();
  String resp = http.getString();
  http.end();
  if (code != 200) return;
  lastHostOk = millis();
  resp.trim();
  // dong 2 (v=2): "alarm <code> <sig>", sig = HMAC(key, "alarm|nonce|code")
  int nl = resp.indexOf('\n');
  if (nl >= 0) {
    String l2 = resp.substring(nl + 1); l2.trim();
    resp = resp.substring(0, nl); resp.trim();
    int a1 = l2.indexOf(' '), a2 = l2.indexOf(' ', a1 + 1);
    if (l2.startsWith("alarm ") && a2 > 0) {
      int ac = l2.substring(a1 + 1, a2).toInt();
      if (ac >= 0 && ac <= 3 && l2.substring(a2 + 1) == hmacHex("alarm|" + nonce + "|" + String(ac))) {
        if (ac != alarmCode) Serial.printf("Coi bao dong: %d -> %d\n", alarmCode, ac);
        alarmCode = ac; alarmSeen = millis();
      } else Serial.println("CANH BAO: lenh coi sai chu ky -> bo qua");
    }
  }
  if (!resp.startsWith("open ")) return;

  // "open <id> <sig>"
  int s1 = resp.indexOf(' ');
  int s2 = resp.indexOf(' ', s1 + 1);
  if (s2 < 0) return;
  long id = resp.substring(s1 + 1, s2).toInt();
  String sig = resp.substring(s2 + 1);

  String expect = hmacHex("open|" + nonce + "|" + String(id));
  if (sig != expect) {
    Serial.println("CANH BAO: lenh mo cua sai chu ky -> bo qua");
    return;
  }
  if (id <= lastCmdId) return;     // da xu ly roi
  lastCmdId = id;
  if (!doorOpen) openDoor(id, nonce);
}

void setup() {
  Serial.begin(115200);
  digitalWrite(RELAY_PIN, RELAY_ACTIVE_LOW ? HIGH : LOW);   // dat muc "tat" truoc khi OUTPUT
  pinMode(RELAY_PIN, OUTPUT);
  pinMode(LED_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  relay(false);
  digitalWrite(LED_PIN, LOW);
  digitalWrite(BUZZER_PIN, LOW);

  Serial.println("\n=== ESP32-B: nut khoa ===");

  Wire.begin(21, 22);
  Wire.beginTransmission(0x27);
  lcdOk = (Wire.endTransmission() == 0);
  Serial.println(lcdOk ? "LCD: thay o 0x27" : "LCD: KHONG thay o 0x27 (kiem tra day SDA/SCL/VCC/GND)");
  if (lcdOk) { lcd.init(); lcd.backlight(); }
  show("Nut khoa", "Khoi dong...");
  for (int i = 0; i < 2; i++) {          // thu LED: nhay 2 lan
    digitalWrite(LED_PIN, HIGH); delay(200);
    digitalWrite(LED_PIN, LOW);  delay(200);
  }
  WiFi.mode(WIFI_STA);
  WiFi.setHostname("khoa-node");
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  unsigned long t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) delay(300);
  if (WiFi.status() == WL_CONNECTED) {
    Serial.println("WiFi OK, IP: " + WiFi.localIP().toString() + ", host: " + HOST_IP);
    show("WiFi OK", WiFi.localIP().toString());
    delay(1500);
  } else {
    Serial.println("Chua co WiFi, se thu lai");
    show("Chua co WiFi", "Dang thu lai");
  }
}

void loop() {
  if (doorOpen && (long)(millis() - doorCloseAt) >= 0) {
    relay(false);
    digitalWrite(LED_PIN, LOW);
    doorOpen = false;
    Serial.println("Khoa da dong lai");
    show("Khoa dong", "Cho lenh...");
  }

  static unsigned long lastWifi = 0;
  if (WiFi.status() != WL_CONNECTED && millis() - lastWifi > 20000) {
    lastWifi = millis();
    WiFi.reconnect();
  }

  sirenTick();

  if (!doorOpen) {
    if (alarmCode == 1) show("BAO DONG NUOC!", "Xem app/khoa van");
    else if (alarmCode == 2) show("CANH BAO", "DOT NHAP!");
    else if (alarmCode == 3) show("Thu coi bao dong", "");
    else if (WiFi.status() != WL_CONNECTED) show("Mat WiFi", "Dang ket noi...");
    else if (millis() - lastHostOk > 5000) show("Mat ket noi host", HOST_IP);
    else show("Khoa dong", "Cho lenh...");
  }

  if (!doorOpen && millis() - lastPoll >= POLL_MS) {
    lastPoll = millis();
    pollHost();
  }
  delay(5);
}
