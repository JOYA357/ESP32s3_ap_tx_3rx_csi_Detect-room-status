import csv
import json
from pathlib import Path
from collections import defaultdict

from dataset_common import DATASET_ROOT, EXPECTED_NODE_IDS, mean


def main():
    sessions_dir = DATASET_ROOT / "sessions"
    features_dir = DATASET_ROOT / "features"
    summary_csv = DATASET_ROOT / "dataset_summary.csv"
    summary_json = DATASET_ROOT / "dataset_summary.json"

    metadata_paths = sorted(sessions_dir.glob("*.json"))
    if not metadata_paths:
        print("No dataset sessions found under dataset/sessions/")
        return

    by_label = defaultdict(lambda: {
        "label": "",
        "session_count": 0,
        "total_duration": 0.0,
        "sample_count": 0,
        "node_1_samples": 0,
        "node_2_samples": 0,
        "node_3_samples": 0,
        "missing_rx_sessions": 0,
        "complete_rates": [],
        "pass_sessions": 0,
        "warn_sessions": 0,
        "fail_sessions": 0,
    })

    sessions = []
    for path in metadata_paths:
        metadata = json.loads(path.read_text(encoding="utf-8"))
        label = metadata.get("label", "unknown")
        row = by_label[label]
        row["label"] = label
        row["session_count"] += 1
        row["total_duration"] += float(metadata.get("duration") or 0.0)
        row["sample_count"] += int(metadata.get("complete_samples") or 0)

        node_counts = metadata.get("fixed_node_count") or metadata.get("node_packet_count") or {}
        missing = False
        for node_id in EXPECTED_NODE_IDS:
            count = int(node_counts.get(str(node_id), node_counts.get(node_id, 0)) or 0)
            row[f"node_{node_id}_samples"] += count
            if count == 0:
                missing = True
        if missing:
            row["missing_rx_sessions"] += 1

        row["complete_rates"].append(float(metadata.get("complete_rate") or 0.0))
        status = metadata.get("quality_status", "UNKNOWN")
        if status == "PASS":
            row["pass_sessions"] += 1
        elif status == "WARN":
            row["warn_sessions"] += 1
        elif status == "FAIL":
            row["fail_sessions"] += 1

        sessions.append({
            "session_id": metadata.get("session_id"),
            "label": label,
            "duration": metadata.get("duration"),
            "complete_samples": metadata.get("complete_samples"),
            "complete_rate": metadata.get("complete_rate"),
            "quality_status": status,
            "missing_rx": missing,
        })

    fieldnames = [
        "label",
        "session_count",
        "total_duration",
        "sample_count",
        "node_1_samples",
        "node_2_samples",
        "node_3_samples",
        "missing_rx_sessions",
        "complete_rate_mean",
        "pass_sessions",
        "warn_sessions",
        "fail_sessions",
    ]

    rows = []
    for label, data in sorted(by_label.items()):
        row = {key: data.get(key) for key in fieldnames if key != "complete_rate_mean"}
        row["complete_rate_mean"] = mean(data["complete_rates"])
        rows.append(row)

    summary_csv.parent.mkdir(parents=True, exist_ok=True)
    with summary_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    summary = {
        "session_count": len(sessions),
        "labels": rows,
        "sessions": sessions,
        "outputs": {
            "dataset_summary_csv": str(summary_csv),
            "dataset_summary_json": str(summary_json),
            "all_features_csv": str(features_dir / "all_features.csv"),
        },
    }
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print("label, sessions, duration_s, samples, node1, node2, node3, missing_rx, complete_rate_mean, PASS/WARN/FAIL")
    for row in rows:
        print(
            f"{row['label']}, {row['session_count']}, {row['total_duration']:.1f}, "
            f"{row['sample_count']}, {row['node_1_samples']}, {row['node_2_samples']}, "
            f"{row['node_3_samples']}, {row['missing_rx_sessions']}, "
            f"{row['complete_rate_mean']:.2%}, "
            f"{row['pass_sessions']}/{row['warn_sessions']}/{row['fail_sessions']}"
        )
    print(f"Saved: {summary_csv}")
    print(f"Saved: {summary_json}")


if __name__ == "__main__":
    main()
