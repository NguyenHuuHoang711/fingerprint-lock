#!/usr/bin/env python3
"""
Gia lap 2 ESP32 tren CUNG 1 MAY, khong can phan cung. Noi chuyen voi host bang dung giao thuc
va chu ky HMAC nhu board that:

  - "Nut khoa" ao : hoi /poll moi 0.4 giay, nhan lenh mo co chu ky -> in ra "RELAY DONG" trong 3 giay, gui /ack.
  - "Nut quet" ao : ban go lenh de gia vo quet van tay.

Chay (host phai dang chay):
    python tools/lock_simulator.py                # tuong tac
    python tools/lock_simulator.py --demo         # chay kich ban mau roi thoat
    python tools/lock_simulator.py --host http://192.168.1.20:8088

Lenh khi tuong tac:   quet 3  = van tay dung ID 3  |  quet 1 = ID khac  |  sai = van tay la  |  thoat
"""
import argparse, hashlib, hmac, json, os, sys, threading, time, urllib.error, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = json.load(open(os.environ.get("NAT_CONFIG", os.path.join(ROOT, "data", "config.json")), encoding="utf-8"))
KA, KB = CFG["reader_key"].encode(), CFG["lock_key"].encode()


def H(key, msg):
    return hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()


class Sim:
    def __init__(self, host):
        self.host = host.rstrip("/")
        self.ctr = 0                       # bat dau thap de thu co che tu bat kip bo dem
        self.last_cmd = 0
        self.door_open_until = 0.0
        self.running = True
        self.say_lock = threading.Lock()

    def say(self, text):
        with self.say_lock:
            print(text, flush=True)

    def http(self, method, path, data=None):
        req = urllib.request.Request(self.host + path,
                                     urllib.parse.urlencode(data).encode() if data is not None else None,
                                     method=method)
        try:
            with urllib.request.urlopen(req, timeout=3) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()
        except Exception as e:
            return 0, str(e)

    # ---------- nut khoa ao ----------
    def lock_loop(self):
        last_state = None
        while self.running:
            nonce = os.urandom(8).hex()
            code, body = self.http("GET", f"/poll?nonce={nonce}&sig={H(KB, 'poll|' + nonce)}")
            if code == 0 and last_state != "down":
                self.say("[KHOA]  mat ket noi host: " + body)
                last_state = "down"
            elif code == 200:
                last_state = "up"
                if body.startswith("open "):
                    _, cid, sig = body.split()
                    if not hmac.compare_digest(sig, H(KB, f"open|{nonce}|{cid}")):
                        self.say("[KHOA]  CANH BAO: lenh mo sai chu ky -> bo qua")
                    elif int(cid) > self.last_cmd:
                        self.last_cmd = int(cid)
                        self.http("POST", "/ack", {"cmd": cid, "nonce": nonce, "sig": H(KB, f"ack|{nonce}|{cid}")})
                        self.door_open_until = time.time() + 3
                        self.say(f"[KHOA]  >>> RELAY DONG (lenh #{cid}) - cua mo 3 giay <<<")
            if self.door_open_until and time.time() >= self.door_open_until:
                self.door_open_until = 0
                self.say("[KHOA]  relay nha - cua khoa lai")
            time.sleep(0.4)

    # ---------- nut quet ao ----------
    def scan(self, ok, fid, conf, retry=True):
        self.ctr += 1
        msg = f"scan|{1 if ok else 0}|{fid}|{conf}|{self.ctr}"
        code, body = self.http("POST", "/scan", {"ok": 1 if ok else 0, "id": fid, "conf": conf,
                                                 "ctr": self.ctr, "sig": H(KA, msg)})
        if code == 409 and retry and body.startswith("replay "):
            self.say(f"[QUET]  host bao bo dem la {body.split()[1]} -> tu bat kip, gui lai")
            self.ctr = int(body.split()[1])
            return self.scan(ok, fid, conf, False)
        return code, body

    def do_scan(self, ok, fid, conf):
        what = f"van tay ID {fid} (tin cay {conf})" if ok else "van tay la"
        code, body = self.scan(ok, fid, conf)
        if code == 200 and body == "queued":
            self.say(f"[QUET]  {what} -> host DONG Y, da ra lenh mo")
        elif code == 200 and body == "denied":
            self.say(f"[QUET]  {what} -> host TU CHOI")
        else:
            self.say(f"[QUET]  {what} -> loi {code} {body}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=f"http://127.0.0.1:{CFG.get('port', 8088)}")
    ap.add_argument("--demo", action="store_true")
    a = ap.parse_args()

    sim = Sim(a.host)
    threading.Thread(target=sim.lock_loop, daemon=True).start()
    print(f"Gia lap 2 ESP32 -> host {a.host}")
    time.sleep(1.0)

    if a.demo:
        for ok, fid, conf, wait in [(True, 3, 88, 4.5), (False, 0, 0, 1), (False, 0, 0, 1), (True, 1, 75, 1.5)]:
            sim.do_scan(ok, fid, conf)
            time.sleep(wait)
        sim.running = False
        return

    print("Go:  quet 3  |  quet 1  |  sai  |  thoat")
    try:
        for line in sys.stdin:
            cmd = line.strip().lower().split()
            if not cmd:
                continue
            if cmd[0] in ("thoat", "exit", "q"):
                break
            if cmd[0] == "sai":
                sim.do_scan(False, 0, 0)
            elif cmd[0] == "quet" and len(cmd) > 1 and cmd[1].isdigit():
                sim.do_scan(True, int(cmd[1]), 85)
            else:
                print("Lenh: quet <id> | sai | thoat")
    except KeyboardInterrupt:
        pass
    sim.running = False


if __name__ == "__main__":
    main()
