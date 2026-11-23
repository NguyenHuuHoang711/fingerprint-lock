import React from 'react';
import { ScrollView, Text, View } from 'react-native';
import DoorCard from '../components/DoorCard';
import LightCard from '../components/LightCard';
import SirenCard from '../components/SirenCard';
import { Card, s } from '../components/ui';
import WaterCard from '../components/WaterCard';
import { useHub } from '../context/HubContext';
import { C } from '../theme';

function greet() {
  const h = new Date().getHours();
  return h < 11 ? 'Chào buổi sáng' : h < 14 ? 'Chào buổi trưa' : h < 18 ? 'Chào buổi chiều' : 'Chào buổi tối';
}

export default function HomeScreen() {
  const { session, state } = useHub();
  const t = state.summary?.today;
  return (
    <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 110 }}>
      <Text style={s.sub}>{new Date().toLocaleDateString('vi-VN', { weekday: 'long', day: 'numeric', month: 'long' })}</Text>
      <Text style={[s.h1, { marginBottom: 14 }]}>{greet()}, {session?.user.name}</Text>
      <DoorCard />
      <WaterCard />
      {t ? (
        <Card title="Hôm nay">
          <View style={{ flexDirection: 'row', gap: 8 }}>
            {[[t.open, 'Lần mở', C.ok], [t.fail, 'Vân tay sai', C.bad], [t.warn, 'Cảnh báo', C.warn]].map(([n, l, c]) => (
              <View key={String(l)} style={{ flex: 1, backgroundColor: C.card2, borderRadius: 14, padding: 12, alignItems: 'center' }}>
                <Text style={{ color: String(c), fontSize: 24, fontWeight: '800' }}>{n}</Text>
                <Text style={s.sub}>{l}</Text>
              </View>
            ))}
          </View>
        </Card>
      ) : null}
      <SirenCard />
      <LightCard />
    </ScrollView>
  );
}
