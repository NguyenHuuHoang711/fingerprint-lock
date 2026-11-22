// Kiểm tra cảm biến vân tay AS608 trên ESP32 (chỉ cần 4 dây, chưa cần LCD/relay/buzzer)
// AS608 TX -> GPIO16 (RX2) | AS608 RX -> GPIO17 (TX2) | VCC -> 3V3 | GND -> GND

#include <Adafruit_Fingerprint.h>

const int FP_RX_PIN = 16;  // nối với TX của cảm biến
const int FP_TX_PIN = 17;  // nối với RX của cảm biến

Adafruit_Fingerprint finger(&Serial2);

bool tryBaud(long baud) {
  Serial2.end();
  Serial2.begin(baud, SERIAL_8N1, FP_RX_PIN, FP_TX_PIN);
  finger.begin(baud);
  delay(300);
  return finger.verifyPassword();
}

void setup() {
  Serial.begin(115200);
  delay(1000);
  Serial.println("\n=== Kiem tra cam bien AS608 ===");

  const long bauds[] = {57600, 9600, 115200};
  bool found = false;
  for (long b : bauds) {
    Serial.printf("Thu baud %ld ... ", b);
    if (tryBaud(b)) {
      Serial.println("OK");
      Serial.println("Found fingerprint sensor!");
      found = true;
      break;
    }
    Serial.println("khong tra loi");
  }

  if (!found) {
    Serial.println("Did not find fingerprint sensor :(");
    Serial.println("Kiem tra: TX/RX co bi doi cho khong (thu doi 2 day), nguon 3V3, GND chung.");
    return;
  }

  finger.getParameters();
  Serial.printf("Dung luong       : %d van tay\n", finger.capacity);
  Serial.printf("Muc bao mat      : %d\n", finger.security_level);
  Serial.printf("Do dai goi du lieu: %d\n", finger.packet_len);
  Serial.printf("Baud rate        : %d\n", finger.baud_rate);
  finger.getTemplateCount();
  Serial.printf("Da luu           : %d van tay\n", finger.templateCount);
  Serial.println("Dat ngon tay len cam bien de thu doc anh...");
}

void loop() {
  uint8_t p = finger.getImage();
  if (p == FINGERPRINT_OK) {
    Serial.println("Doc duoc anh van tay! Cam bien hoat dong tot.");
    delay(1500);
  }
  delay(100);
}
