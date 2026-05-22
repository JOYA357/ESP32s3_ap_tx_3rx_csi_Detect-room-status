import json
import csv
import math
import statistics
import sys
from pathlib import Path
from collections import defaultdict

WINDOW_MS = 2000

def mean(xs):
    return sum(xs) / len(xs) if xs else 0.0

def std(xs):
    if len(xs) < 2:
        return 0.0
    return statistics.pstdev(xs)

def flatten_csi_values(records):
    vals = []
    for r in records:
        csi = r.get("csi", [])
        if isinstance(csi, list):
            vals.extend([float(x) for x in csi if isinstance(x, (int, float))])
    return vals

def main():
    if len(sys.argv) >= 2:
        session_dir = Path(sys.argv[1])
    else:
        sessions_root = Path("sessions")
        session_dirs = sorted([p for p in sessions_root.glob("session_*") if p.is_dir()])
        if not session_dirs:
            print("No session directory found.")
            return
        session_dir = session_dirs[-1]

    raw_csi_path = session_dir / "raw_csi.jsonl"
    features_path = session_dir / "features.csv"

    if not raw_csi_path.exists():
        print("raw_csi.jsonl not found:", raw_csi_path)
        return

    records = []
    with raw_csi_path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue

            if obj.get("type") != "csi":
                continue

            if "_pc_time_ms" not in obj:
                continue

            records.append(obj)

    if not records:
        print("No CSI records found.")
        return

    t0 = min(r["_pc_time_ms"] for r in records)

    buckets = defaultdict(list)

    for r in records:
        node_id = r.get("node_id")
        if node_id is None:
            continue
        window_id = int((r["_pc_time_ms"] - t0) // WINDOW_MS)
        buckets[(node_id, window_id)].append(r)

    fieldnames = [
        "session_id",
        "node_id",
        "window_id",
        "t_start_ms",
        "t_end_ms",
        "packet_count",
        "rssi_mean",
        "rssi_std",
        "rssi_min",
        "rssi_max",
        "csi_len_mean",
        "csi_raw_mean",
        "csi_raw_std",
        "csi_abs_mean",
        "csi_abs_std",
        "csi_energy",
        "source_mac"
    ]

    with features_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for (node_id, window_id), rs in sorted(buckets.items()):
            rssis = [float(r.get("rssi", 0)) for r in rs if isinstance(r.get("rssi"), (int, float))]
            csi_lens = [float(r.get("csi_len", 0)) for r in rs if isinstance(r.get("csi_len"), (int, float))]
            csi_vals = flatten_csi_values(rs)
            csi_abs = [abs(x) for x in csi_vals]
            csi_energy = sum(x * x for x in csi_vals) / len(csi_vals) if csi_vals else 0.0

            source_macs = [r.get("source_mac", "") for r in rs]
            source_mac = source_macs[0] if source_macs else ""

            t_start = t0 + window_id * WINDOW_MS
            t_end = t_start + WINDOW_MS

            writer.writerow({
                "session_id": rs[0].get("_session_id", session_dir.name),
                "node_id": node_id,
                "window_id": window_id,
                "t_start_ms": t_start,
                "t_end_ms": t_end,
                "packet_count": len(rs),
                "rssi_mean": mean(rssis),
                "rssi_std": std(rssis),
                "rssi_min": min(rssis) if rssis else 0.0,
                "rssi_max": max(rssis) if rssis else 0.0,
                "csi_len_mean": mean(csi_lens),
                "csi_raw_mean": mean(csi_vals),
                "csi_raw_std": std(csi_vals),
                "csi_abs_mean": mean(csi_abs),
                "csi_abs_std": std(csi_abs),
                "csi_energy": csi_energy,
                "source_mac": source_mac
            })

    print("Session:", session_dir)
    print("Input:", raw_csi_path)
    print("Output:", features_path)
    print("CSI records:", len(records))
    print("Windows:", len(buckets))

if __name__ == "__main__":
    main()
