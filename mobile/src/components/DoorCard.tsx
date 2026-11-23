import React from 'react';
import { Text, View } from 'react-native';
import { useHub } from '../context/HubContext';
import { C } from '../theme';
import { Badge, Btn, Card, s } from './ui';

export function ago(ts: number | null | undefined): string {
  if (!ts) return 'chưa có';
  const d = Math.max(0, Date.now() / 1000 - ts);
  if (d < 60) return 'vừa xong';
  if (d < 3600) return `${Math.round(d / 60)} phút trước`;
  if (d < 86400) return `${Math.round(d / 3600)} giờ trước`;
  return new Date(ts * 1000).toLocaleDateString('vi-VN');
}

export default function DoorCard() {
  const { state, run, can, busy, status } = useHub();
  const d = state.door;
  const open = d?.door === 'open';
  const online = !!d?.board.online;
  return (
    <Card title="Cửa chính" tone={open ? C.ok : undefined}
      right={<Badge text={online ? `BOARD ONLINE${d?.board.transport === 'mqtt' ? ' · MQTT' : ''}` : 'BOARD OFFLINE'} color={online ? C.ok : C.bad} />}>
      <Text style={s.big}>{!d ? '…' : open ? 'Đang mở' : 'Đang khóa'}</Text>
      <Text style={s.sub}>Lần mở gần nhất: {ago(d?.last_open_ts)}{d?.board.fw ? ` · firmware ${d.board.fw}` : ''}</Text>
      <View style={{ height: 12 }} />
      <Btn title={open ? 'Cửa đang mở…' : 'Mở cửa'} kind="ok" disabled={!can('door.open') || status !== 'online' || open || !online}
        loading={busy === 'door.open'} onPress={() => run('door.open', {}, 'Đã gửi lệnh mở cửa')} />
      {!online && d ? <Text style={[s.sub, { marginTop: 8, color: C.warn }]}>Board cửa mất kết nối: lệnh mở sẽ không tới được.</Text> : null}
    </Card>
  );
}
