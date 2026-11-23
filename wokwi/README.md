# Mô phỏng mạch trên Wokwi

Có hai mạch. Cả hai chạy **đúng firmware của board thật**, chỉ biên dịch thêm cờ `WOKWI`. Ngày 23/11/2026, cả hai đã chạy thật trên wokwi.com và được chụp lại trong `docs/images/wokwi-*.png`.

| Thư mục | Mạch | Firmware |
|---|---|---|
| `door/` | Khóa cửa vân tay + đèn trong nhà + còi báo động chung (giống board thật trong ảnh) | `firmware/esp32_combo/esp32_combo.ino` |
| `water/` | Giám sát nguồn nước: **đủ 10 chỉ số + rò điện**, van và lấy mẫu | `firmware/water/esp32_smart_water_guardian.ino` |

## Mạch cửa (`door/`)

| Linh kiện (Wokwi) | Chân ESP32 | Board thật |
|---|---|---|
| LCD 1602 I2C (0x27) | SDA 21, SCL 22 | giống |
| Relay khóa cửa (kích mức thấp) → LED đỏ "chốt cửa mở" | 26 | giống (relay 2 kênh, dùng kênh 1) |
| **Đèn trong nhà** (LED vàng, PWM 0/40/100 %) | 27 | board thật dùng LED NHẬN (GPIO23) làm đèn |
| LED NHẬN (khóa mở) / LED GỬI (nháy theo còi) | 23 / 18 | giống |
| Còi báo động chung | 19 | giống |
| 3 nút: Ngón A, Ngón B, Ngón lạ (phím `a` `b` `x`) | 32, 33, 25 | **thay cảm biến vân tay AS608** (Wokwi không có linh kiện này) |
| Nút "Công tắc đèn" (`l`), "Thử: nước bẩn" (`w`) | 14, 13 | chỉ có ở bản web |

Wokwi không có cảm biến AS608, nên lớp `SimFinger` trong firmware thay thế nó. `SimFinger` giữ nguyên các hàm `getImage`, `image2Tz`, `fingerSearch`, `storeModel`… Ngón A và ngón B đã có sẵn ở ô 3 và 4.

**Bản web (`WOKWI_OFFLINE`)** không vào được hub trong nhà. Vì vậy firmware bật thêm một "hub giả lập tại chỗ":

- vân tay đã biết thì mở khóa và tắt còi;
- sai 3 lần thì hú còi đột nhập;
- nút nước bẩn làm hú còi báo động chung;
- công tắc đèn chỉnh độ sáng 0 → 40 → 100 %.

Board thật **không có** phần này: ở board thật, mọi quyết định do hub đưa ra, và lệnh được ký HMAC.

Mô phỏng web chạy chậm (khoảng 3–10 % tốc độ thật). Muốn board kịp nhận, phải **giữ nút** khoảng 1 giây.

Ảnh chụp:

- `wokwi-door-open.png`: ngón A mở khóa.
- `wokwi-door-light.png`: đèn 100 %.
- `wokwi-door-intrusion.png`: sai 3 lần.
- `wokwi-door-water-alarm.png`: còi báo động chung khi nước bẩn.

## Mạch nước (`water/`)

| Chỉ số | Linh kiện mô phỏng | Chân |
|---|---|---|
| pH, TDS/EC, độ đục | biến trở (thay đầu dò analog) | 34, 35, 32 |
| ORP, clo dư, NH4+ | biến trở (đầu ra 0–3,3 V của bộ chuyển đổi) | 33, 36 (VP), 39 (VN) |
| NO3-, UV254 | biến trở → **ADS1115** (ADC 16 bit, I2C 0x48) | A0, A1 qua SDA 21 / SCL 22 |
| Nhiệt độ | DS18B20 + trở kéo 4,7 kΩ | 4 |
| Rò điện | công tắc gạt | 14 |
| Van nước / lấy mẫu | 2 relay → LED xanh lá / xanh dương | 26 / 27 |
| Còi | buzzer | 25 |

Khi đang bật WiFi, ESP32 chỉ dùng được 6 chân ADC1, nên 2 chỉ số cuối phải đi qua bộ ADC ngoài ADS1115. Wokwi không có ADS1115, nên `ads1115.chip.c` / `ads1115.chip.json` là một **custom chip** viết bằng C. Chip này mô phỏng đúng các thanh ghi cấu hình và chuyển đổi của ADS1115, nên thư viện `Adafruit_ADS1X15` chạy y như trên chip thật.

Giá trị biến trở mặc định ứng với nước sạch: pH 7.19, EC 334, TDS 167 ppm, độ đục 0.0 NTU, ORP 620 mV, clo dư 0.50 mg/L, NH4+ 0.029, NO3- 6.1 mg/L, UV254 0.030, 27.5 °C. Gạt công tắc rò điện thì board **ngắt van ngay** và hú còi, không chờ server.

Ảnh chụp:

- `wokwi-water-normal.png`: nước bình thường.
- `wokwi-water-leak.png`: rò điện làm van đóng.

## Chạy trên wokwi.com (miễn phí)

1. Vào https://wokwi.com, chọn **New Project → ESP32**.
2. Dán `web/sketch.ino` vào `sketch.ino` và `web/diagram.json` vào `diagram.json`.
3. Thêm `libraries.txt` với nội dung từ `web/libraries.txt`. Có thể dùng Library Manager → +, file này sẽ tự xuất hiện.
4. Chỉ riêng mạch nước: chọn menu tab → **New file…**, tạo `ads1115.chip.json` và `ads1115.chip.c`, rồi dán nội dung từ `water/web/`.
5. Bấm ▶. Lần biên dịch đầu mất 1–3 phút trong hàng chờ miễn phí.

Bản web **không chứa bí mật thật**: khóa và mật khẩu đều là giá trị giả.

## Wokwi cho VS Code (nối thật với hub và broker)

1. Cài extension **Wokwi Simulator** và lấy license. Việc này cần tài khoản Wokwi.
2. Chạy `./wokwi/door/build.sh` hoặc `./wokwi/water/build.sh`. Script biên dịch với `secrets.h` thật, và file kết quả chỉ nằm trên máy.
3. Mở thư mục `wokwi/door` (hoặc `wokwi/water`) trong VS Code, rồi F1 → **Wokwi: Start Simulator**.

Firmware dùng địa chỉ broker `host.wokwi.internal` (cổng 1883) qua Private IoT Gateway. Board cửa mô phỏng đăng nhập với client id `door-01-wokwi`, nên không đẩy board thật ra khỏi broker. Khi thử mở cửa, **chỉ chạy một trong hai** (board thật hoặc board mô phỏng).

Mạch nước có custom chip. Bản VS Code cần biên dịch chip ra `.wasm` (xem tài liệu "Custom Chips" của Wokwi). Bản này **chưa thử**.
