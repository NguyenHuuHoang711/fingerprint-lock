import React from 'react';
import { Text, View } from 'react-native';
import { useHub } from '../context/HubContext';
import { C, SENSOR_VI, WATER_COLOR } from '../theme';
import { Badge, Btn, Card, Spark, s } from './ui';

const MAIN = ['ph', 'turbidity', 'tds', 'chlorine', 'temperature', 'electrical_leak'];

export function fmt(v: number | undefined | null, unit = '') {
  if (v == null || Number.isNaN(v)) return '–';
  const n = Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(2);
  return unit ? `${n} ${unit}` : n;
}

/** Tom tat nuoc tren Tong quan. full = man hinh Nuoc (them so do + dieu khien van). */
export default function WaterCard({ full = false }: { full?: boolean }) {
  const { state, run, can, busy, status } = useHub();
  const w = state.water;
  if (!can('water.valve') && !full) return null;
  if (!w) return <Card title="Nguồn nước"><Text style={s.sub}>Đang chờ dữ liệu…</Text></Card>;
  if (!w.online) return <Card title="Nguồn nước"><Text style={s.sub}>Module nước chưa chạy</Text></Card>;
  const col = WATER_COLOR[w.level ?? 0];
  const a = w.actuators;
  const ok = status === 'online' && can('water.valve');
  return (
    <>
      <Card title="Nguồn nước" tone={(w.level ?? 0) > 0 ? col : undefined}
        right={<Badge text={w.simulated ? 'MÔ PHỎNG' : 'CẢM BIẾN THẬT'} color={w.simulated ? C.warn : C.ok} />}>
        <Text style={[s.big, { color: col }]}>{w.status_vi}</Text>
        <Text style={s.sub}>Điểm bất thường {fmt(w.score)}% · van {a?.valve_state === 'OPEN' ? 'mở' : 'đóng'} ({a?.valve_mode === 'AUTO' ? 'tự động' : 'thủ công'})</Text>
        {w.ml?.label ? <Text style={s.sub}>AI nhận định: {w.ml.label}{w.ml.conf != null ? ` (${fmt(w.ml.conf)}%)` : ''}</Text> : null}
        {(w.factors || []).slice(0, full ? 5 : 2).map((f, i) => <Text key={i} style={[s.sub, { color: col }]}>• {f}</Text>)}
      </Card>
      {full && (
        <>
          <Card title="Chỉ số (cập nhật mỗi giây)">
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 10 }}>
              {MAIN.filter((k) => w.latest?.[k]).map((k) => {
                const r = w.latest![k];
                return (
                  <View key={k} style={{ width: '47%', backgroundColor: C.card2, borderRadius: 14, padding: 10 }}>
                    <Text style={s.sub}>{SENSOR_VI[k] || k}</Text>
                    <Text style={[s.txt, { fontWeight: '800', fontSize: 17 }]}>{fmt(r.value, r.unit)}</Text>
                    <Spark data={w.series?.[k] || []} color={r.z != null && Math.abs(r.z) > 3 ? C.bad : C.water} />
                  </View>
                );
              })}
            </View>
          </Card>
          <Card title="Điều khiển">
            <View style={{ flexDirection: 'row', gap: 8 }}>
              <Btn title={a?.valve_state === 'OPEN' ? 'Đóng van' : 'Mở van'} kind={a?.valve_state === 'OPEN' ? 'danger' : 'ok'}
                style={{ flex: 1 }} disabled={!ok} loading={busy === 'water.valve'}
                onPress={() => run('water.valve', { action: a?.valve_state === 'OPEN' ? 'CLOSE' : 'OPEN', mode: 'MANUAL' },
                  a?.valve_state === 'OPEN' ? 'Đã gửi lệnh đóng van' : 'Đã gửi lệnh mở van')} />
              <Btn title="Về tự động" kind="ghost" disabled={!ok || a?.valve_mode === 'AUTO'}
                onPress={() => run('water.valve', { action: a?.valve_state === 'OPEN' ? 'OPEN' : 'CLOSE', mode: 'AUTO' }, 'Van về chế độ tự động')} />
            </View>
            {a?.alarm_active ? (
              <Btn title={a.alarm_muted ? 'Bật lại còi nước' : 'Tắt tiếng còi nước'} kind="ghost" style={{ marginTop: 8 }} disabled={!ok}
                onPress={() => run('water.mute', { muted: !a.alarm_muted })} />
            ) : null}
            {a?.last_actuation_reason ? <Text style={[s.sub, { marginTop: 8 }]}>Lần tác động gần nhất: {a.last_actuation_reason}</Text> : null}
          </Card>
        </>
      )}
    </>
  );
}
