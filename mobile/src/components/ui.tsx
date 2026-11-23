// Cac khoi giao dien dung lai: the, nut, chip, nhan trang thai, cong tac, bieu do nho.
import React from 'react';
import { ActivityIndicator, Pressable, StyleProp, StyleSheet, Text, View, ViewStyle } from 'react-native';
import { C, R } from '../theme';

export function Card({ title, right, children, style, tone }: {
  title?: string; right?: React.ReactNode; children: React.ReactNode; style?: StyleProp<ViewStyle>; tone?: string;
}) {
  return (
    <View style={[s.card, tone ? { borderColor: tone + '66', backgroundColor: tone + '14' } : null, style]}>
      {(title || right) && (
        <View style={s.cardHead}>
          {title ? <Text style={s.cardTitle}>{title.toUpperCase()}</Text> : <View />}
          {right}
        </View>
      )}
      {children}
    </View>
  );
}

export function Badge({ text, color = C.mut }: { text: string; color?: string }) {
  return (
    <View style={[s.badge, { backgroundColor: color + '26' }]}>
      <Text style={[s.badgeTx, { color }]}>{text}</Text>
    </View>
  );
}

export function Btn({ title, onPress, kind = 'primary', disabled, loading, style, small }: {
  title: string; onPress: () => void; kind?: 'primary' | 'danger' | 'ghost' | 'ok'; disabled?: boolean;
  loading?: boolean; style?: StyleProp<ViewStyle>; small?: boolean;
}) {
  const bg = { primary: C.acc, danger: C.bad, ok: C.ok, ghost: 'rgba(255,255,255,0.08)' }[kind];
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={title}
      disabled={disabled || loading}
      onPress={onPress}
      style={({ pressed }) => [s.btn, small && s.btnSmall, { backgroundColor: bg, opacity: disabled ? 0.4 : pressed ? 0.75 : 1 }, style]}
    >
      {loading ? <ActivityIndicator color="#fff" /> : <Text style={[s.btnTx, small && { fontSize: 13 }]}>{title}</Text>}
    </Pressable>
  );
}

export function Chip({ title, selected, onPress, disabled }: { title: string; selected?: boolean; onPress: () => void; disabled?: boolean }) {
  return (
    <Pressable
      accessibilityRole="button"
      disabled={disabled}
      onPress={onPress}
      style={[s.chip, selected && { backgroundColor: C.acc + '33', borderColor: C.acc }, disabled && { opacity: 0.4 }]}
    >
      <Text style={[s.chipTx, selected && { color: C.txt }]}>{title}</Text>
    </Pressable>
  );
}

export function Toggle({ value, onChange, disabled, label }: { value: boolean; onChange: (v: boolean) => void; disabled?: boolean; label: string }) {
  return (
    <Pressable accessibilityRole="switch" accessibilityState={{ checked: value }} accessibilityLabel={label}
      disabled={disabled} onPress={() => onChange(!value)} style={s.row}>
      <Text style={[s.rowTx, disabled && { opacity: 0.5 }]}>{label}</Text>
      <View style={[s.sw, value && { backgroundColor: C.ok }, disabled && { opacity: 0.4 }]}>
        <View style={[s.knob, value && { transform: [{ translateX: 18 }] }]} />
      </View>
    </Pressable>
  );
}

/** Bieu do cot nho (khong can thu vien ngoai). */
export function Spark({ data, color = C.water, height = 36 }: { data: number[]; color?: string; height?: number }) {
  if (!data?.length) return <View style={{ height }} />;
  const min = Math.min(...data), max = Math.max(...data), span = max - min || 1;
  return (
    <View style={{ height, flexDirection: 'row', alignItems: 'flex-end', gap: 2 }}>
      {data.map((v, i) => (
        <View key={i} style={{ flex: 1, height: 3 + ((v - min) / span) * (height - 3), backgroundColor: color,
          opacity: 0.35 + 0.65 * (i / data.length), borderRadius: 2 }} />
      ))}
    </View>
  );
}

export const s = StyleSheet.create({
  card: { backgroundColor: C.card, borderColor: C.line, borderWidth: 1, borderRadius: R, padding: 16, marginBottom: 12 },
  cardHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 },
  cardTitle: { color: C.mut, fontSize: 12.5, fontWeight: '700', letterSpacing: 1 },
  badge: { paddingHorizontal: 9, paddingVertical: 3, borderRadius: 99 },
  badgeTx: { fontSize: 11, fontWeight: '800', letterSpacing: 0.5 },
  btn: { height: 48, borderRadius: 14, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 16 },
  btnSmall: { height: 36, borderRadius: 11, paddingHorizontal: 12 },
  btnTx: { color: '#fff', fontWeight: '700', fontSize: 15.5 },
  chip: { borderWidth: 1, borderColor: C.line, paddingHorizontal: 12, paddingVertical: 7, borderRadius: 99, backgroundColor: C.card2 },
  chipTx: { color: C.mut, fontSize: 13, fontWeight: '600' },
  row: { flexDirection: 'row', alignItems: 'center', paddingVertical: 8 },
  rowTx: { flex: 1, color: C.txt, fontSize: 14 },
  sw: { width: 44, height: 26, borderRadius: 13, backgroundColor: 'rgba(255,255,255,0.15)', padding: 3 },
  knob: { width: 20, height: 20, borderRadius: 10, backgroundColor: '#fff' },
  h1: { color: C.txt, fontSize: 26, fontWeight: '800' },
  big: { color: C.txt, fontSize: 22, fontWeight: '800' },
  sub: { color: C.mut, fontSize: 13 },
  txt: { color: C.txt, fontSize: 14.5 },
});
