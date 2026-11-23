// Dang nhap hub qua HTTP (lan duy nhat) -> nhan tai khoan MQTT rieng. Moi viec sau do di qua broker.
import { Session } from '../types';

/** Chuan hoa dia chi hub nguoi dung go: "192.168.1.5" -> "http://192.168.1.5:8088". Sai -> nem loi. */
export function normalizeHub(input: string): string {
  let s = input.trim().replace(/\/+$/, '');
  if (!s) throw new Error('Nhập địa chỉ hub (ví dụ 192.168.1.5:8088)');
  if (!/^https?:\/\//i.test(s)) s = 'http://' + s;
  let u: URL;
  try {
    u = new URL(s);
  } catch {
    throw new Error('Địa chỉ hub không hợp lệ');
  }
  if (!/^[a-z0-9.-]+$/i.test(u.hostname)) throw new Error('Tên máy chỉ gồm chữ, số, dấu chấm, gạch ngang');
  if (u.protocol === 'http:' && !u.port) u.port = '8088';
  return `${u.protocol}//${u.host}`;
}

export function validateLogin(username: string, password: string): string | null {
  if (!/^[a-z0-9._-]{2,32}$/.test(username.trim().toLowerCase())) return 'Tên đăng nhập 2–32 ký tự: chữ thường, số, . _ -';
  if (password.length < 8) return 'Mật khẩu tối thiểu 8 ký tự';
  return null;
}

export async function login(hubInput: string, username: string, password: string, timeoutMs = 8000): Promise<Session> {
  const hub = normalizeHub(hubInput);
  const bad = validateLogin(username, password);
  if (bad) throw new Error(bad);
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), timeoutMs);
  let r: Response;
  try {
    r = await fetch(hub + '/api/app/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Nat': '1' },
      body: JSON.stringify({ username: username.trim().toLowerCase(), password }),
      signal: ctl.signal,
    });
  } catch (e: any) {
    throw new Error(e?.name === 'AbortError' ? 'Hub không trả lời (kiểm tra cùng WiFi, đúng địa chỉ)' : 'Không kết nối được hub');
  } finally {
    clearTimeout(t);
  }
  const text = await r.text();
  if (!r.ok) throw new Error(text || `Lỗi ${r.status}`);
  const d = JSON.parse(text);
  if (!d?.mqtt?.url || !d?.user) throw new Error('Hub trả dữ liệu lạ: hãy cập nhật hub');
  return { hub, user: d.user, mqtt: d.mqtt, actions: d.actions || [] };
}
