import React, { useMemo, useState } from 'react';
import { FlatList, Text, View } from 'react-native';
import { Chip, s } from '../components/ui';
import { useHub } from '../context/HubContext';
import { C } from '../theme';
import { HubEvent } from '../types';

const KIND: Record<string, [string, string]> = {
  open: ['🔓', C.ok], fail: ['✖', C.bad], warn: ['⚠', C.warn], info: ['•', C.acc],
};
const FILTERS: [string, (e: HubEvent) => boolean][] = [
  ['Tất cả', () => true],
  ['Cửa', (e) => e.src === 'lock'],
  ['Nước', (e) => e.src === 'water'],
  ['Cảnh báo', (e) => e.kind === 'warn' || e.kind === 'fail'],
];

export default function HistoryScreen() {
  const { events, can } = useHub();
  const [f, setF] = useState(0);
  const list = useMemo(() => events.filter(FILTERS[f][1]), [events, f]);
  if (!can('siren.mute')) {
    return <View style={{ padding: 22, paddingTop: 30 }}><Text style={s.h1}>Nhật ký</Text>
      <Text style={[s.sub, { marginTop: 8 }]}>Tài khoản khách không xem được nhật ký (broker không cấp quyền topic nat/events).</Text></View>;
  }
  return (
    <View style={{ flex: 1 }}>
      <View style={{ padding: 16, paddingBottom: 6 }}>
        <Text style={s.h1}>Nhật ký</Text>
        <Text style={s.sub}>Sự kiện mới hiện ngay khi hub phát lên broker</Text>
        <View style={{ flexDirection: 'row', gap: 6, marginTop: 10 }}>
          {FILTERS.map(([t], i) => <Chip key={t} title={t} selected={f === i} onPress={() => setF(i)} />)}
        </View>
      </View>
      <FlatList
        data={list}
        keyExtractor={(e) => String(e.ts)}
        contentContainerStyle={{ padding: 16, paddingBottom: 110 }}
        ListEmptyComponent={<Text style={s.sub}>Chưa có sự kiện</Text>}
        renderItem={({ item }) => {
          const [ic, col] = KIND[item.kind] || KIND.info;
          return (
            <View style={{ flexDirection: 'row', gap: 12, paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: C.line }}>
              <View style={{ width: 34, height: 34, borderRadius: 11, backgroundColor: col + '26', alignItems: 'center', justifyContent: 'center' }}>
                <Text style={{ color: col, fontSize: 16 }}>{ic}</Text>
              </View>
              <View style={{ flex: 1 }}>
                <Text style={s.txt}>{item.text}</Text>
                <Text style={s.sub}>{new Date(item.ts * 1000).toLocaleString('vi-VN')} · {item.src === 'water' ? 'nước' : 'cửa'}</Text>
              </View>
            </View>
          );
        }}
      />
    </View>
  );
}
