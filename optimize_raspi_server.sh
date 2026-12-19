#!/usr/bin/env bash
set -euo pipefail

echo "=== [1/4] Mematikan libra-bridge.service (jika ada) ==="
systemctl disable --now libra-bridge.service 2>/dev/null || true

echo "=== [2/4] Mematikan WiFi Power-Saving agar tidak putus saat idle ==="
mkdir -p /etc/NetworkManager/conf.d
cat <<'EOF' > /etc/NetworkManager/conf.d/99-disable-wifi-powersave.conf
[connection]
wifi.powersave = 2
EOF
iw dev wlan0 set power_save off 2>/dev/null || true

echo "=== [3/4] Mengubah default boot ke mode CLI (multi-user.target) ==="
systemctl set-default multi-user.target

echo "=== [4/4] Mengaktifkan Tailscale Funnel (HTTPS publik -> port 8000) ==="
tailscale funnel --bg 8000 || true

echo ""
echo "=== Status Tailscale Funnel ==="
tailscale funnel status || true
echo ""
echo "Selesai! Jalankan 'sudo reboot' untuk mulai masuk ke mode CLI."
