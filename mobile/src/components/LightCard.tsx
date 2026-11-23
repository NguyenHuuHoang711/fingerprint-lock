import React from 'react';
import { Pressable, Text, View } from 'react-native';
import { useHub } from '../context/HubContext';
import { C } from '../theme';
import { Badge, Card, Chip, Toggle, s } from './ui';

const LEVELS = [10, 25, 50, 75, 100];

export default function LightCard() {
  const { state, run, can, status } = useHub();
  const L = state.light;
  if (!L || !can('light.set')) return null;
  const ok = status === 'online';
  const offIn = L.on && L.off_at ? Math.max(0, Math.round(L.off_at - Date.now() / 1000)) : null;
  const set = (args: Record<string, unknown>, t?: string) => run('light.set', args, t);
  return (
    <Card title="Đèn phòng"
      right={<Badge text={!L.supported ? 'CHƯA HỖ TRỢ' : !L.online ? 'BOARD OFFLINE' : L.synced ? (L.output ? `BOARD: ${L.output}%` : 'BOARD: TẮT') : 'ĐANG GỬI…'}
        color={L.supported && L.online && L.synced ? C.ok : C.mut} />}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 14 }}>
        <Pressable accessibilityRole="button" accessibilityLabel={L.on ? 'Tắt đèn' : 'Bật đèn'} disabled={!ok}
          onPress={() => set({ on: !L.on }, L.on ? 'Đã tắt đèn' : 'Đã bật đèn')}
          style={{ width: 64, height: 64, borderRadius: 22, alignItems: 'center', justifyContent: 'center',
            backgroundColor: L.on ? '#ffd34d' : 'rgba(127,127,127,0.14)',
            shadowColor: '#ffc83c', shadowOpacity: L.on ? 0.3 + L.level / 200 : 0, shadowRadius: 10 + L.level / 4, elevation: L.on ? 8 : 0 }}>
          <Text style={{ fontSize: 28 }}>💡</Text>
        </Pressable>
        <View style={{ flex: 1 }}>
          <Text style={s.big}>{L.on ? `Đang bật · ${L.level}%` : 'Đang tắt'}</Text>
          <Text style={s.sub}>
            {offIn != null ? `tự tắt sau ${offIn >= 120 ? Math.round(offIn / 60) + ' phút' : offIn + ' giây'}` : 'LED trên board cửa mô phỏng đèn phòng'}
            {L.on && L.auto ? ' · tự bật vì mở cửa buổi tối' : ''}
          </Text>
        </View>
      </View>
      <Text style={[s.sub, { marginTop: 12, marginBottom: 6 }]}>Độ sáng</Text>
      <View style={{ flexDirection: 'row', gap: 6, flexWrap: 'wrap' }}>
        {LEVELS.map((lv) => <Chip key={lv} title={`${lv}%`} selected={L.on && L.level === lv} disabled={!ok}
          onPress={() => set({ on: true, level: lv })} />)}
      </View>
      <Text style={[s.sub, { marginTop: 12, marginBottom: 6 }]}>Tự tắt sau</Text>
      <View style={{ flexDirection: 'row', gap: 6, flexWrap: 'wrap' }}>
        {[[15, '15 phút'], [30, '30 phút'], [60, '1 giờ'], [0, 'Không hẹn']].map(([m, t]) => (
          <Chip key={String(m)} title={String(t)} disabled={!ok || !L.on} onPress={() => set({ timer: m }, m ? `Đèn tự tắt sau ${t}` : 'Đã bỏ hẹn giờ')} />
        ))}
      </View>
      <Toggle label="Tự sáng 3 phút khi mở cửa buổi tối" value={L.auto_door} disabled={!ok} onChange={(v) => set({ auto_door: v })} />
      <Toggle label="Nháy đèn khi có báo động" value={L.alarm_flash} disabled={!ok} onChange={(v) => set({ alarm_flash: v })} />
    </Card>
  );
}
