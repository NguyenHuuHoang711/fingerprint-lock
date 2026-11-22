# Khóa vân tay ESP32 + web app

Khóa cửa bằng vân tay AS608 trên ESP32, có **web app trên điện thoại** để xem lịch sử, mở khóa từ xa và quản lý danh sách vân tay. Có thể chạy hoàn toàn **giả lập trên một máy**, không cần phần cứng.

```
 ESP32-A  (cảm biến vân tay + LCD)  ──WiFi──►  HOST (máy tính, Python)  ◄──WiFi──  ESP32-B (relay + khóa)
                                                  ▲
                                   Web app (điện thoại / máy tính), qua cloudflared = HTTPS
```

- Vân tay được **lưu và so khớp ngay trong cảm biến**. Qua WiFi chỉ gửi "ID 3 hợp lệ, độ tin cậy 77" kèm chữ ký, **không có dữ liệu vân tay nào rời khỏi thiết bị**.
- Host chỉ quyết định "ID này có được mở khóa không" và chuyển lệnh sang nút khóa.
- Một board có thể làm cả hai vai (`esp32_combo`) nếu bạn chỉ có một ESP32.

## Cấu trúc

| Thư mục | Nội dung |
|---|---|
| `host/` | Máy chủ + web app (Python chuẩn, **không cần cài thư viện**) |
| `host/tools/setup.py` | Tạo `config.json` với khóa và PIN ngẫu nhiên |
| `host/tools/simulator.py` | Giả lập 2 ESP32 trên cùng máy |
| `firmware/esp32_combo` | 1 board làm cả đọc vân tay và khóa |
| `firmware/esp32_reader`, `esp32_lock_node` | Hai board riêng (đọc vân tay / khóa) |
| `firmware/tools/` | Sketch kiểm tra phần cứng (LCD, relay, cảm biến, chẩn đoán) |
| `docs/wiring.md` | Sơ đồ đấu dây |

## Chạy trên Windows (host + app)

1. Cài **Python 3** từ python.org (tick "Add python.exe to PATH").
2. Tải repo: `git clone <địa chỉ repo>` rồi vào thư mục `fingerprint-lock`.
3. Nhấp đúp **`host\run.bat`** (hoặc `py host\server.py` sau khi chạy `py host\tools\setup.py`).
   - Lần đầu nó tạo `host\config.json` và in **PIN đăng nhập**. Ghi lại PIN này.
4. Mở trình duyệt: `http://localhost:8088`, nhập PIN.

Dừng host: đóng cửa sổ hoặc nhấn `Ctrl+C`.

### Thử ngay không cần phần cứng

Mở một cửa sổ lệnh khác:

```
py host\tools\simulator.py
```

Gõ `quet 3` (vân tay ID 3 đúng), `quet 1` (ID không được phép), `sai` (vân tay lạ). Nút khóa ảo in `RELAY ĐÓNG` khi được mở, và app hiện đúng như board thật. Chạy `--demo` để xem kịch bản mẫu.

### Mở ra internet bằng HTTPS (cloudflared)

```
winget install Cloudflare.cloudflared
host\run-tunnel.bat
```

Cloudflared in một địa chỉ `https://….trycloudflare.com`. Mở địa chỉ đó trên điện thoại, nhập PIN, rồi chọn **"Thêm vào màn hình chính"** để dùng như ứng dụng. Địa chỉ này **đổi mỗi lần chạy lại**. Muốn địa chỉ cố định phải dùng tunnel có tên (cần tài khoản Cloudflare và một tên miền).

Khi truy cập qua tunnel:
- Các đường của thiết bị (`/scan`, `/poll`, `/ack`) **bị chặn**, nên board phải nối vào host qua WiFi nội bộ, không đi qua tunnel.
- Mở khóa từ xa được phép (tắt bằng `"allow_open_via_tunnel": false` trong `config.json`).
- **Không** đổi được danh sách vân tay (bật bằng `"allow_admin_via_tunnel": true`, không khuyến nghị).
- Nhập sai PIN 5 lần trong 10 phút thì **IP đó** bị khóa 15 phút (người khác không bị ảnh hưởng).

## Nạp firmware lên ESP32

1. Cài Arduino IDE hoặc `arduino-cli`, thêm board **esp32 by Espressif**, và cài thư viện **LiquidCrystal I2C** và **Adafruit Fingerprint Sensor Library**.
2. Tạo `secrets.h` cho từng sketch (nhập WiFi **2.4GHz** và **IP máy chạy host** trong cùng mạng):
   ```
   py host\tools\setup.py --firmware
   ```
   Hoặc sao chép `secrets.example.h` thành `secrets.h` rồi sửa tay. Các khóa phải khớp với `host\config.json`.
3. Mở sketch (`esp32_combo` nếu chỉ có một board), chọn board **ESP32 Dev Module**, nạp.

Nếu máy Windows chạy host, cần **cho phép Python qua Windows Firewall** trên mạng riêng (Private) để ESP32 kết nối được tới cổng 8088, và đặt IP máy đó cố định (hoặc đặt DHCP reservation trên router).

### Đăng ký vân tay

Mở Serial Monitor (115200), gõ `e3` rồi làm theo hướng dẫn trên LCD (đặt ngón tay, nhấc ra, đặt lại). Sau đó thêm ID 3 vào danh sách được phép ở tab **Vân tay** của app. Lệnh khác: `d3` xóa, `c` đếm, `x` rồi `xx` xóa tất cả.

## Bảo mật

- Tin của thiết bị ký **HMAC-SHA256** bằng khóa riêng, kèm bộ đếm tăng dần (chống giả mạo và gửi lại). Lệnh mở khóa gắn với một số ngẫu nhiên của nút khóa nên không phát lại được.
- Nếu không có HTTPS (truy cập `http://IP:8088` trong WiFi dùng chung), **PIN đi qua mạng dạng chữ thường**. Qua cloudflared thì đã mã hóa.
- **Không đưa lên git**: `host/config.json`, `host/events.jsonl`, `secrets.h` (đã có trong `.gitignore`).
- Đừng đưa `config.json` hay `secrets.h` vào ảnh chụp màn hình hoặc tin nhắn.
- Đổi PIN: sửa `web_pin` trong `config.json`, khởi động lại host.

## Xử lý sự cố

| Hiện tượng | Nguyên nhân thường gặp |
|---|---|
| LCD báo `Khong lien lac duoc host` | Sai `HOST_IP`, host chưa chạy, hoặc tường lửa chặn cổng 8088 |
| App báo "Nút khóa đang offline" | ESP32-B mất WiFi hoặc sai khóa trong `secrets.h` |
| LCD trống | Chỉnh biến trở độ tương phản sau module I2C; kiểm tra địa chỉ `0x27` hay `0x3F` |
| Không nạp được board | Dùng cáp **có truyền dữ liệu**; thử `UploadSpeed=115200`; giữ nút BOOT khi nạp |
| Cloudflared báo 404 cho mọi trang | Máy đã có `~/.cloudflared/config.yml` riêng. Chạy tunnel với thư mục HOME khác |
