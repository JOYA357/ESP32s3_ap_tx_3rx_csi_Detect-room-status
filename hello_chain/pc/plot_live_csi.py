import socket
import json
import time
import threading
import queue
from collections import deque

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation

UDP_IP = "0.0.0.0"
UDP_PORT = 5005

# 实时窗口长度，单位：秒
WINDOW_SECONDS = 30

# 只画这三个节点
NODE_IDS = [1, 2, 3]

# CSI int8 数据通常是 imag, real, imag, real...
# 如果你发现相位很奇怪，可以把这个改成 False
CSI_FORMAT_IMAG_REAL = True

packet_queue = queue.Queue()

# 每个 node 保存时间、幅度、相位
data = {
    node_id: {
        "t": deque(),
        "amp": deque(),
        "phase": deque(),
    }
    for node_id in NODE_IDS
}


def parse_csi(csi_list):
    """
    将 int8 CSI 数组转换为复数数组。
    常见 ESP CSI 格式为 [imag0, real0, imag1, real1, ...]
    """
    if not isinstance(csi_list, list) or len(csi_list) < 2:
        return None

    arr = np.array(csi_list, dtype=np.float32)

    if len(arr) % 2 != 0:
        arr = arr[:-1]

    if len(arr) < 2:
        return None

    if CSI_FORMAT_IMAG_REAL:
        imag = arr[0::2]
        real = arr[1::2]
    else:
        real = arr[0::2]
        imag = arr[1::2]

    complex_csi = real + 1j * imag
    return complex_csi


def calc_amp_phase(csi_list):
    """
    对一包 CSI 计算一个幅度值和一个相位值。
    幅度：所有子载波幅度均值
    相位：所有子载波相位的圆均值
    """
    complex_csi = parse_csi(csi_list)

    if complex_csi is None or len(complex_csi) == 0:
        return None, None

    amp = np.abs(complex_csi)
    phase = np.angle(complex_csi)

    amp_mean = float(np.mean(amp))

    # 圆均值，避免 -pi/pi 跳变直接平均导致错误
    phase_mean = float(np.angle(np.mean(np.exp(1j * phase))))

    return amp_mean, phase_mean


def udp_receiver():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((UDP_IP, UDP_PORT))

    print(f"Listening UDP {UDP_IP}:{UDP_PORT}")
    print("Close receiver_session.py before running this script.")
    print("Waiting for CSI packets...")

    while True:
        raw, addr = sock.recvfrom(65535)

        try:
            text = raw.decode("utf-8", errors="replace").strip()
            obj = json.loads(text)
        except Exception:
            continue

        if obj.get("type") != "csi":
            continue

        node_id = obj.get("node_id")
        if node_id not in NODE_IDS:
            continue

        csi = obj.get("csi")
        amp, phase = calc_amp_phase(csi)

        if amp is None or phase is None:
            continue

        packet_queue.put({
            "node_id": node_id,
            "time": time.time(),
            "amp": amp,
            "phase": phase,
            "rssi": obj.get("rssi"),
            "source_mac": obj.get("source_mac"),
        })


def drain_queue():
    updated = 0

    while True:
        try:
            item = packet_queue.get_nowait()
        except queue.Empty:
            break

        node_id = item["node_id"]
        t = item["time"]

        data[node_id]["t"].append(t)
        data[node_id]["amp"].append(item["amp"])
        data[node_id]["phase"].append(item["phase"])

        # 只保留最近 WINDOW_SECONDS 秒
        cutoff = time.time() - WINDOW_SECONDS
        while data[node_id]["t"] and data[node_id]["t"][0] < cutoff:
            data[node_id]["t"].popleft()
            data[node_id]["amp"].popleft()
            data[node_id]["phase"].popleft()

        updated += 1

    return updated


def make_relative_time(ts):
    if not ts:
        return []
    now = time.time()
    return [x - now for x in ts]


def update_amp(frame):
    drain_queue()

    ax_amp.clear()
    ax_amp.set_title("Real-time CSI Amplitude")
    ax_amp.set_xlabel(f"Time, last {WINDOW_SECONDS}s")
    ax_amp.set_ylabel("Mean amplitude")
    ax_amp.grid(True)

    for node_id in NODE_IDS:
        ts = data[node_id]["t"]
        ys = data[node_id]["amp"]

        if len(ts) > 0:
            xs = make_relative_time(ts)
            ax_amp.plot(xs, ys, label=f"RX{node_id}")

    ax_amp.legend(loc="upper left")
    ax_amp.set_xlim(-WINDOW_SECONDS, 0)


def update_phase(frame):
    drain_queue()

    ax_phase.clear()
    ax_phase.set_title("Real-time CSI Phase")
    ax_phase.set_xlabel(f"Time, last {WINDOW_SECONDS}s")
    ax_phase.set_ylabel("Mean phase, rad")
    ax_phase.grid(True)

    for node_id in NODE_IDS:
        ts = data[node_id]["t"]
        ys = data[node_id]["phase"]

        if len(ts) > 0:
            xs = make_relative_time(ts)
            ax_phase.plot(xs, ys, label=f"RX{node_id}")

    ax_phase.legend(loc="upper left")
    ax_phase.set_xlim(-WINDOW_SECONDS, 0)
    ax_phase.set_ylim(-3.3, 3.3)


if __name__ == "__main__":
    rx_thread = threading.Thread(target=udp_receiver, daemon=True)
    rx_thread.start()

    fig_amp, ax_amp = plt.subplots()
    fig_phase, ax_phase = plt.subplots()

    ani_amp = FuncAnimation(fig_amp, update_amp, interval=300, cache_frame_data=False)
    ani_phase = FuncAnimation(fig_phase, update_phase, interval=300, cache_frame_data=False)

    plt.show()
