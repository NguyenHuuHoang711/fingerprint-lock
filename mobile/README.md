# App di động Nhà An Toàn (React Native · Expo SDK 58)

App nối thẳng vào **broker Mosquitto** qua MQTT-over-WebSocket. Hub chỉ tham gia đúng một lần lúc đăng nhập, để cấp tài khoản MQTT riêng.

```
Đăng nhập: POST http://<hub>:8088/api/app/login  ->  { mqtt: url, username "app.<tên>", password, topics }
Nhận (QoS 1, retain): nat/state/{door,siren,light,water,summary,history,hub}   nat/events
Gửi lệnh:  nat/app/<tên>/req  {"id","action","args"}   ->   trả lời ở nat/app/<tên>/res
```

Broker chỉ cho mỗi tài khoản gửi lệnh dưới **chính tên mình**. Tài khoản khách chỉ đọc được `nat/state/door`. Hub kiểm tra lại vai trò trước khi làm bất kỳ lệnh nào.

## Chạy

```bash
cd mobile
npm install
npx expo start          # quét QR bằng app Expo Go (SDK 58) trên điện thoại cùng WiFi với hub
npx expo start --web    # chạy thử trên trình duyệt
```

Ở màn hình đăng nhập, nhập địa chỉ hub (ví dụ `192.168.1.5:8088`) và tài khoản do quản trị viên tạo trong app web.

## Cấu trúc

| Thư mục | Vai trò |
|---|---|
| `src/services/api.ts` | Đăng nhập HTTP, kiểm tra dữ liệu nhập (địa chỉ hub, tên đăng nhập, mật khẩu), hết giờ chờ 8 giây |
| `src/services/hubClient.ts` | Client MQTT: đăng ký topic, gửi yêu cầu kèm mã `id` và chờ trả lời (6 giây), tự kết nối lại mỗi 2 giây, cổng 9001 bị chặn thì tự chuyển sang đường `/mqtt` qua hub |
| `src/services/storage.ts` | Nhớ phiên (AsyncStorage). Không lưu mật khẩu đăng nhập |
| `src/context/HubContext.tsx` | Trạng thái chung: phiên, kết nối, dữ liệu hub, `run(action)` |
| `src/components/` | `DoorCard`, `SirenCard`, `LightCard`, `WaterCard`, `StatusBar` (dải mất kết nối + thông báo), `ui.tsx` (Card, Btn, Chip, Toggle, Spark) |
| `src/screens/` | Đăng nhập, Tổng quan, Nước, Nhật ký, Tài khoản |

## Xử lý lỗi

- Mất mạng hoặc broker: dải vàng "Mất kết nối, đang tự kết nối lại…" hiện lên, nút bị khóa, lệnh trả lỗi ngay chứ không treo.
- Hub tắt: hub có LWT `nat/state/hub`, nên app báo "Broker online nhưng hub đang tắt".
- Tin hỏng hoặc không phải JSON thì bị bỏ qua. Giá trị sai (ví dụ độ sáng 500) bị hub từ chối và app hiện lý do.
- Broker từ chối tài khoản (bị khóa hoặc hết hạn) thì app dừng thử lại và báo đăng nhập lại.

## Ảnh màn hình

`docs/images/app-rn-*.png`: các ảnh chụp bản web, chạy với hub và broker thử nghiệm, có board ảo nối MQTT.

## Đóng gói APK

Máy này chưa có Android SDK. Có hai cách:

- `npx expo run:android`: cần Android Studio.
- `eas build -p android --profile preview`: build trên mây, cần tài khoản Expo.

Nếu hub dùng `http://` trong mạng nhà, bản APK phải cho phép kết nối không mã hóa, qua `expo-build-properties` → `android.usesCleartextTraffic`. Expo Go không cần bước này.
