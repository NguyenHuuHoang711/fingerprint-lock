// Kieu du lieu hub phat qua broker (nat/state/*) va tra ve khi dang nhap.

export type Role = 'admin' | 'member' | 'guest';

export interface User {
  id: number;
  username: string;
  name: string;
  role: Role;
  active: boolean;
}

export interface MqttCreds {
  url: string;          // ws://<hub>:9001 trong nha, wss://<tunnel>/mqtt tu xa
  proxy_url: string;    // ws(s)://<hub>/mqtt: di qua hub neu cong 9001 bi chan
  username: string;
  password: string;
  client_id: string;
  topics: { state: string; events: string; req: string; res: string };
}

export interface Session {
  hub: string;          // http://192.168.x.x:8088 hoac https://...
  user: User;
  mqtt: MqttCreds;
  actions: string[];    // lenh tai khoan nay duoc phep
}

export interface DoorState {
  door: 'open' | 'closed';
  last_open_ts: number | null;
  board: { online: boolean; fw: string | null; transport: string | null; link: string | null };
}

export interface SirenState {
  code: number;
  label: string;
  active: boolean;
  sounding: boolean;
  quiet: boolean;
  quiet_until: number | null;
  quiet_forever: boolean;
  quiet_supported: boolean;
  hw_online: boolean;
}

export interface LightState {
  on: boolean;
  level: number;
  off_at: number | null;
  auto_door: boolean;
  alarm_flash: boolean;
  auto: boolean;
  output: number;
  supported: boolean;
  online: boolean;
  synced: boolean;
  dark: boolean;
}

export interface Reading { value: number; unit: string; z: number | null; stuck: boolean | null }

export interface WaterState {
  online: boolean;
  simulated: boolean;
  status?: string;
  status_vi?: string;
  level?: number;              // 0 binh thuong .. 4 nguy hiem dien
  score?: number;
  hazard?: boolean;
  factors?: string[];
  actions?: string[];
  ml?: { label: string | null; conf: number | null };
  actuators?: { valve_state: string; valve_mode: string; alarm_active: boolean; alarm_muted: boolean;
                sample_preserved: boolean; last_actuation_reason: string | null };
  latest?: Record<string, Reading>;
  series?: Record<string, number[]>;
}

export interface HubEvent { ts: number; kind: string; text: string; src: string; uid: number | null }

export interface HubState {
  hub?: { online: boolean };
  door?: DoorState;
  siren?: SirenState;
  light?: LightState;
  water?: WaterState;
  summary?: { today: { open: number; fail: number; warn: number } };
  history?: { events: HubEvent[] };
}

export type ConnStatus = 'connecting' | 'online' | 'reconnecting' | 'offline';

export interface ActionResult { id?: string; ok: boolean; error?: string; result?: any }
