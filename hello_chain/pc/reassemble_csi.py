import json
import sys
from pathlib import Path
from collections import defaultdict, Counter

def find_latest_session():
    sessions = sorted(Path("sessions").glob("session_*"))
    if not sessions:
        raise FileNotFoundError("No session_* directory found under sessions/")
    return sessions[-1]

def main():
    if len(sys.argv) >= 2:
        session_dir = Path(sys.argv[1])
    else:
        session_dir = find_latest_session()

    raw_csi_path = session_dir / "raw_csi.jsonl"
    out_path = session_dir / "raw_csi_reassembled.jsonl"
    report_path = session_dir / "reassemble_report.json"

    if not raw_csi_path.exists():
        print("raw_csi.jsonl not found:", raw_csi_path)
        return

    groups = {}
    duplicate_frags = 0
    total_frag_packets = 0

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

            node_id = obj.get("node_id")
            seq = obj.get("seq")
            frag_id = obj.get("frag_id")
            frag_count = obj.get("frag_count")

            if node_id is None or seq is None or frag_id is None or frag_count is None:
                continue

            key = (node_id, seq)

            if key not in groups:
                groups[key] = {
                    "meta": obj,
                    "frag_count": frag_count,
                    "total_csi_len": obj.get("total_csi_len"),
                    "frags": {}
                }

            if frag_id in groups[key]["frags"]:
                duplicate_frags += 1

            groups[key]["frags"][frag_id] = obj
            total_frag_packets += 1

    complete = 0
    incomplete = 0
    complete_by_node = Counter()
    incomplete_by_node = Counter()
    frag_count_dist = Counter()

    with out_path.open("w", encoding="utf-8") as out:
        for key, g in sorted(groups.items()):
            node_id, seq = key
            expected = int(g["frag_count"])
            got_ids = sorted(g["frags"].keys())
            frag_count_dist[expected] += 1

            if len(got_ids) != expected or got_ids != list(range(expected)):
                incomplete += 1
                incomplete_by_node[node_id] += 1
                continue

            meta = g["meta"]
            csi_full = []

            # 按 frag_id 顺序拼接
            ok = True
            for fid in range(expected):
                frag = g["frags"][fid]
                csi = frag.get("csi", [])
                if not isinstance(csi, list):
                    ok = False
                    break
                csi_full.extend(csi)

            if not ok:
                incomplete += 1
                incomplete_by_node[node_id] += 1
                continue

            total_csi_len = meta.get("total_csi_len")
            if isinstance(total_csi_len, int) and total_csi_len > 0:
                csi_full = csi_full[:total_csi_len]

            record = {
                "type": "csi_reassembled",
                "node_id": node_id,
                "seq": seq,
                "timestamp_us": meta.get("timestamp_us"),
                "rx_mac": meta.get("rx_mac"),
                "source_mac": meta.get("source_mac"),
                "rssi": meta.get("rssi"),
                "channel": meta.get("channel"),
                "total_csi_len": total_csi_len,
                "csi_len": len(csi_full),
                "csi": csi_full,
                "_session_id": meta.get("_session_id"),
                "_pc_time_ms": meta.get("_pc_time_ms"),
                "_pc_iso": meta.get("_pc_iso")
            }

            out.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
            complete += 1
            complete_by_node[node_id] += 1

    report = {
        "session_dir": str(session_dir),
        "raw_csi_path": str(raw_csi_path),
        "out_path": str(out_path),
        "total_frag_packets": total_frag_packets,
        "total_sample_groups": len(groups),
        "complete_samples": complete,
        "incomplete_samples": incomplete,
        "complete_by_node": dict(complete_by_node),
        "incomplete_by_node": dict(incomplete_by_node),
        "duplicate_frags": duplicate_frags,
        "frag_count_distribution": dict(frag_count_dist)
    }

    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("Session:", session_dir)
    print("Input:", raw_csi_path)
    print("Output:", out_path)
    print("Report:", report_path)
    print("total_frag_packets:", total_frag_packets)
    print("total_sample_groups:", len(groups))
    print("complete_samples:", complete)
    print("incomplete_samples:", incomplete)
    print("complete_by_node:", dict(complete_by_node))
    print("incomplete_by_node:", dict(incomplete_by_node))
    print("duplicate_frags:", duplicate_frags)

if __name__ == "__main__":
    main()
