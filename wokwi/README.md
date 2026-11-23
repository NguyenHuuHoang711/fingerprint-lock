# Mô phỏng mạch board cửa trên Wokwi

Mạch giống board thật, chạy **cùng firmware** `firmware/esp32_combo/esp32_combo.ino` (combo-3.0), biên dịch với cờ `WOKWI`.

| Linh kiện (Wokwi) | Chân ESP32 | Board thật |
|---|---|---|
| LCD 1602 I2C (0x27) | SDA 21, SCL 22, VCC 5V | giống |
| Relay module (kích mức thấp) | IN 26 | giống; LED đỏ "KHOA MO" sáng khi relay đóng |
| LED vàng "đèn phòng" + 330Ω | 23 (PWM) | LED NHẬN |
| LED xanh "gửi" + 330Ω | 18 | giống |
| Còi (buzzer) | 19 | giống |
| 3 nút: Ngón A, Ngón B, Ngón lạ | 32, 33, 25 (INPUT_PULLUP) | **thay cho cảm biến vân tay AS608** |

Wokwi không có sẵn linh kiện AS608, nên khi biên dịch với `WOKWI`, lớp `SimFinger` trong firmware thay thế cảm biến. Lớp này giữ nguyên các hàm như `getImage`, `image2Tz`, `fingerSearch`, `storeModel`, `deleteModel`… nên toàn bộ phần còn lại của firmware không đổi gì:

- Ngón A và B có sẵn ở ô ID 3 và 4. Đổi bằng `-DSIM_SLOT_A=…`.
- Bấm giữ nút là "đặt ngón tay".
- Thêm vân tay từ app cũng chạy được: hub giao việc, LCD bảo đặt ngón, bạn bấm nút A, B hoặc "lạ" hai lần.
- Phím tắt trên bàn phím: `a`, `b`, `x`.

## Cách 1: wokwi.com (miễn phí, chỉ xem mạch và chạy firmware)

1. Vào https://wokwi.com, chọn **New Project → ESP32**.
2. Dán nội dung `web/sketch.ino` vào `sketch.ino`, `web/diagram.json` vào `diagram.json`. Thêm file `libraries.txt` với nội dung từ `web/libraries.txt`.
3. Bấm ▶. LCD hiện "Dang ket noi WiFi…", rồi "Mat ket noi broker MQTT".

Bản web **không chứa bí mật thật**: khóa và mật khẩu là giá trị giả. Bản web miễn phí chỉ ra được internet, không vào được mạng nhà, nên không tới được broker trên máy bạn. Theo tài liệu Wokwi, Private Gateway chỉ dành cho gói trả phí. Bản này dùng để xem mạch, nối dây, LCD, relay, đèn và còi.

## Cách 2: Wokwi cho VS Code (nối thật với hub và broker trên máy)

1. Cài extension **Wokwi Simulator** trong VS Code, rồi F1 → **Wokwi: Request a new License**. Việc này cần tài khoản Wokwi.
2. Chạy `./wokwi/build.sh`. Script biên dịch với `secrets.h` thật trong `~/Arduino/esp32_combo`, và file kết quả nằm trên máy, không đưa lên đâu.
3. Mở thư mục `wokwi/` trong VS Code, F1 → **Wokwi: Start Simulator**.

Extension có kèm Private IoT Gateway. ESP32 mô phỏng gọi tới máy thật qua tên `host.wokwi.internal`, và firmware đã dùng sẵn tên này làm địa chỉ broker (cổng 1883). Board mô phỏng đăng nhập broker bằng tài khoản `door-01` với client id `door-01-wokwi`, nên không đẩy board thật ra khỏi broker. Cả hai cùng hỏi một hub, nên **chỉ chạy một trong hai** khi thử mở cửa: lệnh mở thuộc về board nào hỏi trước.

Chưa xác nhận: tài liệu Wokwi không nói rõ Private Gateway trong VS Code có tự bật hay cần gói trả phí. Nếu LCD báo "Mat ket noi broker MQTT", xem log của gateway trong VS Code.

## Biên dịch thử (không cần Wokwi)

```bash
arduino-cli compile --fqbn esp32:esp32:esp32 --build-property "compiler.cpp.extra_flags=-DWOKWI" firmware/esp32_combo
```
