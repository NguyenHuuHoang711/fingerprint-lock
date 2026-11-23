# Nhà An Toàn: cửa vân tay và giám sát nguồn nước, một server, một app

Dự án gốc là **Smart Water Guardian** (giám sát an toàn nguồn nước). **Khóa cửa vân tay ESP32** được gộp hẳn vào cùng server FastAPI. Hai hệ thống dùng chung **một cổng, một app, một lịch sử và một còi báo động**.

```
 ESP32 cửa (vân tay AS608 + relay + còi + LCD) ──HTTP, ký HMAC──►┐
                                                                ├─►  SERVER (run.py, cổng 8088)  ◄── App di động (PWA)
 ESP32 nước (cảm biến + van + bình mẫu) ────────MQTT 1883──────►┘    luật + thống kê + AI            qua cloudflared = HTTPS
```

## Ý tưởng cốt lõi

1. **Hai rủi ro lớn nhất trong nhà là ai vào được và nước có an toàn không.** Gom chúng vào một app, chủ nhà chỉ cần nhìn một chỗ.
2. **Thiết bị dùng chung cho nhau.** Còi trên board cửa là **còi báo động của cả nhà**: hú khi nước bẩn hoặc rò điện, và hú khi có người thử vân tay sai nhiều lần.
3. **Quyết định ngay tại nhà, không cần cloud.** Vân tay được so khớp trong cảm biến, nước được phân tích trên server, van tự đóng kể cả khi mất internet. Internet chỉ để xem và điều khiển từ xa.
4. **An toàn trước, tiện sau.** Mọi lệnh tới thiết bị đều ký HMAC. Từ xa chỉ làm được việc an toàn, còn đổi cấu hình phải ở trong nhà.

## Còi báo động dùng chung

| Nguồn | Khi nào hú | Nhịp còi | LCD board cửa |
|---|---|---|---|
| Nước | Hệ thống nước báo động (nghi ô nhiễm, rò điện…) | nhanh 250 ms | `BAO DONG NUOC!` |
| Đột nhập | 5 lần vân tay sai (hoặc tin giả mạo) trong 2 phút → hú 30 giây | 500 ms | `CANH BAO DOT NHAP!` |
| Thử | Nút **Thử 3 giây** trên app (chỉ trong mạng nhà) | 150 ms | `Thu coi bao dong` |

- Nút **Tắt còi** trên app tắt mọi nguồn. Còi nước **tự bật lại** khi nước trở về bình thường, để không bị tắt tiếng vĩnh viễn.
- Board mất liên lạc với server quá 5 giây thì còi tự tắt (không kêu mãi).
- Lệnh còi đi kèm lần hỏi `/poll` của board, ký `HMAC(lock_key, "alarm|nonce|code")`. Board chỉ nhận lệnh còi khi hỏi với `v=2`, nên firmware cũ vẫn chạy được.

## Trạng thái hiện tại

| Phần | Trạng thái |
|---|---|
| Cửa vân tay (1 board `esp32_combo`) | **Phần cứng thật**: vân tay → server → relay; còi dùng chung đã thử trên board |
| Module nước | **Mô phỏng vật lý** (11 kịch bản), chưa có cảm biến nước thật. App ghi rõ "DỮ LIỆU MÔ PHỎNG" |
| App | PWA cài được lên màn hình chính, sáng/tối, bố cục điện thoại và máy tính |
| Test | `pytest`: 36 test (nước, AI, cửa, còi, quyền LAN/tunnel) |

## Cấu trúc

| Đường dẫn | Nội dung |
|---|---|
| `run.py`, `config.py` | Khởi động server, cấu hình chung |
| `server/app.py` | FastAPI: vòng đời, module nước, gắn hub |
| `server/routes/hub.py` | Bảo vệ (PIN, LAN/tunnel), app, ESP32 cửa, còi, API nước rút gọn cho app |
| `server/routes/api.py` | API đầy đủ của module nước |
| `lock/service.py` | Logic cửa vân tay và còi dùng chung |
| `core/`, `ml/`, `simulator/`, `mqtt_broker/` | Phân tích nước, mô hình AI, mô phỏng, MQTT |
| `static/app.html` | App di động |
| `tools/setup.py` | Tạo `data/config.json` (khóa, PIN). `--firmware` để tạo `secrets.h` |
| `tools/lock_simulator.py` | Giả lập 2 ESP32 cửa trên cùng máy |
| `firmware/esp32_combo` | 1 board: đọc vân tay + khóa + còi |
| `firmware/esp32_reader`, `esp32_lock_node` | 2 board riêng (còi nằm ở `esp32_lock_node`) |
| `firmware/water/` | Firmware nút đo nước |
| `docs/water.md` | Tài liệu chi tiết module nước (chỉ số, kịch bản, AI) |
| `docs/wiring.md` | Đấu dây cửa |
| `data/` | **Riêng tư, không lên git**: `config.json`, `events.jsonl`, `water.db` |

## Chạy

**Windows**: cài Python 3 từ python.org (tick "Add python.exe to PATH"), rồi:

```
git clone <địa chỉ repo>
cd <thư mục repo>
start.bat
```

**Linux/macOS**: `./start.sh`

- Lần đầu: tạo `data/config.json` và **in PIN đăng nhập** (ghi lại PIN này), rồi cài thư viện vào `.venv` (vài phút).
- Mở `http://localhost:8088`. Điện thoại cùng WiFi mở `http://<IP máy>:8088`.
- Không có board: mở một cửa sổ khác và chạy `.venv\Scripts\python tools\lock_simulator.py` (Linux: `.venv/bin/python tools/lock_simulator.py`), rồi gõ `quet 3`, `quet 1` hoặc `sai`. Kịch bản nước chọn trong tab **Nước**.
- Test: `.venv\Scripts\python -m pytest -q`

### Cài như app trên điện thoại (HTTPS)

```
winget install Cloudflare.cloudflared      (Linux: cài gói cloudflared)
tunnel.bat                                  (Linux: ./tunnel.sh)
```

Mở địa chỉ `https://….trycloudflare.com` trên điện thoại, nhập PIN, chọn **Thêm vào màn hình chính**. Có HTTPS mới bật được thông báo (Cài đặt → Thông báo trên máy). Quick tunnel **đổi địa chỉ mỗi lần chạy**.

## Nạp firmware cửa

1. Arduino IDE hoặc `arduino-cli`, board **esp32 by Espressif**, thư viện **LiquidCrystal I2C** và **Adafruit Fingerprint Sensor Library**.
2. `python tools/setup.py --firmware`, rồi nhập WiFi **2.4GHz** và **IP máy chạy server**. Hoặc chép `secrets.example.h` thành `secrets.h` rồi sửa tay.
3. Chọn **ESP32 Dev Module**, nạp `esp32_combo` (1 board) hoặc `esp32_reader` và `esp32_lock_node` (2 board).
4. Windows: cho phép Python qua **Windows Firewall** (mạng Private). Nên đặt IP máy server cố định (DHCP reservation), vì đổi IP là phải nạp lại board.

Đăng ký vân tay: Serial Monitor 115200, gõ `e3` rồi làm theo LCD, sau đó thêm ID 3 ở tab **Cửa**. Lệnh khác: `d3` (xóa), `c` (đếm), `x` rồi `xx` (xóa hết).

## Bảo mật

- Mọi `/api/*` cần header `X-Pin`. Sai 5 lần trong 10 phút thì **IP đó** bị khóa 15 phút.
- **Có header Cloudflare là coi như truy cập từ xa**, kể cả khi server chạy trong Docker.
  - `/scan`, `/poll`, `/ack` và `/docs` bị chặn từ xa.
  - Được phép từ xa: mở cửa, van, tắt còi (`allow_open_via_tunnel`).
  - Chỉ trong nhà: danh sách vân tay, kịch bản, bình mẫu, thử còi (`allow_admin_via_tunnel`).
  - Mọi POST khác từ xa bị từ chối.
- Tin của thiết bị cửa ký HMAC-SHA256 kèm bộ đếm tăng dần (chống giả mạo và gửi lại). Lệnh mở và lệnh còi gắn với một số ngẫu nhiên của board.
- MQTT broker **không có mật khẩu**, nên mặc định chỉ nghe `127.0.0.1`. Khi lắp nút đo nước thật, đặt `SWG_MQTT_BIND=0.0.0.0` và chỉ làm trong mạng nhà tin cậy.
- Qua `http://IP:8088` (không HTTPS), PIN đi dạng chữ thường trong WiFi. Ở WiFi dùng chung hãy dùng đường HTTPS.

## Xử lý sự cố

| Hiện tượng | Nguyên nhân thường gặp |
|---|---|
| LCD báo `Mat ket noi host` | Sai `HOST_IP` (máy server đổi IP?), server chưa chạy, tường lửa chặn 8088 |
| Board không vào WiFi | WiFi 5GHz: ESP32 chỉ dùng **2.4GHz** |
| Thẻ còi báo "BOARD CHƯA CÓ CÒI" | Board đang chạy firmware cũ (không hỏi `v=2`). Nạp lại firmware mới |
| LCD trống | Chỉnh biến trở tương phản; kiểm tra địa chỉ `0x27` hay `0x3F` |
| Không nạp được board | Cáp **có truyền dữ liệu**; `UploadSpeed=115200`; giữ nút BOOT |
| Cloudflared trả 404 mọi trang | Máy có `~/.cloudflared/config.yml` khác. `tunnel.sh` đã dùng HOME riêng |
