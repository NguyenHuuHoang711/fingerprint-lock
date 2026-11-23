import React from 'react';
import { Text, View } from 'react-native';
import { useHub } from '../context/HubContext';
import { C } from '../theme';
import { Badge, Btn, Card, Chip, s } from './ui';

export default function SirenCard() {
  const { state, run, can, busy, status } = useHub();
  const sr = state.siren;
  if (!sr) return null;
  const ok = can('siren.mute') && status === 'online';
  const left = sr.quiet && !sr.quiet_forever && sr.quiet_until ? Math.max(1, Math.round((sr.quiet_until - Date.now() / 1000) / 60)) : 0;
  return (
    <Card title="Còi báo động" tone={sr.active && sr.sounding ? C.bad : sr.quiet ? C.acc2 : undefined}
      right={<Badge text={sr.quiet ? (sr.quiet_forever ? 'IM LẶNG' : `IM LẶNG · ${left} PHÚT`) : sr.hw_online ? 'SẴN SÀNG' : 'CHƯA CÓ CÒI'}
        color={sr.quiet ? C.acc2 : sr.hw_online ? C.ok : C.mut} />}>
      <Text style={s.big}>{sr.active ? (sr.sounding ? 'ĐANG HÚ: ' : 'ĐANG BÁO (còi im): ') + sr.label : sr.quiet ? 'Chế độ im lặng' : 'Yên tĩnh'}</Text>
      <View style={{ flexDirection: 'row', gap: 8, marginTop: 12 }}>
        <Btn title="Tắt còi" kind="danger" style={{ flex: 1 }} disabled={!ok || !sr.active} loading={busy === 'siren.mute'}
          onPress={() => run('siren.mute', {}, 'Đã tắt còi')} />
        <Btn title="Thử 3 giây" kind="ghost" disabled={!ok} loading={busy === 'siren.test'} onPress={() => run('siren.test', {}, 'Đang thử còi')} />
      </View>
      <Text style={[s.sub, { marginTop: 12, marginBottom: 6 }]}>Chế độ im lặng (còi câm, app và LCD vẫn báo):</Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6 }}>
        {sr.quiet ? (
          <Chip title="Bật lại còi" onPress={() => run('siren.quiet', { minutes: 0 }, 'Đã bật lại còi')} disabled={!ok} />
        ) : (
          [[15, '15 phút'], [60, '1 giờ'], [-1, 'Đến khi bật lại']].map(([m, t]) => (
            <Chip key={String(m)} title={String(t)} disabled={!ok}
              onPress={() => run('siren.quiet', { minutes: m }, `Còi im lặng ${t}`)} />
          ))
        )}
      </View>
    </Card>
  );
}
