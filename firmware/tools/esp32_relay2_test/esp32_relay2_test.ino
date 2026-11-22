// Kiểm tra relay 2 kênh: bật/tắt lần lượt từng kênh, nghe tiếng "tách" và nhìn đèn LED trên relay
// IN1 -> GPIO26 | IN2 -> GPIO27 | VCC -> 5V (VIN) | GND -> GND
// CHƯA nối tải vào COM/NO khi test.

const int RELAY1_PIN = 26;
const int RELAY2_PIN = 27;
const bool ACTIVE_LOW = true;   // hầu hết relay module kích mức LOW; nếu ngược thì đổi thành false

void setRelay(int pin, bool on) {
  digitalWrite(pin, (on != ACTIVE_LOW) ? HIGH : LOW);
}

void setup() {
  Serial.begin(115200);
  // đặt mức "tắt" trước khi chuyển sang OUTPUT để relay không nhảy lúc khởi động
  digitalWrite(RELAY1_PIN, ACTIVE_LOW ? HIGH : LOW);
  digitalWrite(RELAY2_PIN, ACTIVE_LOW ? HIGH : LOW);
  pinMode(RELAY1_PIN, OUTPUT);
  pinMode(RELAY2_PIN, OUTPUT);
  setRelay(RELAY1_PIN, false);
  setRelay(RELAY2_PIN, false);
  Serial.println("\n=== Kiem tra relay 2 kenh ===");
  Serial.printf("Che do: %s\n", ACTIVE_LOW ? "kich muc LOW" : "kich muc HIGH");
}

void loop() {
  Serial.println("Kenh 1: BAT");
  setRelay(RELAY1_PIN, true);
  delay(1500);
  setRelay(RELAY1_PIN, false);
  Serial.println("Kenh 1: TAT");
  delay(1000);

  Serial.println("Kenh 2: BAT");
  setRelay(RELAY2_PIN, true);
  delay(1500);
  setRelay(RELAY2_PIN, false);
  Serial.println("Kenh 2: TAT");
  delay(2000);
}
