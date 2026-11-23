// Ket noi broker MQTT (WebSocket): nhan trang thai retain + su kien, gui yeu cau va cho tra loi co ma id.
// mqtt.js tu ket noi lai (reconnectPeriod); yeu cau gui luc mat mang bi tu choi ngay, khong treo.
import mqtt, { MqttClient } from 'mqtt';
import { ActionResult, ConnStatus, HubEvent, MqttCreds } from '../types';

type Handlers = {
  onStatus: (s: ConnStatus, detail?: string) => void;
  onState: (key: string, value: any) => void;
  onEvent: (e: HubEvent) => void;
};

type Pending = { resolve: (r: ActionResult) => void; timer: ReturnType<typeof setTimeout> };

export class HubClient {
  private c: MqttClient | null = null;
  private pending = new Map<string, Pending>();
  private seq = 0;
  private useProxy = false;
  private failures = 0;

  constructor(private creds: MqttCreds, private h: Handlers) {}

  connect() {
    this.end();
    const url = this.useProxy ? this.creds.proxy_url : this.creds.url;
    this.h.onStatus('connecting', url);
    const c = mqtt.connect(url, {
      username: this.creds.username,
      password: this.creds.password,
      clientId: this.creds.client_id + Math.random().toString(16).slice(2, 8),
      protocolVersion: 4,
      clean: true,
      keepalive: 20,
      reconnectPeriod: 2000,       // mat mang -> tu thu lai moi 2 giay
      connectTimeout: 8000,
    });
    this.c = c;
    c.on('connect', () => {
      this.failures = 0;
      c.subscribe([this.creds.topics.state, this.creds.topics.events, this.creds.topics.res], { qos: 1 });
      this.h.onStatus('online');
    });
    c.on('reconnect', () => this.h.onStatus('reconnecting'));
    c.on('offline', () => this.h.onStatus('offline'));
    c.on('error', (e) => {
      this.failures += 1;
      const msg = String(e?.message || e);
      if (/not authori[sz]ed|bad user/i.test(msg)) {
        this.h.onStatus('offline', 'Broker từ chối tài khoản: đăng nhập lại');
        c.end(true);
        return;
      }
      // cong 9001 bi chan (vd mang khach, tunnel)? thu duong qua hub /mqtt
      if (this.failures >= 2 && !this.useProxy) {
        this.useProxy = true;
        this.connect();
      }
    });
    c.on('message', (topic, payload) => this.onMessage(topic, payload.toString()));
  }

  private onMessage(topic: string, text: string) {
    let d: any;
    try {
      d = JSON.parse(text);
    } catch {
      return;                                     // bo tin hong, khong lam sap app
    }
    if (topic === this.creds.topics.res) {
      const p = d?.id && this.pending.get(d.id);
      if (p) {
        clearTimeout(p.timer);
        this.pending.delete(d.id);
        p.resolve(d);
      }
    } else if (topic === this.creds.topics.events) {
      this.h.onEvent(d);
    } else if (topic.startsWith('nat/state/')) {
      this.h.onState(topic.slice(10), d);
    }
  }

  /** Gui yeu cau toi hub. Luon tra ve (khong nem loi): ok=false kem ly do neu that bai. */
  request(action: string, args: Record<string, unknown> = {}, timeoutMs = 6000): Promise<ActionResult> {
    const c = this.c;
    if (!c || !c.connected) return Promise.resolve({ ok: false, error: 'Mất kết nối broker, đang thử lại…' });
    const id = `${Date.now().toString(36)}-${++this.seq}`;
    return new Promise((resolve) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        resolve({ ok: false, error: 'Hub không trả lời kịp' });
      }, timeoutMs);
      this.pending.set(id, { resolve, timer });
      c.publish(this.creds.topics.req, JSON.stringify({ id, action, args }), { qos: 1 }, (err) => {
        if (err) {
          clearTimeout(timer);
          this.pending.delete(id);
          resolve({ ok: false, error: 'Gửi lệnh thất bại' });
        }
      });
    });
  }

  end() {
    this.pending.forEach((p) => {
      clearTimeout(p.timer);
      p.resolve({ ok: false, error: 'Đã ngắt kết nối' });
    });
    this.pending.clear();
    if (this.c) {
      this.c.removeAllListeners();
      this.c.end(true);
      this.c = null;
    }
  }
}
