// Chan doan phan cung: LED, cam bien van tay (thu ca 2 kieu dau TX/RX), LCD I2C
// LED -> 330ohm -> GPIO23 | AS608: TX->GPIO16, RX->GPIO17 (kieu "dung") | LCD SDA 21, SCL 22

#include <Wire.h>
#include <Adafruit_Fingerprint.h>

const int LED_PIN = 23;
const int PIN_A = 16;
const int PIN_B = 17;

Adafruit_Fingerprint finger(&Serial2);

bool tryFinger(int rxPin, int txPin, long baud) {
  Serial2.end();
  Serial2.begin(baud, SERIAL_8N1, rxPin, txPin);
  finger.begin(baud);
  delay(250);
  return finger.verifyPassword();
}

void blinkLed(int n) {
  for (int i = 0; i < n; i++) {
    digitalWrite(LED_PIN, HIGH); delay(250);
    digitalWrite(LED_PIN, LOW);  delay(250);
  }
}

void scanFinger() {
  const long bauds[] = {57600, 9600, 115200};
  for (long b : bauds) {
    if (tryFinger(PIN_A, PIN_B, b)) {
      Serial.printf("[VAN TAY] OK! Dau DUNG: TX cam bien->GPIO%d, RX cam bien->GPIO%d, baud %ld\n", PIN_A, PIN_B, b);
      finger.getTemplateCount();
      Serial.printf("[VAN TAY] da luu %d van tay\n", finger.templateCount);
      return;
    }
  }
  for (long b : bauds) {
    if (tryFinger(PIN_B, PIN_A, b)) {
      Serial.printf("[VAN TAY] Cam bien tra loi nhung dau NGUOC: hay DOI cho 2 day TX/RX (baud %ld)\n", b);
      return;
    }
  }
  Serial.println("[VAN TAY] Khong thay cam bien o ca 2 kieu dau -> kiem tra nguon 3V3/GND va day co chac khong");
}

void scanI2c() {
  Wire.begin(21, 22);
  int n = 0;
  for (uint8_t a = 1; a < 127; a++) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) { Serial.printf("[I2C] thay thiet bi o 0x%02X\n", a); n++; }
  }
  if (!n) Serial.println("[I2C] khong thay LCD (hoac chua noi)");
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_PIN, OUTPUT);
  delay(1000);
  Serial.println("\n=== CHAN DOAN PHAN CUNG ===");
  Serial.println("[LED] nhay 3 lan o GPIO23...");
  blinkLed(3);
  Serial.println("[LED] xong (neu LED khong nhay: kiem tra chan GPIO23, dien tro, chieu LED)");
  scanI2c();
  scanFinger();
  Serial.println("=== xong, se do lai van tay moi 5 giay ===");
}

void loop() {
  delay(5000);
  scanFinger();
  blinkLed(1);
}
