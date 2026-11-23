#!/usr/bin/env bash
# Chay broker Mosquitto trong container podman (hoac docker): cong 1883 (MQTT), 8883 (TLS), 9001 (WebSocket).
# Lan dau: tao mat khau thiet bi, passwd/acl tu tai khoan hub, chung chi TLS tu ky.
set -eo pipefail
cd "$(dirname "$0")/.."
ENGINE=${ENGINE:-$(command -v podman || command -v docker)}
NAME=${NAT_MQTT_CONTAINER:-nat-mosquitto}
DATA=${NAT_DATA_DIR:-$PWD/data}
D=$DATA/mqtt
P_MQTT=${SWG_MQTT_PORT:-1883}; P_TLS=${NAT_MQTT_TLS_PORT:-8883}; P_WS=${NAT_MQTT_WS_PORT:-9001}
B=$D/broker
mkdir -p $D/store $B/certs
PY=.venv/bin/python; [ -x $PY ] || PY=python3
[ -f $B/passwd ] || $PY -m lock.mqtt_accounts   # sau do hub tu dong bo tai khoan

if [ ! -f $B/certs/server.crt ]; then
  echo "Tao chung chi TLS tu ky (CA rieng cua nha)..."
  IP=$(hostname -I | awk '{print $1}')
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=Nha An Toan CA" \
    -keyout $D/ca.key -out $B/certs/ca.crt 2>/dev/null
  openssl req -newkey rsa:2048 -nodes -subj "/CN=nha-an-toan" \
    -keyout $B/certs/server.key -out $D/server.csr 2>/dev/null
  printf "subjectAltName=DNS:localhost,DNS:nha-an-toan,IP:127.0.0.1,IP:%s\n" "$IP" > $D/san.ext
  openssl x509 -req -in $D/server.csr -CA $B/certs/ca.crt -CAkey $D/ca.key -CAcreateserial -CAserial $D/ca.srl \
    -days 3650 -extfile $D/san.ext -out $B/certs/server.crt 2>/dev/null
  chmod 600 $D/ca.key $B/certs/server.key
fi

echo "Dung anh broker (broker/Containerfile)..."
$ENGINE build -q -t nat-mosquitto:2 -f broker/Containerfile broker >/dev/null
$ENGINE rm -f -t 3 $NAME >/dev/null 2>&1 || true
USERFLAGS=""
case "$ENGINE" in *podman) USERFLAGS="--userns=keep-id --user $(id -u):$(id -g)";; esac
$ENGINE run -d --name $NAME --restart=always $USERFLAGS \
  -p $P_MQTT:1883 -p $P_TLS:8883 -p $P_WS:9001 \
  -v "$B:/etc/mosquitto/conf.d:ro" -v "$D/store:/var/lib/mosquitto" \
  nat-mosquitto:2 >/dev/null
sleep 1
$ENGINE logs --tail 5 $NAME
echo "Broker chay: MQTT :$P_MQTT, TLS :$P_TLS, WebSocket :$P_WS (container $NAME)"
