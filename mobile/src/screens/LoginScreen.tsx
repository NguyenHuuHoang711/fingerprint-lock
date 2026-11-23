import React, { useEffect, useState } from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, Text, TextInput, View } from 'react-native';
import { Btn, Card, s } from '../components/ui';
import { useHub } from '../context/HubContext';
import { normalizeHub, validateLogin } from '../services/api';
import { lastHub } from '../services/storage';
import { C } from '../theme';

export default function LoginScreen() {
  const { login } = useHub();
  const [hub, setHub] = useState('');
  const [user, setUser] = useState('');
  const [pw, setPw] = useState('');
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => { lastHub().then((h) => h && setHub(h)); }, []);

  const submit = async () => {
    setErr(null);
    try {
      normalizeHub(hub);                               // kiem tra du lieu truoc khi gui
      const bad = validateLogin(user, pw);
      if (bad) return setErr(bad);
    } catch (e: any) {
      return setErr(e.message);
    }
    setLoading(true);
    try {
      await login(hub, user, pw);
    } catch (e: any) {
      setErr(e.message || 'Đăng nhập thất bại');
    } finally {
      setLoading(false);
    }
  };

  return (
    <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
      <ScrollView contentContainerStyle={{ padding: 22, paddingTop: 70 }} keyboardShouldPersistTaps="handled">
        <Text style={{ fontSize: 44 }}>🏠</Text>
        <Text style={[s.h1, { marginTop: 8 }]}>Nhà An Toàn</Text>
        <Text style={[s.sub, { marginBottom: 22 }]}>Nước sạch, cửa an toàn: theo dõi và điều khiển qua broker MQTT</Text>
        <Card>
          <Field label="Địa chỉ hub" value={hub} onChange={setHub} placeholder="192.168.1.5:8088" keyboard="url" />
          <Field label="Tên đăng nhập" value={user} onChange={setUser} placeholder="vd: bo" />
          <Field label="Mật khẩu" value={pw} onChange={setPw} secure onSubmit={submit} />
          {err ? <Text style={{ color: C.bad, marginBottom: 10 }}>{err}</Text> : null}
          <Btn title="Đăng nhập" onPress={submit} loading={loading} />
        </Card>
        <Text style={[s.sub, { textAlign: 'center' }]}>Tài khoản do quản trị viên tạo trong app web của hub.</Text>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

function Field({ label, value, onChange, placeholder, secure, keyboard, onSubmit }: {
  label: string; value: string; onChange: (v: string) => void; placeholder?: string; secure?: boolean;
  keyboard?: 'url' | 'default'; onSubmit?: () => void;
}) {
  return (
    <View style={{ marginBottom: 12 }}>
      <Text style={[s.sub, { marginBottom: 5 }]}>{label}</Text>
      <TextInput value={value} onChangeText={onChange} placeholder={placeholder} placeholderTextColor={C.mut}
        secureTextEntry={secure} autoCapitalize="none" autoCorrect={false} keyboardType={keyboard === 'url' ? 'url' : 'default'}
        onSubmitEditing={onSubmit} accessibilityLabel={label}
        style={{ backgroundColor: C.input, color: C.txt, borderRadius: 12, borderWidth: 1, borderColor: C.line,
          paddingHorizontal: 14, height: 46, fontSize: 15.5 }} />
    </View>
  );
}
