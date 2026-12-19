"""
LIBRA-TWIN v3 — MQTT Hardware Controller (Raspberry Pi Server -> ESP32 Nodes)
=============================================================================
Menggantikan polling SPI/GPIO langsung di Raspberry Pi agar server Web/API/DB
tetap ringan & responsif, serta mudah diperluas ke banyak node ESP32 (multi-rak).

Topik MQTT (prefix default: "libra"):
  - libra/cmd               (Raspi -> semua ESP32, QoS 1)
      JSON: {"action": "search"|"verified"|"wrong_book"|"returned"|"borrowed"|"unknown"|"clear"|"test_led"|"test_buzzer", ...}
  - libra/rfid              (ESP32 -> Raspi, QoS 1)
      JSON: {"node": "esp32-rak-ab", "reader": "RAK A", "uid": "E6348005"}
  - libra/status/<node_id>  (ESP32 -> Raspi, retained + LWT)
      JSON: {"node": "esp32-rak-ab", "online": true, "ip": "...", "comps": [...], "readers": [...]}

Environment variables (opsional):
  - LIBRA_MQTT_HOST         : "127.0.0.1" (default)
  - LIBRA_MQTT_PORT         : "1883" (default)
  - LIBRA_MQTT_PREFIX       : "libra" (default)
  - LIBRA_MQTT_USER         : "" (opsional)
  - LIBRA_MQTT_PASS         : "" (opsional)
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger("libra_twin.mqtt")


class MqttHardwareManager:
    """Mengelola komunikasi MQTT antara server FastAPI (Raspi) dan node ESP32."""

    def __init__(
        self,
        on_rfid_tap: Optional[Callable[[str, str], None]] = None,
        on_node_online: Optional[Callable[[str], None]] = None,
    ):
        self.on_rfid_tap = on_rfid_tap
        self.on_node_online = on_node_online

        self.host = os.getenv("LIBRA_MQTT_HOST", "127.0.0.1").strip()
        self.port = int(os.getenv("LIBRA_MQTT_PORT", "1883"))
        self.prefix = os.getenv("LIBRA_MQTT_PREFIX", "libra").strip().strip("/") or "libra"
        self.username = os.getenv("LIBRA_MQTT_USER", "").strip()
        self.password = os.getenv("LIBRA_MQTT_PASS", "").strip()

        self.topic_cmd = f"{self.prefix}/cmd"
        self.topic_rfid = f"{self.prefix}/rfid"
        self.topic_status_sub = f"{self.prefix}/status/+"

        self._lock = threading.Lock()
        self._connected = False
        self._last_error: Optional[str] = None
        self._last_cmd: Optional[Dict[str, Any]] = None
        self._nodes: Dict[str, Dict[str, Any]] = {}
        self._client = None

    def start(self) -> None:
        try:
            import paho.mqtt.client as mqtt  # type: ignore
        except ImportError as exc:
            self._last_error = f"Modul paho-mqtt belum terinstal: {exc}"
            logger.error("[MQTT] %s", self._last_error)
            return

        client_id = f"libra-twin-server-{os.getpid()}"
        if hasattr(mqtt, "CallbackAPIVersion"):
            client = mqtt.Client(
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                client_id=client_id,
                clean_session=True,
            )
            client.on_connect = self._on_connect_v2
            client.on_disconnect = self._on_disconnect_v2
        else:
            client = mqtt.Client(client_id=client_id, clean_session=True)
            client.on_connect = self._on_connect_v1
            client.on_disconnect = self._on_disconnect_v1

        client.on_message = self._on_message
        client.reconnect_delay_set(min_delay=1, max_delay=15)

        if self.username:
            client.username_pw_set(self.username, self.password or None)

        self._client = client
        try:
            # connect_async agar FastAPI tidak pernah hang saat boot jika broker belum siap
            client.connect_async(self.host, self.port, keepalive=30)
            client.loop_start()
            logger.info("[MQTT] Menghubungkan ke broker %s:%d (prefix=%s)", self.host, self.port, self.prefix)
        except Exception as exc:
            self._last_error = str(exc)
            logger.error("[MQTT] Gagal memulai client MQTT: %s", exc)

    # --- Callback Paho MQTT (v2 & v1) ---

    def _handle_connected(self, client: Any, rc: Any) -> None:
        is_ok = (rc == 0) or (getattr(rc, "is_failure", False) is False and str(rc) in ("0", "Success"))
        with self._lock:
            self._connected = is_ok
            self._last_error = None if is_ok else f"MQTT connect gagal (rc={rc})"
        if is_ok:
            client.subscribe([(self.topic_rfid, 1), (self.topic_status_sub, 1)])
            logger.info(
                "[MQTT] Terhubung ke %s:%d | subscribe: %s, %s",
                self.host, self.port, self.topic_rfid, self.topic_status_sub,
            )
        else:
            logger.warning("[MQTT] Koneksi ditolak broker: rc=%s", rc)

    def _on_connect_v2(self, client, _userdata, _flags, reason_code, _properties=None):
        self._handle_connected(client, reason_code)

    def _on_connect_v1(self, client, _userdata, _flags, rc):
        self._handle_connected(client, rc)

    def _on_disconnect_v2(self, _client, _userdata, _flags, reason_code, _properties=None):
        with self._lock:
            self._connected = False
        logger.warning("[MQTT] Terputus dari broker (rc=%s), mencoba reconnect otomatis...", reason_code)

    def _on_disconnect_v1(self, _client, _userdata, rc):
        with self._lock:
            self._connected = False
        logger.warning("[MQTT] Terputus dari broker (rc=%s), mencoba reconnect otomatis...", rc)

    def _on_message(self, _client, _userdata, msg) -> None:
        topic = msg.topic
        raw = msg.payload.decode("utf-8", errors="ignore").strip()
        if not raw:
            return

        if topic == self.topic_rfid:
            self._handle_rfid_message(raw)
        elif topic.startswith(f"{self.prefix}/status/"):
            node_id = topic.split("/")[-1]
            self._handle_status_message(node_id, raw)

    def _handle_rfid_message(self, raw: str) -> None:
        uid = ""
        reader = "RAK A"
        node_id = None

        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                uid = str(data.get("uid", "")).strip().upper()
                reader = str(data.get("reader", "RAK A")).strip().upper()
                node_id = data.get("node")
            else:
                uid = str(data).strip().upper()
        except json.JSONDecodeError:
            # Fallback jika payload dikirim sebagai string UID mentah
            uid = raw.strip().upper()

        if not uid:
            return

        if node_id:
            with self._lock:
                node = self._nodes.setdefault(str(node_id), {"node": str(node_id), "online": True})
                node["last_seen"] = time.time()
                node["last_uid"] = uid
                node["last_reader"] = reader

        logger.info("[MQTT RFID] node=%s reader=%s uid=%s", node_id or "-", reader, uid)
        if self.on_rfid_tap is not None:
            try:
                self.on_rfid_tap(uid, reader)
            except Exception as exc:
                logger.error("[MQTT] Callback on_rfid_tap error: %s", exc)

    def _handle_status_message(self, node_id: str, raw: str) -> None:
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                data = {"online": raw.lower() in ("1", "true", "online")}
        except json.JSONDecodeError:
            data = {"online": raw.lower() in ("1", "true", "online")}

        is_online = bool(data.get("online", False))
        entry = {
            **data,
            "node": str(data.get("node") or node_id),
            "online": is_online,
            "last_seen": time.time(),
        }
        with self._lock:
            self._nodes[entry["node"]] = entry

        logger.info(
            "[MQTT NODE] %s -> %s (ip=%s)",
            entry["node"],
            "ONLINE" if is_online else "OFFLINE",
            entry.get("ip", "-"),
        )
        if is_online and self.on_node_online is not None:
            try:
                self.on_node_online(entry["node"])
            except Exception as exc:
                logger.error("[MQTT] Callback on_node_online error: %s", exc)

    # --- Publish Perintah ke ESP32 ---

    def _publish_cmd(self, payload: Dict[str, Any]) -> bool:
        data = {**payload, "ts": int(time.time() * 1000)}
        with self._lock:
            self._last_cmd = data
            client = self._client
            connected = self._connected

        if client is None:
            logger.warning("[MQTT] Client belum siap, perintah tidak terkirim: %s", data)
            return False

        try:
            info = client.publish(self.topic_cmd, json.dumps(data, separators=(",", ":")), qos=1)
            if not connected:
                logger.warning("[MQTT] Broker belum tersambung, perintah diantrekan: %s", data)
            return info.rc == 0
        except Exception as exc:
            logger.error("[MQTT] Gagal publish %s: %s", self.topic_cmd, exc)
            return False

    # --- High-Level Semantic Events (dipanggil oleh main.py) ---

    def on_search(
        self,
        comp: str,
        uid: str = "",
        title: str = "",
        rgb: Optional[list] = None,
        effect: str = "solid",
    ) -> None:
        payload: Dict[str, Any] = {
            "action": "search",
            "comp": comp.upper(),
            "uid": uid.upper(),
            "effect": effect,
            "buzzer": "locate",
        }
        if effect != "rainbow" and rgb and len(rgb) == 3:
            payload["rgb"] = [int(rgb[0]), int(rgb[1]), int(rgb[2])]
        self._publish_cmd(payload)

    def on_verified(self, comp: str, hold_ms: int = 1800) -> None:
        self._publish_cmd({
            "action": "verified",
            "comp": comp.upper(),
            "hold_ms": hold_ms,
            "buzzer": "verified",
        })

    def on_wrong_book(
        self,
        target_comp: str,
        rgb: Optional[list] = None,
        effect: str = "solid",
    ) -> None:
        payload: Dict[str, Any] = {
            "action": "wrong_book",
            "comp": target_comp.upper(),
            "effect": effect,
            "buzzer": "wrong_book",
        }
        if effect != "rainbow" and rgb and len(rgb) == 3:
            payload["rgb"] = [int(rgb[0]), int(rgb[1]), int(rgb[2])]
        self._publish_cmd(payload)

    def on_returned(self, comp: str, hold_ms: int = 1500) -> None:
        self._publish_cmd({
            "action": "returned",
            "comp": comp.upper(),
            "hold_ms": hold_ms,
            "buzzer": "ok",
        })

    def on_direct_borrow(self, comp: str, hold_ms: int = 1500) -> None:
        self._publish_cmd({
            "action": "borrowed",
            "comp": comp.upper(),
            "hold_ms": hold_ms,
            "buzzer": "ok",
        })

    def on_unknown_tag(
        self,
        reader: str,
        restore_comp: Optional[str] = None,
        rgb: Optional[list] = None,
        effect: str = "solid",
    ) -> None:
        payload: Dict[str, Any] = {
            "action": "unknown",
            "reader": reader.upper(),
            "effect": effect,
            "buzzer": "unknown",
        }
        if restore_comp:
            payload["restore_comp"] = restore_comp.upper()
        if effect != "rainbow" and rgb and len(rgb) == 3:
            payload["rgb"] = [int(rgb[0]), int(rgb[1]), int(rgb[2])]
        self._publish_cmd(payload)

    def on_clear(self, comp: Optional[str] = None) -> None:
        payload: Dict[str, Any] = {
            "action": "clear",
            "buzzer": "off",
        }
        if comp:
            payload["comp"] = comp.upper()
        self._publish_cmd(payload)

    def send_test(self, action: str = "test_led", target_node: Optional[str] = None) -> bool:
        payload: Dict[str, Any] = {"action": action}
        if target_node:
            payload["node"] = target_node
        return self._publish_cmd(payload)

    def status(self) -> Dict[str, Any]:
        with self._lock:
            nodes_copy = {k: dict(v) for k, v in self._nodes.items()}
            online_count = sum(1 for n in nodes_copy.values() if n.get("online"))
            return {
                "mode": "mqtt",
                "broker": {
                    "host": self.host,
                    "port": self.port,
                    "connected": self._connected,
                    "error": self._last_error,
                    "topics": {
                        "cmd": self.topic_cmd,
                        "rfid": self.topic_rfid,
                        "status": self.topic_status_sub,
                    },
                },
                "esp32_online_count": online_count,
                "nodes": nodes_copy,
                "last_cmd": dict(self._last_cmd) if self._last_cmd else None,
            }

    def close(self) -> None:
        if self._client is not None:
            try:
                self.on_clear()
            except Exception:
                pass
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:
                pass
            self._client = None
