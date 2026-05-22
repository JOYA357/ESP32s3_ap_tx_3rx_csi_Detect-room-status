import socket
import datetime
from pathlib import Path

UDP_IP = "0.0.0.0"
UDP_PORT = 5005

out_dir = Path("data")
out_dir.mkdir(exist_ok=True)

out_file = out_dir / "raw_test.jsonl"

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind((UDP_IP, UDP_PORT))

print(f"Listening UDP {UDP_IP}:{UDP_PORT}")
print(f"Saving to {out_file.resolve()}")
print("Make sure your PC is connected to WiFi SSID: CSI_AP_TX")
print("Press Ctrl+C to stop.")

with out_file.open("a", encoding="utf-8") as f:
    while True:
        data, addr = sock.recvfrom(65535)
        text = data.decode("utf-8", errors="replace").strip()

        now = datetime.datetime.now().isoformat(timespec="milliseconds")
        print(f"[{now}] from {addr}: {text}")

        f.write(text + "\n")
        f.flush()
