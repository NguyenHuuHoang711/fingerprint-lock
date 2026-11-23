# Nhà An Toàn: cửa vân tay và giám sát nước trong một app

Một **hub tại nhà** (máy tính chạy Python) gom các thiết bị ESP32 vào **một app di động duy nhất**:

- **Cửa**: khóa vân tay AS608, mở bằng vân tay hoặc giữ nút trên app, kèm lịch sử ra vào.
- **Nước**: đo 10 chỉ số nước và rò điện, phát hiện bất thường (luật, thống kê và AI). Khi nước bất thường thì **tự đóng van**, lấy mẫu và hú còi.
- **Một app chung** (PWA, cài lên màn hình chính Android/iPhone): Tổng quan, Cửa, Nước, Lịch sử. Dùng được trong WiFi nhà hoặc từ xa qua HTTPS (cloudflared).

```
 ESP32 cửa (vân tay + relay) ──WiFi──►┐
                                       ├──►  HUB (host/server.py, cổng 8088, có PIN)  ◄── App di động / máy tính
 ESP32 nước (cảm biến + van) ──MQTT──► module nước (water/, chỉ 127.0.0.1)                (qua cloudflared = HTTPS)
```

## Ý tưởng cốt lõi

1. **Hai rủi ro lớn nhất trong nhà là ai vào được và nước có an toàn không.** Gom chúng vào một app để chủ nhà chỉ cần nhìn một chỗ.
2. **Quyết định ngay tại nhà, không phụ thuộc cloud.** Vân tay được so khớp trong cảm biến, nước được phân tích trên hub, và van tự đóng kể cả khi mất internet. Internet chỉ để xem và điều khiển từ xa.
3. **Bảo vệ thiết bị trước, tiện lợi sau.** Thiết bị ký HMAC từng tin. Từ xa chỉ làm được việc an toàn (mở cửa, đóng/mở van, tắt còi), còn đổi cấu hình phải ở trong nhà.
4. **Thiết bị mới cắm vào hub là có ngay trên app.** Cửa và nước là hai module đầu tiên. Module sau (khói, gas, camera…) theo cùng khuôn: thiết bị → hub → một app.

## Trạng thái hiện tại (thật và mô phỏng)

| Phần | Trạng thái |
|---|---|
| Cửa vân tay (1 board `esp32_combo`) | **Phần cứng thật**, đã chạy đủ chuỗi vân tay → hub → relay |
| Module nước | **Chạy bằng mô phỏng vật lý** (11 kịch bản), chưa có cảm biến nước thật. App ghi rõ "DỮ LIỆU MÔ PHỎNG" |
| App di động | PWA cài được, chế độ sáng/tối, bố cục điện thoại và máy tính |

## Cấu trúc

| Thư mục | Nội dung |
|---|---|
| `host/` | Hub và app (Python chuẩn, không cần cài thư viện) |
| `host/tools/setup.py` | Tạo `config.json` (khóa và PIN ngẫu nhiên). `--firmware` để tạo `secrets.h` |
| `host/tools/simulator.py` | Giả lập 2 ESP32 cửa trên cùng máy |
| `water/` | Module nước (FastAPI, MQTT, ML, mô phỏng). Gốc từ dự án Smart Water Guardian |
| `firmware/` | Sketch ESP32: `esp32_combo`, `esp32_reader`, `esp32_lock_node`, công cụ kiểm tra |
| `docs/wiring.md` | Sơ đồ đấu dây cửa |

## Chạy

**Windows**: cài Python 3 từ python.org (tick "Add python.exe to PATH"), rồi:

```
git clone <địa chỉ repo>
cd fingerprint-lock
start.bat
```

**Linux/macOS**: `./start.sh`

- Lần đầu: tạo `host/config.json` và **in PIN đăng nhập** (ghi lại PIN này), rồi cài thư viện cho module nước (vài phút).
- Mở `http://localhost:8088`. Điện thoại cùng WiFi mở `http://<IP máy>:8088`.
- Không cần phần cứng: mở một cửa sổ khác và chạy `py host\tools\simulator.py`, rồi gõ `quet 3`, `quet 1` hoặc `sai`. Kịch bản nước chọn ngay trong tab **Nước**.

### Cài như app trên điện thoại (HTTPS)

```
winget install Cloudflare.cloudflared      (Linux: cài gói cloudflared)
tunnel.bat                                  (Linux: ./tunnel.sh)
```

Mở địa chỉ `https://….trycloudflare.com` trên điện thoại, nhập PIN, chọn **Thêm vào màn hình chính**. Có HTTPS mới bật được **thông báo** (Cài đặt → Thông báo trên máy). Quick tunnel **đổi địa chỉ mỗi lần chạy**. Muốn địa chỉ cố định thì dùng named tunnel (cần tài khoản Cloudflare và tên miền).

## Nạp firmware cửa

1. Arduino IDE hoặc `arduino-cli`, board **esp32 by Espressif**, thư viện **LiquidCrystal I2C** và **Adafruit Fingerprint Sensor Library**.
2. `py host\tools\setup.py --firmware`, rồi nhập WiFi **2.4GHz** và **IP máy chạy hub**. Hoặc chép `secrets.example.h` thành `secrets.h` rồi sửa tay.
3. Chọn **ESP32 Dev Module**, nạp `esp32_combo` (1 board) hoặc `esp32_reader` và `esp32_lock_node` (2 board).
4. Windows: cho phép Python qua **Windows Firewall** (mạng Private). Nên đặt IP máy hub cố định (DHCP reservation trên router), vì đổi IP là phải nạp lại board.

Đăng ký vân tay: Serial Monitor 115200, gõ `e3` rồi làm theo LCD, sau đó thêm ID 3 ở tab **Cửa**. Lệnh khác: `d3` (xóa), `c` (đếm), `x` rồi `xx` (xóa hết).

## Bảo mật

- Tin của thiết bị cửa ký **HMAC-SHA256** kèm bộ đếm tăng dần. Lệnh mở gắn với một số ngẫu nhiên của bộ khóa, nên không phát lại được.
- `/scan`, `/poll`, `/ack` **bị chặn qua tunnel**: thiết bị chỉ nói chuyện với hub trong mạng nhà.
- Module nước và MQTT **chỉ nghe 127.0.0.1**, vì bản thân chúng không có xác thực. Mọi truy cập đi qua hub (có PIN).
- Từ xa: mở cửa, đóng/mở van, tắt còi (tắt cả bằng `"allow_open_via_tunnel": false`). Đổi danh sách vân tay, kịch bản mô phỏng và bình mẫu chỉ làm được trong mạng nhà (`"allow_admin_via_tunnel"`).
- Sai PIN 5 lần trong 10 phút thì **IP đó** bị khóa 15 phút.
- Qua `http://IP:8088` (không HTTPS), PIN đi dạng chữ thường trong WiFi. Ở WiFi dùng chung hãy dùng đường HTTPS.
- **Không đưa lên git**: `host/config.json`, `host/events.jsonl`, `secrets.h`, `water/data/` (đã có trong `.gitignore`).

## Xử lý sự cố

| Hiện tượng | Nguyên nhân thường gặp |
|---|---|
| LCD báo `Khong lien lac duoc host` | Sai `HOST_IP` (máy hub đổi IP?), hub chưa chạy, tường lửa chặn 8088 |
| Board không vào WiFi | WiFi 5GHz: ESP32 chỉ dùng **2.4GHz** |
| Tab Nước báo "chưa kết nối" | Module nước chưa chạy hoặc đang cài thư viện. Xem `water/data/water.log` |
| LCD trống | Chỉnh biến trở tương phản; kiểm tra địa chỉ `0x27` hay `0x3F` |
| Không nạp được board | Cáp **có truyền dữ liệu**; `UploadSpeed=115200`; giữ nút BOOT |
| Cloudflared trả 404 mọi trang | Máy có `~/.cloudflared/config.yml` khác. `tunnel.sh` đã dùng HOME riêng |
