# Nhà An Toàn: cửa vân tay và giám sát nguồn nước, một server, một app

Dự án gốc là **Smart Water Guardian** (giám sát an toàn nguồn nước). **Khóa cửa vân tay ESP32** được gộp hẳn vào cùng server FastAPI. Hai hệ thống dùng chung **một cổng, một app, một lịch sử và một còi báo động**.

```
 ESP32 cửa (AS608, relay, còi, LCD, đèn) ──┐                         ┌── App React Native (mobile/), WebSocket 9001
 ESP32 nước (cảm biến, van, bình mẫu) ─────┼──► BROKER MOSQUITTO ◄───┤
                          MQTT 1883 / TLS 8883   đăng nhập, ACL,     └── Hub FastAPI (8088): tài khoản, luật, AI nước,
                                                 QoS 1, retain, LWT       ký lệnh, app web PWA để quản trị
```

Mọi thiết bị và app gặp nhau ở **broker Mosquitto**. Hub là bộ não của hệ thống: giữ tài khoản và vai trò, sinh file mật khẩu và ACL cho broker, kiểm tra rồi ký mọi lệnh. Lệnh tới cửa vẫn **ký HMAC theo nonce do board tạo**, nên kẻ nghe lén broker cũng không giả mạo hay phát lại được lệnh mở cửa.

## Ý tưởng cốt lõi

1. **Hai rủi ro lớn nhất trong nhà là ai vào được và nước có an toàn không.** Gom chúng vào một app, chủ nhà chỉ cần nhìn một chỗ.
2. **Thiết bị dùng chung cho nhau.** Còi trên board cửa là **còi báo động của cả nhà**: hú khi nước bẩn hoặc rò điện, và hú khi có người thử vân tay sai nhiều lần.
3. **Quyết định ngay tại nhà, không cần cloud.** Vân tay được so khớp trong cảm biến, nước được phân tích trên server, van tự đóng kể cả khi mất internet. Internet chỉ để xem và điều khiển từ xa.
4. **An toàn trước, tiện sau.** Mọi lệnh tới thiết bị đều ký HMAC. Từ xa chỉ làm được việc an toàn, còn đổi cấu hình phải ở trong nhà.

## Còi báo động dùng chung

Khi còi kêu quá lâu/ồn: **Tắt còi** (lần báo đang kêu), **Chế độ im lặng** 15 phút / 1 giờ / đến khi bật lại (còi câm nhưng LCD, đèn, app vẫn báo; Thử còi vẫn kêu), hoặc **quét vân tay hợp lệ ở cửa** là còi im.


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
| Broker | **Mosquitto 2.1** (container): đăng nhập bắt buộc, ACL theo vai trò, QoS 1, retain, LWT, TLS 8883, WebSocket 9001. Kiểm thử `tools/broker_test.py`: 20/20 |
| Cửa vân tay (1 board `esp32_combo`) | **Phần cứng thật**, firmware **combo-3.0 chạy qua MQTT**: vân tay → broker → hub → lệnh ký → relay. Kiểm thử đầu-cuối `tools/mqtt_e2e.py`: 13/13 |
| Mô phỏng mạch | `wokwi/`: sơ đồ Wokwi, dùng cùng firmware (`-DWOKWI`, nút bấm thay cảm biến AS608) |
| Module nước | **Mô phỏng vật lý** (11 kịch bản), chưa có cảm biến nước thật. App ghi rõ "DỮ LIỆU MÔ PHỎNG" |
| App | **React Native** (`mobile/`, Expo SDK 58) nối thẳng broker. App web PWA của hub dùng để quản trị: người dùng, vân tay, lab |
| Test | `pytest`: 60 test (nước, AI, cửa, còi, quyền, broker/ACL, MQTT); lab 27 kịch bản |

## Cấu trúc

| Đường dẫn | Nội dung |
|---|---|
| `run.py`, `config.py` | Khởi động server, cấu hình chung |
| `server/app.py` | FastAPI: vòng đời, module nước, gắn hub |
| `server/routes/hub.py` | Đăng nhập + phân quyền, LAN/tunnel, app, ESP32 cửa, còi, quản trị, API nước rút gọn cho app |
| `lock/accounts.py` | Tài khoản, phiên đăng nhập, vân tay gắn với người (`data/hub.db`) |
| `server/routes/api.py` | API đầy đủ của module nước |
| `lock/service.py` | Logic cửa vân tay và còi dùng chung |
| `broker/` | Mosquitto: `mosquitto.conf`, `Containerfile`, `start.sh` |
| `lock/mqtt_accounts.py` | Sinh `passwd` (PBKDF2-SHA512) và `acl` theo vai trò từ tài khoản hub |
| `lock/mqtt_link.py` | Cầu nối hub ↔ broker: hỏi-đáp với board cửa, phát trạng thái retain, xử lý lệnh từ app |
| `mobile/` | App React Native (xem `mobile/README.md`) |
| `wokwi/` | Mô phỏng mạch board cửa trên Wokwi |
| `tools/broker_test.py`, `tools/mqtt_e2e.py` | Kiểm thử broker và kiểm thử đầu-cuối, log lưu trong `docs/` |
| `core/`, `ml/`, `simulator/`, `mqtt_broker/` | Phân tích nước, mô hình AI, mô phỏng, cầu MQTT cho module nước (broker Python cũ chỉ dùng khi chưa có Mosquitto) |
| `static/app.html` | App di động |
| `tools/setup.py` | Tạo `data/config.json` (khóa, mã cài đặt). `--firmware` để tạo `secrets.h` |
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

**Broker (chạy một lần, trước hub)**: `./broker/start.sh`. Cần `podman` hoặc Docker (Windows: Docker Desktop, chạy trong Git Bash hoặc WSL). Script sinh mật khẩu thiết bị, CA và chứng chỉ TLS riêng vào `data/mqtt/`. Khi thấy `data/mqtt/creds.json`, hub tự chuyển sang Mosquitto; chưa có thì dùng broker Python cũ, không mật khẩu. Xem log broker: `podman logs -f nat-mosquitto`.

Ubuntu có sẵn hồ sơ AppArmor `mosquitto`, chặn broker trong container đọc file cấu hình và nhận tín hiệu dừng. Vì vậy `broker/Containerfile` chạy broker từ `/usr/local/sbin` và đặt các file theo đường dẫn chuẩn `/etc/mosquitto`.

- Lần đầu: tạo `data/config.json` và **in mã cài đặt** (ghi lại mã này), rồi cài thư viện vào `.venv` (vài phút).
- Mở `http://localhost:8088`. Điện thoại cùng WiFi mở `http://<IP máy>:8088`.
- Lần đầu mở app (phải **trong mạng nhà**): nhập mã cài đặt, rồi tự đặt tên đăng nhập và mật khẩu cho tài khoản **quản trị** đầu tiên. Các vân tay cũ trong `allowed_ids` được gán cho tài khoản này. Sau đó thêm người nhà trong tab **Quản trị**.
- Không có board: mở một cửa sổ khác và chạy `.venv\Scripts\python tools\lock_simulator.py` (Linux: `.venv/bin/python tools/lock_simulator.py`), rồi gõ `quet 3`, `quet 1` hoặc `sai`. Kịch bản nước chọn trong tab **Nước**.
- Test: `.venv\Scripts\python -m pytest -q`

### Cài như app trên điện thoại (HTTPS)

```
winget install Cloudflare.cloudflared      (Linux: cài gói cloudflared)
tunnel.bat                                  (Linux: ./tunnel.sh)
```

Mở địa chỉ `https://….trycloudflare.com` trên điện thoại, đăng nhập, chọn **Thêm vào màn hình chính**. Có HTTPS mới bật được thông báo (Cài đặt → Thông báo trên máy). Quick tunnel **đổi địa chỉ mỗi lần chạy**.

## Nạp firmware cửa

1. Arduino IDE hoặc `arduino-cli`, board **esp32 by Espressif** (core 3.x), các thư viện **LiquidCrystal I2C**, **Adafruit Fingerprint Sensor Library** và **ArduinoMqttClient**.
2. Chạy `./broker/start.sh` trước, rồi `python tools/setup.py --firmware` và nhập WiFi **2.4GHz** cùng **IP máy chạy server**. Script tự điền `MQTT_PASS` của board. Cũng có thể chép `secrets.example.h` thành `secrets.h` rồi sửa tay.
3. Chọn **ESP32 Dev Module**, nạp `esp32_combo` (1 board) hoặc `esp32_reader` và `esp32_lock_node` (2 board).
4. Windows: cho phép Python qua **Windows Firewall** (mạng Private). Nên đặt IP máy server cố định (DHCP reservation), vì đổi IP là phải nạp lại board.

## Tài khoản và vân tay

| Vai trò | Được làm |
|---|---|
| Quản trị | Mọi thứ: người dùng, vân tay, kịch bản, thử còi |
| Thành viên | Xem tất cả; mở cửa, đóng/mở van, tắt còi |
| Khách | Chỉ mở cửa (không xem lịch sử, không xem nước); đặt được ngày hết hạn |

**Thêm vân tay từ app** (cần firmware `combo-2.1` trở lên):

1. Tab **Quản trị** → thẻ **Vân tay** → chọn người, ghi ngón nào → **Thêm vân tay mới**.
2. Đến board cửa, làm theo LCD. Mỗi ngón lưu **3 mẫu** (firmware 2.3): lần 1 đặt giữa, lần 2 hơi lệch trái, lần 3 hơi lệch phải; mỗi mẫu đặt → nhấc ra → đặt lại. Ảnh mờ thì board cho đặt lại. Đặt phẳng, phủ kín mặt kính, ấn nhẹ. App hiện từng bước theo thời gian thực.
3. Xong là người đó mở cửa được ngay; lịch sử ghi tên người mở.

Hub tự chọn ô trống trên cảm biến. Nếu ô đó đã có vân tay cũ (thêm qua Serial), board **không ghi đè** và hub tự chuyển sang ô trống kế tiếp. Ngón chỉ có 1 mẫu (thêm bằng firmware cũ) hay quét trượt: xóa đi và thêm lại để có 3 mẫu. **Xóa** vân tay thu hồi quyền mở ngay lập tức, kể cả khi board đang offline (board xóa khỏi cảm biến khi online lại). Khóa hoặc xóa một tài khoản cũng làm vân tay của người đó hết mở được.

Cách cũ (firmware cũ, hoặc không có app): Serial Monitor 115200, gõ `e3` rồi làm theo LCD, sau đó vào **Quản trị → Gán ID đã đăng ký sẵn**. Lệnh khác: `d3` (xóa), `c` (đếm), `x` rồi `xx` (xóa hết).

## Đèn phòng (mô phỏng)

LED NHẬN (GPIO23) trên board cửa đóng vai đèn phòng (firmware `combo-2.3`). Trên **Tổng quan**: bấm bóng đèn để bật/tắt (từ xa cũng được), kéo thanh độ sáng (PWM), hẹn giờ tự tắt, **tự sáng 3 phút khi mở cửa buổi tối** (18h–6h), **nháy khi có báo động**. Board gửi lại độ sáng đang bật (có ký), nên app biết đèn đã sáng thật hay chưa. Muốn LED NHẬN tiếp tục báo relay: cắm một LED riêng (ví dụ GPIO27 + 330Ω) và đổi `LIGHT_PIN` trong firmware.

## Thông báo

Chuông trên thanh đầu app hiện số tin chưa đọc (đỏ nếu có cảnh báo): vân tay sai, nghi đột nhập, nước bất thường, ai mở cửa. Tin giống nhau liên tiếp được gộp (×3), việc do chính bạn làm không bị báo lại. Đã đọc thì đánh dấu theo **tài khoản**, nên mọi máy của bạn cùng hết số. Muốn điện thoại tự hiện thông báo khi app đang mở nền: Cài đặt → **Thông báo trên máy** (cần đường HTTPS).

## Lab mô phỏng

**Quản trị → Lab mô phỏng → Chạy tất cả.** Mỗi kịch bản chạy trong một **nhà ảo riêng** (khóa bí mật mới, tài khoản ảo, database tạm, board cửa ảo nói đúng giao thức firmware), nên **không đụng** board, relay, còi hay dữ liệu thật. Bấm vào một kịch bản để xem từng bước, màn LCD ảo, relay, còi và kết quả ĐẠT/HỎNG.

Có 27 kịch bản, trong đó: mở cửa đúng/sai, khớp nhưng tin cậy thấp, tài khoản bị khóa, khách hết hạn, đột nhập, phát lại tin cũ, giả mạo chữ ký, lệnh mở quá hạn, thêm/xóa vân tay từ app (kể cả không đặt tay, ô đã có vân tay cũ, board mất mạng), firmware cũ, rò điện → khóa van + còi cửa, nhiễm bẩn → giữ mẫu, ưu tiên còi, phân quyền, đèn phòng (từ xa, hẹn giờ, tự sáng khi mở cửa tối, nháy khi báo động), chế độ im lặng, tắt còi bằng vân tay, 3 mẫu mỗi ngón. Sửa code xong nên chạy lab để chắc không làm hỏng gì. Code: `lock/lab.py`.

## Bảo mật

- Mọi `/api/*` cần **đăng nhập**. Mật khẩu băm `scrypt`; phiên là cookie `HttpOnly`, `SameSite=Strict` (cookie `Secure` khi đi qua HTTPS), hết hạn sau 30 ngày không dùng. POST cần header `X-Nat: 1` (chống CSRF).
- Đăng nhập sai 5 lần trong 10 phút thì **IP đó** bị khóa 15 phút. Đổi mật khẩu, khóa tài khoản hay đổi vai trò sẽ đăng xuất mọi máy của người đó. Cài đặt → **Máy đang đăng nhập** để đăng xuất từng máy.
- Tài khoản quản trị đầu tiên chỉ tạo được trong mạng nhà, bằng mã cài đặt (`web_pin` trong `data/config.json`). Luôn phải còn ít nhất một quản trị viên.
- **Có header Cloudflare là coi như truy cập từ xa**, kể cả khi server chạy trong Docker.
  - `/scan`, `/poll`, `/ack` và `/docs` bị chặn từ xa.
  - Được phép từ xa: mở cửa, van, tắt còi (`allow_open_via_tunnel`).
  - Chỉ trong nhà: mọi việc quản trị (người dùng, vân tay, kịch bản, bình mẫu, thử còi) (`allow_admin_via_tunnel`). Từ xa vẫn đổi được mật khẩu của chính mình.
  - Mọi POST khác từ xa bị từ chối.
- Tin của thiết bị cửa ký HMAC-SHA256 kèm bộ đếm tăng dần (chống giả mạo và gửi lại). Lệnh mở và lệnh còi gắn với một số ngẫu nhiên của board.
- **Broker Mosquitto**:
  - Không cho kết nối ẩn danh. Mỗi thiết bị và mỗi tài khoản app có mật khẩu riêng, do hub sinh ra.
  - ACL chỉ cho đọc và ghi đúng topic của mình: board chỉ ghi `nat/door/door-01/req/*`, app chỉ ghi `nat/app/<tên mình>/req`, khách chỉ đọc `nat/state/door`.
  - Tài khoản bị khóa hoặc hết hạn bị gỡ khỏi broker trong vòng 5 giây.
  - Có TLS ở cổng 8883, chứng chỉ do CA riêng của nhà cấp.
  - Mật khẩu gốc nằm trong `data/mqtt/creds.json` (0600). Container chỉ thấy `data/mqtt/broker/` (passwd, acl, chứng chỉ).
- Broker Python cũ (`mqtt_broker/`) **không có mật khẩu** và chỉ còn dùng khi chưa chạy Mosquitto; mặc định nghe `127.0.0.1`.
- Qua `http://IP:8088` (không HTTPS), mật khẩu đi dạng chữ thường trong WiFi. Ở WiFi dùng chung hãy dùng đường HTTPS.

## Xử lý sự cố

| Hiện tượng | Nguyên nhân thường gặp |
|---|---|
| LCD báo `Mat ket noi host` | Sai `HOST_IP` (máy server đổi IP?), server chưa chạy, tường lửa chặn 8088 |
| Board không vào WiFi | WiFi 5GHz: ESP32 chỉ dùng **2.4GHz** |
| Quét vân tay toàn báo sai | Xem **Lịch sử**: "gần khớp ID x, tin cậy thấp" nghĩa là đặt lệch/ngón khô, đặt phẳng và phủ kín mặt kính; "không khớp" nghĩa là cảm biến không tìm thấy, thêm lại ngón đó. Ngưỡng ở `CONFIDENCE_MIN` trong firmware |
| Nút **Thêm vân tay mới** bị mờ | Board offline hoặc firmware cũ chưa báo phiên bản. Nạp `esp32_combo` mới |
| Thẻ còi báo "BOARD CHƯA CÓ CÒI" | Board đang chạy firmware cũ (không hỏi `v=2`). Nạp lại firmware mới |
| LCD trống | Chỉnh biến trở tương phản; kiểm tra địa chỉ `0x27` hay `0x3F` |
| Không nạp được board | Cáp **có truyền dữ liệu**; `UploadSpeed=115200`; giữ nút BOOT |
| Quên mật khẩu quản trị | Quản trị viên khác đặt lại trong tab Quản trị. Nếu không còn ai: dừng hub, đổi tên `data/hub.db`, chạy lại và tạo tài khoản mới bằng mã cài đặt |
| Cloudflared trả 404 mọi trang | Máy có `~/.cloudflared/config.yml` khác. `tunnel.sh` đã dùng HOME riêng |
