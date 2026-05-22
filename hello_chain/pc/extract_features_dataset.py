import argparse
import csv
import json
from pathlib import Path

from dataset_common import DATASET_ROOT, FEATURE_FIELDS, extract_features_from_fixed


def main():
    parser = argparse.ArgumentParser(description="Extract window features for all stage 6 fixed128 sessions.")
    parser.add_argument("--window-ms", type=int, default=2000, help="Window size in milliseconds.")
    args = parser.parse_args()

    if args.window_ms <= 0:
        raise SystemExit("--window-ms must be > 0")

    sessions_dir = DATASET_ROOT / "sessions"
    features_dir = DATASET_ROOT / "features"
    all_features_path = features_dir / "all_features.csv"
    features_dir.mkdir(parents=True, exist_ok=True)

    metadata_paths = sorted(sessions_dir.glob("*.json"))
    if not metadata_paths:
        print("No dataset sessions found under dataset/sessions/")
        return

    all_rows = []
    reports = []
    for metadata_path in metadata_paths:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        session_id = metadata.get("session_id")
        label = metadata.get("label")
        output_files = metadata.get("output_files", {})
        fixed_path = Path(output_files.get("fixed128_jsonl", ""))
        session_features_path = features_dir / f"{session_id}_features.csv"

        if not fixed_path.exists():
            print(f"Skipping {session_id}: fixed128 file missing: {fixed_path}")
            continue

        report = extract_features_from_fixed(
            fixed_path,
            session_features_path,
            session_id=session_id,
            label=label,
            window_ms=args.window_ms,
        )
        reports.append({"session_id": session_id, **report})

        with session_features_path.open("r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            all_rows.extend(reader)

    with all_features_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FEATURE_FIELDS)
        writer.writeheader()
        writer.writerows(all_rows)

    report_path = features_dir / "feature_extraction_report.json"
    report_path.write_text(json.dumps({
        "window_ms": args.window_ms,
        "session_count": len(reports),
        "feature_rows": len(all_rows),
        "all_features_csv": str(all_features_path),
        "sessions": reports,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Sessions processed: {len(reports)}")
    print(f"Feature rows: {len(all_rows)}")
    print(f"Saved: {all_features_path}")
    print(f"Saved: {report_path}")


if __name__ == "__main__":
    main()
