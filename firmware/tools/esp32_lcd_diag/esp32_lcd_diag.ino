// Chan doan LCD I2C: thu dia chi, o vuong day man, chu, bat/tat den nen. Lap lai de ban nhin.
// LCD: SDA->GPIO21, SCL->GPIO22, VCC->5V (VIN), GND->GND

#include <Wire.h>
#include <LiquidCrystal_I2C.h>

uint8_t addr = 0;
LiquidCrystal_I2C* lcd = nullptr;

void fillBlocks() {
  for (int r = 0; r < 2; r++) {
    lcd->setCursor(0, r);
    for (int c = 0; c < 16; c++) lcd->write((uint8_t)255);
  }
}

void setup() {
  Serial.begin(115200);
  delay(800);
  Serial.println("\n=== CHAN DOAN LCD ===");
  Wire.begin(21, 22);
  for (uint8_t a = 1; a < 127; a++) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) { Serial.printf("Thay thiet bi I2C o 0x%02X\n", a); if (!addr) addr = a; }
  }
  if (!addr) { Serial.println("KHONG thay thiet bi I2C nao -> kiem tra SDA/SCL/VCC/GND"); return; }
  lcd = new LiquidCrystal_I2C(addr, 16, 2);
  lcd->init();
  Serial.printf("Dung dia chi 0x%02X. Bat dau vong thu:\n", addr);
}

void loop() {
  if (!lcd) { delay(1000); return; }

  Serial.println("1) Den nen BAT + o vuong day man (neu thay o vuong = tuong phan OK)");
  lcd->backlight();
  lcd->clear();
  fillBlocks();
  delay(4000);

  Serial.println("2) Den nen BAT + chu 'LCD OK 123'");
  lcd->clear();
  lcd->setCursor(0, 0); lcd->print("LCD OK 123");
  lcd->setCursor(0, 1); lcd->print("Dia chi 0x"); lcd->print(addr, HEX);
  delay(4000);

  Serial.println("3) Den nen TAT (neu man toi hoan toan = den nen chay)");
  lcd->noBacklight();
  delay(2500);
}
