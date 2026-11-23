import React, { useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import { useHub } from '../context/HubContext';
import { C } from '../theme';

/** Dai trang thai ket noi broker + thong bao ngan (toast). */
export function ConnectionBar() {
  const { status, statusDetail, state } = useHub();
  const hubDown = status === 'online' && state.hub && !state.hub.online;
  if (status === 'online' && !hubDown) return null;
  const text = hubDown ? 'Broker online nhưng hub đang tắt' :
    status === 'connecting' ? 'Đang kết nối broker…' :
    status === 'reconnecting' ? 'Mất kết nối, đang tự kết nối lại…' : statusDetail || 'Mất kết nối broker';
  return (
    <View style={{ backgroundColor: (status === 'connecting' ? C.acc : C.warn) + '33', paddingVertical: 6, paddingHorizontal: 14 }}>
      <Text style={{ color: C.txt, fontSize: 13, textAlign: 'center' }}>{text}</Text>
    </View>
  );
}

export function Toast() {
  const { toast } = useHub();
  const [show, setShow] = useState(false);
  useEffect(() => {
    if (!toast) return;
    setShow(true);
    const t = setTimeout(() => setShow(false), 2600);
    return () => clearTimeout(t);
  }, [toast]);
  if (!show || !toast) return null;
  return (
    <View pointerEvents="none" style={{ position: 'absolute', bottom: 96, left: 24, right: 24, alignItems: 'center' }}>
      <View style={{ backgroundColor: toast.bad ? C.bad : '#1d2433', paddingVertical: 10, paddingHorizontal: 16, borderRadius: 14 }}>
        <Text style={{ color: '#fff', fontSize: 14 }}>{toast.text}</Text>
      </View>
    </View>
  );
}
