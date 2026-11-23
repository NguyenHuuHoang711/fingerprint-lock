import React from 'react';
import { ScrollView, Text, View } from 'react-native';
import { Badge, Btn, Card, s } from '../components/ui';
import { useHub } from '../context/HubContext';
import { C } from '../theme';

const ROLE_VI = { admin: 'Quản trị', member: 'Thành viên', guest: 'Khách' };

export default function SettingsScreen() {
  const { session, status, state, logout, run, notify } = useHub();
  if (!session) return null;
  const ping = async () => {
    const t0 = Date.now();
    const r = await run('ping');
    if (r.ok) notify(`Hub trả lời sau ${Date.now() - t0} ms (qua broker)`);
  };
  const Row = ({ k, v }: { k: string; v: string }) => (
    <View style={{ flexDirection: 'row', paddingVertical: 6 }}>
      <Text style={[s.sub, { width: 120 }]}>{k}</Text><Text style={[s.txt, { flex: 1 }]} selectable>{v}</Text>
    </View>
  );
  return (
    <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 110 }}>
      <Text style={[s.h1, { marginBottom: 14 }]}>Tài khoản</Text>
      <Card title={session.user.name} right={<Badge text={ROLE_VI[session.user.role]} color={session.user.role === 'admin' ? C.acc2 : C.acc} />}>
        <Row k="Tên đăng nhập" v={session.user.username} />
        <Row k="Hub" v={session.hub} />
        <Row k="Quyền" v={session.actions.join(', ')} />
      </Card>
      <Card title="Kết nối broker" right={<Badge text={status.toUpperCase()} color={status === 'online' ? C.ok : C.warn} />}>
        <Row k="Broker" v={session.mqtt.url} />
        <Row k="Tài khoản MQTT" v={session.mqtt.username} />
        <Row k="Gửi lệnh tới" v={session.mqtt.topics.req} />
        <Row k="Nhận trả lời" v={session.mqtt.topics.res} />
        <Row k="Hub" v={state.hub?.online ? 'đang chạy' : 'không rõ'} />
        <Btn title="Đo độ trễ (ping)" kind="ghost" small onPress={ping} style={{ marginTop: 8 }} disabled={status !== 'online'} />
      </Card>
      <Btn title="Đăng xuất" kind="danger" onPress={logout} />
      <Text style={[s.sub, { textAlign: 'center', marginTop: 14 }]}>Thêm vân tay, quản lý người dùng: dùng app web của hub (trong mạng nhà).</Text>
    </ScrollView>
  );
}
