import json
import sys
from pathlib import Path
from collections import Counter

FIXED_LEN = 128

def latest_session():
    sessions = sorted(Path("sessions").glob("session_*"))
    if not sessions:
        raise FileNotFoundError("No session_* directory found")
    return sessions[-1]

def main():
    if len(sys.argv) >= 2:
        session_dir = Path(sys.argv[1])
    else:
        session_dir = latest_session()

    in_path = session_dir / "raw_csi_reassembled.jsonl"
    out_path = session_dir / f"raw_csi_fixed{FIXED_LEN}.jsonl"
    report_path = session_dir / f"fixed{FIXED_LEN}_report.json"

    if not in_path.exists():
        print("Input not found:", in_path)
        return

    count = 0
    original_len_count = Counter()
    node_count = Counter()

    with in_path.open("r", encoding="utf-8", errors="ignore") as f, \
         out_path.open("w", encoding="utf-8") as out:

        for line in f:
            line = line.strip()
            if not line:
                continue

            obj = json.loads(line)

            csi = obj.get("csi", [])
            if not isinstance(csi, list):
                continue

            original_len = len(csi)
            original_len_count[original_len] += 1

            if len(csi) >= FIXED_LEN:
                csi_fixed = csi[:FIXED_LEN]
            else:
                csi_fixed = csi + [0] * (FIXED_LEN - len(csi))

            obj["type"] = "csi_fixed"
            obj["csi_original_len"] = original_len
            obj["csi_len"] = FIXED_LEN
            obj["csi"] = csi_fixed

            out.write(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n")

            count += 1
            node_count[obj.get("node_id")] += 1

    report = {
        "session_dir": str(session_dir),
        "input": str(in_path),
        "output": str(out_path),
        "fixed_len": FIXED_LEN,
        "count": count,
        "original_len_count": dict(original_len_count),
        "node_count": dict(node_count)
    }

    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("Session:", session_dir)
    print("Input:", in_path)
    print("Output:", out_path)
    print("Report:", report_path)
    print("count:", count)
    print("original_len_count:", dict(original_len_count))
    print("node_count:", dict(node_count))

if __name__ == "__main__":
    main()
