import json
import sys
from pathlib import Path
from collections import Counter, defaultdict

EXPECTED_AP_MAC = "AC:A7:04:30:B6:E1"
EXPECTED_NODE_IDS = {1, 2, 3}
EXPECTED_CSI_LEN = 64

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

    raw_all = session_dir / "raw_all.jsonl"
    raw_csi = session_dir / "raw_csi.jsonl"

    if not raw_all.exists():
        print("raw_all.jsonl not found:", raw_all)
        return

    type_count = Counter()
    node_count = Counter()
    source_mac_count = Counter()
    csi_len_count = Counter()
    rssi_by_node = defaultdict(list)
    csi_first_values = defaultdict(list)

    total = 0

    with raw_all.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue

            try:
                obj = json.loads(line)
            except Exception:
                continue

            total += 1
            typ = obj.get("type", "unknown")
            type_count[typ] += 1

            if typ == "csi":
                node_id = obj.get("node_id")
                node_count[node_id] += 1

                source_mac = obj.get("source_mac")
                source_mac_count[source_mac] += 1

                csi_len = obj.get("csi_len")
                csi_len_count[csi_len] += 1

                rssi = obj.get("rssi")
                if isinstance(rssi, (int, float)):
                    rssi_by_node[node_id].append(rssi)

                csi = obj.get("csi", [])
                if isinstance(csi, list) and csi:
                    csi_first_values[node_id].append(tuple(csi[:8]))

    print("Session:", session_dir)
    print("\ntype_count:")
    for k, v in type_count.most_common():
        print(" ", k, v)

    print("\ncsi count by node_id:")
    for k, v in sorted(node_count.items()):
        print(" ", k, v)

    print("\ncsi source_mac count:")
    for k, v in source_mac_count.most_common(10):
        print(" ", k, v)

    print("\ncsi_len count:")
    for k, v in csi_len_count.most_common():
        print(" ", k, v)

    print("\nrssi by node:")
    for node_id, values in sorted(rssi_by_node.items()):
        if values:
            print(
                f"  node {node_id}: "
                f"count={len(values)} min={min(values)} max={max(values)} "
                f"mean={sum(values)/len(values):.1f}"
            )

    print("\nvalidation:")
    ok = True

    if type_count["csi"] <= 0:
        print("  FAIL: no CSI records")
        ok = False
    else:
        print("  OK: CSI records exist")

    found_nodes = set(k for k in node_count.keys() if k is not None)
    missing = EXPECTED_NODE_IDS - found_nodes
    if missing:
        print("  FAIL: missing node_id:", sorted(missing))
        ok = False
    else:
        print("  OK: node_id 1/2/3 all exist")

    bad_sources = [mac for mac in source_mac_count.keys() if mac != EXPECTED_AP_MAC]
    if bad_sources:
        print("  WARN: found non-AP source_mac:", bad_sources[:5])
    else:
        print("  OK: all CSI source_mac match AP_TX")

    if EXPECTED_CSI_LEN not in csi_len_count:
        print("  WARN: expected csi_len not found:", EXPECTED_CSI_LEN)
    else:
        print("  OK: expected csi_len found:", EXPECTED_CSI_LEN)

    for node_id, samples in sorted(csi_first_values.items()):
        unique_count = len(set(samples))
        if unique_count <= 1:
            print(f"  WARN: node {node_id} CSI first values barely change")
        else:
            print(f"  OK: node {node_id} CSI values vary, unique_first8={unique_count}")

    print("\nresult:", "PASS_BASIC" if ok else "FAIL")

if __name__ == "__main__":
    main()
