import socket
import json
import datetime
import time
from pathlib import Path

UDP_IP = "0.0.0.0"
UDP_PORT = 5005

# 按你的实际实验修改这里
SESSION_LABEL = "test_clean_ap_tx_csi"
AP_TX_MAC = "AC:A7:04:30:B6:E1"
EXPECTED_NODE_IDS = [1, 2, 3]
WIFI_SSID = "CSI_AP_TX"
WIFI_CHANNEL = 6
CSI_LEN_EXPECTED = 64

session_id = datetime.datetime.now().strftime("session_%Y%m%d_%H%M%S")
session_dir = Path("sessions") / session_id
session_dir.mkdir(parents=True, exist_ok=True)

raw_all_path = session_dir / "raw_all.jsonl"
raw_csi_path = session_dir / "raw_csi.jsonl"
heartbeat_path = session_dir / "heartbeat.jsonl"
metadata_path = session_dir / "metadata.json"

metadata = {
    "session_id": session_id,
    "label": SESSION_LABEL,
    "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
    "udp_ip": UDP_IP,
    "udp_port": UDP_PORT,
    "wifi_ssid": WIFI_SSID,
    "wifi_channel": WIFI_CHANNEL,
    "ap_tx_mac": AP_TX_MAC,
    "expected_node_ids": EXPECTED_NODE_IDS,
    "csi_len_expected": CSI_LEN_EXPECTED,
    "topology": "RX1/RX2/RX3 -> ESP-NOW -> AP_TX -> UDP -> PC",
    "notes": "AP_TX SoftAP + sensing anchor; RX filters AP_TX MAC; PC saves JSONL."
}

metadata_path.write_text(
    json.dumps(metadata, ensure_ascii=False, indent=2),
    encoding="utf-8"
)

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind((UDP_IP, UDP_PORT))

print(f"Listening UDP {UDP_IP}:{UDP_PORT}")
print(f"Session dir: {session_dir.resolve()}")
print(f"Saving all: {raw_all_path.name}")
print(f"Saving CSI: {raw_csi_path.name}")
print(f"Saving heartbeat: {heartbeat_path.name}")
print("Press Ctrl+C to stop.")

count_all = 0
count_csi = 0
count_heartbeat = 0
count_bad_json = 0
start_time = time.time()

with raw_all_path.open("a", encoding="utf-8") as f_all, \
     raw_csi_path.open("a", encoding="utf-8") as f_csi, \
     heartbeat_path.open("a", encoding="utf-8") as f_hb:

    try:
        while True:
            data, addr = sock.recvfrom(65535)
            pc_time = time.time()
            pc_time_ms = int(pc_time * 1000)
            pc_iso = datetime.datetime.now().isoformat(timespec="milliseconds")

            text = data.decode("utf-8", errors="replace").strip()

            try:
                obj = json.loads(text)
            except Exception:
                count_bad_json += 1
                print(f"[BAD_JSON] from {addr}: {text[:120]}")
                continue

            obj["_pc_time_ms"] = pc_time_ms
            obj["_pc_iso"] = pc_iso
            obj["_udp_from_ip"] = addr[0]
            obj["_udp_from_port"] = addr[1]
            obj["_session_id"] = session_id

            line = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))

            f_all.write(line + "\n")
            f_all.flush()
            count_all += 1

            typ = obj.get("type")

            if typ == "csi":
                f_csi.write(line + "\n")
                f_csi.flush()
                count_csi += 1
            elif typ == "heartbeat":
                f_hb.write(line + "\n")
                f_hb.flush()
                count_heartbeat += 1

            if count_all % 20 == 0:
                elapsed = max(time.time() - start_time, 1e-6)
                rate = count_all / elapsed
                print(
                    f"[{pc_iso}] all={count_all} csi={count_csi} "
                    f"heartbeat={count_heartbeat} bad_json={count_bad_json} "
                    f"rate={rate:.1f}/s"
                )

    except KeyboardInterrupt:
        print("\nStopped.")
        elapsed = max(time.time() - start_time, 1e-6)
        print(f"Session: {session_dir.resolve()}")
        print(f"Elapsed: {elapsed:.1f}s")
        print(f"all={count_all}")
        print(f"csi={count_csi}")
        print(f"heartbeat={count_heartbeat}")
        print(f"bad_json={count_bad_json}")
