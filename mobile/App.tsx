import { StatusBar } from 'expo-status-bar';
import React, { useState } from 'react';
import { ActivityIndicator, Pressable, Text, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { ConnectionBar, Toast } from './src/components/StatusBar';
import { HubProvider, useHub } from './src/context/HubContext';
import HistoryScreen from './src/screens/HistoryScreen';
import HomeScreen from './src/screens/HomeScreen';
import LoginScreen from './src/screens/LoginScreen';
import SettingsScreen from './src/screens/SettingsScreen';
import WaterScreen from './src/screens/WaterScreen';
import { C } from './src/theme';

const TABS = [
  { key: 'home', label: 'Tổng quan', icon: '🏠', Screen: HomeScreen },
  { key: 'water', label: 'Nước', icon: '💧', Screen: WaterScreen, need: 'water.valve' },
  { key: 'hist', label: 'Nhật ký', icon: '🕘', Screen: HistoryScreen },
  { key: 'me', label: 'Tài khoản', icon: '👤', Screen: SettingsScreen },
];

function Main() {
  const { ready, session, can } = useHub();
  const [tab, setTab] = useState('home');
  if (!ready) return <View style={{ flex: 1, justifyContent: 'center' }}><ActivityIndicator color={C.acc} /></View>;
  if (!session) return <LoginScreen />;
  const tabs = TABS.filter((t) => !t.need || can(t.need));
  const Cur = (tabs.find((t) => t.key === tab) || tabs[0]).Screen;
  return (
    <View style={{ flex: 1 }}>
      <ConnectionBar />
      <View style={{ flex: 1 }}><Cur /></View>
      <View style={{ flexDirection: 'row', borderTopWidth: 1, borderTopColor: C.line, backgroundColor: 'rgba(12,16,26,0.96)', paddingBottom: 6 }}>
        {tabs.map((t) => {
          const on = t.key === (tabs.find((x) => x.key === tab) || tabs[0]).key;
          return (
            <Pressable key={t.key} onPress={() => setTab(t.key)} accessibilityRole="tab" accessibilityState={{ selected: on }}
              style={{ flex: 1, alignItems: 'center', paddingVertical: 8 }}>
              <Text style={{ fontSize: 20, opacity: on ? 1 : 0.55 }}>{t.icon}</Text>
              <Text style={{ color: on ? C.acc : C.mut, fontSize: 11.5, fontWeight: '600', marginTop: 2 }}>{t.label}</Text>
            </Pressable>
          );
        })}
      </View>
      <Toast />
    </View>
  );
}

export default function App() {
  return (
    <SafeAreaProvider>
      <HubProvider>
        <SafeAreaView style={{ flex: 1, backgroundColor: C.bg }} edges={['top', 'bottom']}>
          <StatusBar style="light" />
          <Main />
        </SafeAreaView>
      </HubProvider>
    </SafeAreaProvider>
  );
}
