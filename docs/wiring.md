# Sơ đồ đấu dây (ESP32 DevKit)

Mọi GND phải nối chung. Nguồn cấp qua cổng USB của board.

| Thiết bị | Chân thiết bị | Nối với ESP32 | Ghi chú |
|---|---|---|---|
| Vân tay AS608 | VCC | **3V3** | Không nối 5V trừ khi bản của bạn chịu được |
| | GND | GND | |
| | TX | GPIO16 (RX2) | Nối **chéo**: TX của cảm biến vào RX của ESP32 |
| | RX | GPIO17 (TX2) | |
| LCD I2C 16x2 | VCC | VIN (5V) | |
| | GND | GND | |
| | SDA | GPIO21 | Địa chỉ `0x27` (một số module là `0x3F`) |
| | SCL | GPIO22 | |
| Relay | VCC | VIN (5V) | |
| | GND | GND | |
| | IN | GPIO26 | Kích mức **LOW** (`RELAY_ACTIVE_LOW = true`) |
| LED NHẬN | Anode (+) | GPIO23, qua điện trở 330Ω | Sáng khi relay đóng |
| LED GỬI | Anode (+) | GPIO18, qua điện trở 330Ω | Sáng khi quét/gửi, nháy khi vân tay sai |
| Còi | (+) | GPIO19 | Mặc định tắt (`BUZZER_ENABLED = false`) |

Cathode (−) của LED nối GND.

## Phía tải của relay

Dùng như một công tắc nối tiếp: nguồn → `COM`, `NO` → khóa. Với khóa chốt điện từ 12V dùng **nguồn 12V riêng** và nối chung GND với ESP32. Điện lưới 220V rất nguy hiểm: chỉ làm khi đã ngắt điện và kiểm tra kỹ.

## Chân nên tránh

GPIO6–11 (flash), GPIO34–39 (chỉ input), GPIO0/2/12/15 (ảnh hưởng lúc khởi động).

## Hai board tách rời

- **ESP32-A** (`esp32_reader`): AS608, LCD, LED gửi, còi.
- **ESP32-B** (`esp32_lock_node`): relay, LED nhận, còi (LCD tùy chọn).
