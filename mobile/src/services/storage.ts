// Nho phien dang nhap tren may (khong luu mat khau dang nhap, chi luu tai khoan MQTT hub cap).
import AsyncStorage from '@react-native-async-storage/async-storage';
import { Session } from '../types';

const KEY = 'nat.session.v1';
const HUB_KEY = 'nat.lastHub';

export async function loadSession(): Promise<Session | null> {
  try {
    const s = await AsyncStorage.getItem(KEY);
    return s ? (JSON.parse(s) as Session) : null;
  } catch {
    return null;
  }
}

export async function saveSession(s: Session) {
  await AsyncStorage.multiSet([[KEY, JSON.stringify(s)], [HUB_KEY, s.hub]]);
}

export async function clearSession() {
  await AsyncStorage.removeItem(KEY);
}

export async function lastHub(): Promise<string> {
  return (await AsyncStorage.getItem(HUB_KEY)) || '';
}
