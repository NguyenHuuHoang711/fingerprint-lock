// Mau giong app web cua hub (static/app.html, giao dien toi).
export const C = {
  bg: '#0a0d14',
  card: 'rgba(255,255,255,0.05)',
  card2: 'rgba(255,255,255,0.035)',
  line: 'rgba(255,255,255,0.08)',
  txt: '#eef1f7',
  mut: '#8b95a8',
  acc: '#4c8dff',
  acc2: '#7b5cff',
  ok: '#2ecc71',
  warn: '#ffb020',
  orange: '#ff8a3d',
  bad: '#ff5468',
  water: '#2fc4e8',
  input: 'rgba(0,0,0,0.22)',
};

export const R = 22;

// muc nuoc 0..4 -> mau
export const WATER_COLOR = [C.ok, C.warn, C.orange, C.bad, C.bad];

export const SENSOR_VI: Record<string, string> = {
  ph: 'pH',
  ec: 'Độ dẫn điện',
  tds: 'TDS',
  turbidity: 'Độ đục',
  orp: 'ORP',
  chlorine: 'Clo dư',
  temperature: 'Nhiệt độ',
  electrical_leak: 'Rò điện',
  flow: 'Lưu lượng',
  pressure: 'Áp suất',
};
