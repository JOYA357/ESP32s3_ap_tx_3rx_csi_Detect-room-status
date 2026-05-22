import argparse
import json
from pathlib import Path

from dataset_common import DATASET_ROOT, quality_from_paths, load_metadata, save_metadata


def latest_metadata():
    sessions_dir = DATASET_ROOT / "sessions"
    metas = sorted(sessions_dir.glob("*.json"))
    if not metas:
        raise FileNotFoundError("No dataset session metadata found under dataset/sessions/")
    return metas[-1]


def resolve_metadata(path_arg, latest=False):
    if latest:
        return latest_metadata()
    if not path_arg:
        return latest_metadata()

    path = Path(path_arg)
    if path.is_dir():
        candidates = sorted(path.glob("*.json"))
        if not candidates:
            raise FileNotFoundError(f"No metadata JSON found in {path}")
        return candidates[-1]
    return path


def main():
    parser = argparse.ArgumentParser(description="Check a stage 6 dataset session.")
    parser.add_argument("path", nargs="?", help="Metadata JSON path or a directory containing metadata.")
    parser.add_argument("--latest", action="store_true", help="Check the latest dataset/sessions/*.json.")
    parser.add_argument("--write-status", action="store_true", help="Write quality_status back to metadata.")
    args = parser.parse_args()

    try:
        metadata_path = resolve_metadata(args.path, latest=args.latest)
    except FileNotFoundError as exc:
        print(str(exc))
        return
    metadata = load_metadata(metadata_path)
    output_files = metadata.get("output_files", {})

    raw_csi_path = Path(output_files.get("raw_csi_jsonl", ""))
    reassembled_path = Path(output_files.get("reassembled_jsonl", ""))
    fixed_path = Path(output_files.get("fixed128_jsonl", ""))

    quality = quality_from_paths(raw_csi_path, reassembled_path, fixed_path, metadata=metadata)

    print(f"Session metadata: {metadata_path}")
    print(f"Session ID: {metadata.get('session_id')}")
    print(f"Label: {metadata.get('label')}")
    print(f"Status: {quality['quality_status']}")
    print(f"Raw CSI packets: {quality['raw_packet_count']}")
    print(f"Node packet count: {quality['node_packet_count']}")
    print(f"Fixed node count: {quality['fixed_node_count']}")
    print(f"Source MAC count: {quality['source_mac_count']}")
    print(f"Complete samples: {quality['complete_samples']}")
    print(f"Incomplete samples: {quality['incomplete_samples']}")
    print(f"Complete rate: {quality['complete_rate']:.2%}")
    print(f"CSI len distribution: {quality['csi_len_distribution']}")
    print(f"CSI original len distribution: {quality['csi_original_len_distribution']}")
    print(f"RSSI min/max/mean: {quality['rssi_min']} / {quality['rssi_max']} / {quality['rssi_mean']}")
    print(f"bad_json: {quality['bad_json']}")
    print(f"all_zero_csi_count: {quality['all_zero_csi_count']}")

    if quality["fail_reasons"]:
        print("FAIL reasons:")
        for reason in quality["fail_reasons"]:
            print(f"  - {reason}")
    if quality["warnings"]:
        print("WARN reasons:")
        for warning in quality["warnings"]:
            print(f"  - {warning}")

    if args.write_status:
        metadata.update(quality)
        save_metadata(metadata_path, metadata)
        print("Metadata updated with latest quality status.")

    print("")
    print(quality["quality_status"])


if __name__ == "__main__":
    main()
