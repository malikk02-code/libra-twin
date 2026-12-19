#!/usr/bin/env bash
set -euo pipefail

echo "=== [1/4] Menonaktifkan service lama libra-bridge.service (jika ada) ==="
if systemctl list-unit-files | grep -q "^libra-bridge.service"; then
  systemctl disable --now libra-bridge.service || true
  echo "  -> libra-bridge.service dimatikan."
else
  echo "  -> libra-bridge.service tidak ditemukan, skip."
fi

echo "=== [2/4] Install Mosquitto MQTT Broker & client ==="
apt-get update -y
apt-get install -y mosquitto mosquitto-clients

echo "=== [3/4] Konfigurasi Mosquitto agar menerima koneksi ESP32 di port 1883 ==="
cat <<'EOF' > /etc/mosquitto/conf.d/libra-twin.conf
# LIBRA-TWIN v3 — MQTT Broker untuk komunikasi Raspberry Pi <-> ESP32
listener 1883 0.0.0.0
allow_anonymous true
EOF

systemctl enable mosquitto
systemctl restart mosquitto

echo "=== [4/4] Update & restart libra-twin.service (mode MQTT) ==="
cat <<'EOF' > /etc/systemd/system/libra-twin.service
[Unit]
Description=LIBRA-TWIN v3 Library Server (FastAPI + MQTT)
After=network.target mosquitto.service
Wants=mosquitto.service

[Service]
User=kaii
WorkingDirectory=/home/kaii/libra-twin
Environment="LIBRA_HW_MODE=mqtt"
Environment="LIBRA_MQTT_HOST=127.0.0.1"
Environment="LIBRA_MQTT_PORT=1883"
ExecStart=/home/kaii/libra-twin/venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable libra-twin.service
systemctl restart libra-twin.service

sleep 2
echo "=== Status Layanan ==="
systemctl is-active mosquitto libra-twin.service || true
echo ""
echo "Cek API hardware:"
curl -s http://127.0.0.1:8000/api/hardware || true
echo ""
echo "=== SELESAI ==="
