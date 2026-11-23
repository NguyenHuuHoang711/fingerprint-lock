// Trang thai chung cua app: phien dang nhap, ket noi broker, du lieu hub, gui lenh.
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { login as apiLogin } from '../services/api';
import { HubClient } from '../services/hubClient';
import { clearSession, loadSession, saveSession } from '../services/storage';
import { ActionResult, ConnStatus, HubEvent, HubState, Session } from '../types';

type Toast = { text: string; bad?: boolean; at: number } | null;

type Ctx = {
  ready: boolean;
  session: Session | null;
  status: ConnStatus;
  statusDetail?: string;
  state: HubState;
  events: HubEvent[];
  toast: Toast;
  busy: string | null;
  login: (hub: string, user: string, pw: string) => Promise<void>;
  logout: () => Promise<void>;
  run: (action: string, args?: Record<string, unknown>, okText?: string) => Promise<ActionResult>;
  can: (action: string) => boolean;
  notify: (text: string, bad?: boolean) => void;
};

const HubCtx = createContext<Ctx | null>(null);

export function HubProvider({ children }: { children: React.ReactNode }) {
  const [ready, setReady] = useState(false);
  const [session, setSession] = useState<Session | null>(null);
  const [status, setStatus] = useState<ConnStatus>('offline');
  const [statusDetail, setDetail] = useState<string>();
  const [state, setState] = useState<HubState>({});
  const [events, setEvents] = useState<HubEvent[]>([]);
  const [toast, setToast] = useState<Toast>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const client = useRef<HubClient | null>(null);

  const notify = useCallback((text: string, bad = false) => setToast({ text, bad, at: Date.now() }), []);

  // mo phien -> noi broker
  useEffect(() => {
    client.current?.end();
    client.current = null;
    setState({});
    setEvents([]);
    if (!session) return;
    const hc = new HubClient(session.mqtt, {
      onStatus: (s, d) => {
        setStatus(s);
        setDetail(d);
      },
      onState: (key, value) => {
        setState((prev) => ({ ...prev, [key]: value }));
        if (key === 'history') setEvents((value?.events || []).slice().reverse());
      },
      onEvent: (e) => setEvents((prev) => (prev.some((x) => x.ts === e.ts) ? prev : [e, ...prev].slice(0, 200))),
    });
    client.current = hc;
    hc.connect();
    return () => hc.end();
  }, [session]);

  useEffect(() => {
    loadSession().then((s) => {
      setSession(s);
      setReady(true);
    });
  }, []);

  const login = useCallback(async (hub: string, user: string, pw: string) => {
    const s = await apiLogin(hub, user, pw);
    await saveSession(s);
    setSession(s);
  }, []);

  const logout = useCallback(async () => {
    await clearSession();
    setSession(null);
  }, []);

  const can = useCallback((a: string) => !!session?.actions.includes(a), [session]);

  const run = useCallback(async (action: string, args: Record<string, unknown> = {}, okText?: string) => {
    if (!client.current) return { ok: false, error: 'Chưa đăng nhập' };
    setBusy(action);
    const r = await client.current.request(action, args);
    setBusy(null);
    if (!r.ok) notify(r.error || 'Không thực hiện được', true);
    else if (okText) notify(okText);
    return r;
  }, [notify]);

  const v = useMemo(() => ({ ready, session, status, statusDetail, state, events, toast, busy, login, logout, run, can, notify }),
    [ready, session, status, statusDetail, state, events, toast, busy, login, logout, run, can, notify]);
  return <HubCtx.Provider value={v}>{children}</HubCtx.Provider>;
}

export function useHub(): Ctx {
  const c = useContext(HubCtx);
  if (!c) throw new Error('useHub phai nam trong HubProvider');
  return c;
}
