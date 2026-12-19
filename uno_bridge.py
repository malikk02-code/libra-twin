import glob
import json
import re
import time
import urllib.parse
import urllib.request
import serial

API_BASE = "http://127.0.0.1:8000"

def post_api(path: str):
    try:
        req = urllib.request.Request(f"{API_BASE}{path}", method="POST")
        with urllib.request.urlopen(req, timeout=2) as resp:
            return resp.read().decode()
    except Exception as e:
        print(f"[API ERROR] {path} -> {e}")
        return None

def connect_arduino():
    while True:
        ports = sorted(glob.glob("/dev/ttyACM*") + glob.glob("/dev/ttyUSB*"))
        if ports:
            try:
                ser = serial.Serial(ports[0], 115200, timeout=0.2)
                time.sleep(2)
                print(f"[BRIDGE] Terhubung ke Arduino Uno di {ports[0]}")
                return ser
            except Exception as e:
                print(f"[BRIDGE] Gagal buka {ports[0]}: {e}")
        else:
            print("[BRIDGE] Menunggu kabel USB Arduino Uno dicolok...")
        time.sleep(2)

def main():
    ser = connect_arduino()
    last_active_uid = None

    while True:
        try:
            while ser.in_waiting > 0:
                line = ser.readline().decode("utf-8", errors="ignore").strip()
                if line:
                    print(f"[ARDUINO] {line}")
                    m = re.search(r"\[(TERSEDIA|DIPINJAM) - (RAK [AB])\].*UID:\s*([0-9A-F]+)", line)
                    if m:
                        status, rak, uid = m.group(1), m.group(2), m.group(3)
                        q_rak = urllib.parse.quote(rak)
                        post_api(f"/api/rfid-event/{uid}?reader={q_rak}&status={status}")

            with urllib.request.urlopen(f"{API_BASE}/api/state", timeout=1) as resp:
                state = json.loads(resp.read().decode())
                active_id = state.get("active_book_id")
                if active_id is not None:
                    target = next((b for b in state["books"] if b["id"] == active_id), None)
                    if target and target["uid"] != last_active_uid:
                        last_active_uid = target["uid"]
                        ser.write(f"CARI {last_active_uid}\n".encode())
                        print(f"[WEB -> ARDUINO] CARI {last_active_uid}")
                elif last_active_uid is not None:
                    last_active_uid = None
                    ser.write(b"BATAL\n")
                    print("[WEB -> ARDUINO] BATAL")

        except (serial.SerialException, OSError):
            print("[BRIDGE] Koneksi USB Arduino terputus, menyambung ulang...")
            try:
                ser.close()
            except Exception:
                pass
            ser = connect_arduino()
            last_active_uid = None
        except Exception:
            pass

        time.sleep(0.15)

if __name__ == "__main__":
    main()
