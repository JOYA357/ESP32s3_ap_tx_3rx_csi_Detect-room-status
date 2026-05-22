import argparse
import json
import socket
import time
import datetime
from collections import Counter

from dataset_common import (
    ALLOWED_LABELS,
    AP_TX_MAC,
    EXPECTED_NODE_IDS,
    FIXED_LEN,
    UDP_IP,
    UDP_PORT,
    WIFI_CHANNEL,
    ensure_dataset_dirs,
    extract_features_from_fixed,
    iso_now,
    make_fixed_csi,
    make_session_id,
    quality_from_paths,
    reassemble_raw_csi,
    rel,
    save_metadata,
)


def parse_args():
    parser = argparse.ArgumentParser(description="Record real UDP CSI/RSSI data into the stage 6 dataset.")
    parser.add_argument("--label", required=True, choices=ALLOWED_LABELS)
    parser.add_argument("--duration", type=int, default=120, help="Formal recording duration in seconds.")
    parser.add_argument("--prep-seconds", type=int, default=10, help="Countdown seconds before saving formal data.")
    parser.add_argument("--notes", default="", help="Optional session notes.")
    parser.add_argument("--session-name", default=None, help="Optional custom session id/name.")
    return parser.parse_args()


def decode_packet(data, addr, session_id):
    pc_time = time.time()
    obj = json.loads(data.decode("utf-8", errors="replace").strip())
    obj["_pc_time_ms"] = int(pc_time * 1000)
    obj["_pc_iso"] = datetime.datetime.now().isoformat(timespec="milliseconds")
    obj["_udp_from_ip"] = addr[0]
    obj["_udp_from_port"] = addr[1]
    obj["_session_id"] = session_id
    return obj


def countdown(sock, prep_seconds, session_id):
    if prep_seconds <= 0:
        return {"prep_packets": 0, "prep_csi": 0, "prep_bad_json": 0}

    print("")
    print(f"Prep countdown: {prep_seconds}s. Packets received now are not saved.")
    end_time = time.time() + prep_seconds
    last_second = None
    prep_packets = 0
    prep_csi = 0
    prep_bad_json = 0

    while time.time() < end_time:
        remain = max(0, int(end_time - time.time()) + 1)
        if remain != last_second:
            print(f"Starting in {remain}s ...")
            last_second = remain

        try:
            data, addr = sock.recvfrom(65535)
        except socket.timeout:
            continue

        try:
            obj = decode_packet(data, addr, session_id)
        except Exception:
            prep_bad_json += 1
            continue

        prep_packets += 1
        if obj.get("type") == "csi":
            prep_csi += 1

    print("Recording starts now.")
    return {"prep_packets": prep_packets, "prep_csi": prep_csi, "prep_bad_json": prep_bad_json}


def main():
    args = parse_args()
    if args.duration <= 0:
        raise SystemExit("--duration must be > 0")
    if args.prep_seconds < 0:
        raise SystemExit("--prep-seconds must be >= 0")

    dirs = ensure_dataset_dirs()
    session_id = make_session_id(args.label, args.session_name)

    raw_all_path = dirs["raw"] / f"{session_id}_raw_all.jsonl"
    raw_csi_path = dirs["raw"] / f"{session_id}_raw_csi.jsonl"
    heartbeat_path = dirs["raw"] / f"{session_id}_heartbeat.jsonl"
    reassembled_path = dirs["reassembled"] / f"{session_id}_raw_csi_reassembled.jsonl"
    reassemble_report_path = dirs["reassembled"] / f"{session_id}_reassemble_report.json"
    fixed_path = dirs["fixed128"] / f"{session_id}_raw_csi_fixed128.jsonl"
    fixed_report_path = dirs["fixed128"] / f"{session_id}_fixed128_report.json"
    features_path = dirs["features"] / f"{session_id}_features.csv"
    metadata_path = dirs["sessions"] / f"{session_id}.json"

    output_files = {
        "raw_all_jsonl": rel(raw_all_path),
        "raw_csi_jsonl": rel(raw_csi_path),
        "heartbeat_jsonl": rel(heartbeat_path),
        "reassembled_jsonl": rel(reassembled_path),
        "reassemble_report_json": rel(reassemble_report_path),
        "fixed128_jsonl": rel(fixed_path),
        "fixed128_report_json": rel(fixed_report_path),
        "features_csv": rel(features_path),
        "metadata_json": rel(metadata_path),
    }

    print("Stage 6 dataset recording")
    print(f"  session_id: {session_id}")
    print(f"  label: {args.label}")
    print(f"  duration: {args.duration}s")
    print(f"  prep_seconds: {args.prep_seconds}s")
    print(f"  UDP: {UDP_IP}:{UDP_PORT}")
    print(f"  AP_TX MAC/source_mac: {AP_TX_MAC}")
    print(f"  channel: {WIFI_CHANNEL}")
    print(f"  expected nodes: {EXPECTED_NODE_IDS}")
    print(f"  output metadata: {metadata_path}")
    print("No simulated data is generated. Without real UDP packets this tool only waits.")

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((UDP_IP, UDP_PORT))
    sock.settimeout(0.2)

    prep_stats = countdown(sock, args.prep_seconds, session_id)

    count_all = 0
    count_csi = 0
    count_heartbeat = 0
    count_bad_json = 0
    node_packet_count = Counter()
    source_mac_count = Counter()
    csi_len_count = Counter()
    start_time = time.time()
    start_iso = iso_now()
    next_status_time = start_time + 5
    interrupted = False

    with raw_all_path.open("w", encoding="utf-8") as f_all, \
            raw_csi_path.open("w", encoding="utf-8") as f_csi, \
            heartbeat_path.open("w", encoding="utf-8") as f_heartbeat:
        try:
            while True:
                now = time.time()
                elapsed = now - start_time
                if elapsed >= args.duration:
                    break

                try:
                    data, addr = sock.recvfrom(65535)
                except socket.timeout:
                    if time.time() >= next_status_time:
                        remaining = max(0, args.duration - (time.time() - start_time))
                        if count_all == 0:
                            print(f"waiting for real packets ... remaining={remaining:.0f}s")
                        else:
                            rate = count_all / max(time.time() - start_time, 1e-6)
                            print(
                                f"recording ... all={count_all} csi={count_csi} "
                                f"heartbeat={count_heartbeat} bad_json={count_bad_json} "
                                f"rate={rate:.1f}/s remaining={remaining:.0f}s"
                            )
                        next_status_time = time.time() + 5
                    continue

                try:
                    obj = decode_packet(data, addr, session_id)
                except Exception:
                    count_bad_json += 1
                    continue

                line = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
                f_all.write(line + "\n")
                count_all += 1

                typ = obj.get("type")
                if typ == "csi":
                    f_csi.write(line + "\n")
                    count_csi += 1
                    node_packet_count[obj.get("node_id")] += 1
                    source_mac_count[obj.get("source_mac")] += 1
                    csi_len_count[obj.get("csi_len")] += 1
                elif typ == "heartbeat":
                    f_heartbeat.write(line + "\n")
                    count_heartbeat += 1

                if count_all % 50 == 0:
                    f_all.flush()
                    f_csi.flush()
                    f_heartbeat.flush()

        except KeyboardInterrupt:
            interrupted = True
            print("")
            print("Ctrl+C received. Stopping gracefully and processing collected real packets.")

    end_iso = iso_now()
    actual_duration = max(time.time() - start_time, 0.0)
    sock.close()

    print("Post-processing session ...")
    reassemble_report = reassemble_raw_csi(raw_csi_path, reassembled_path, reassemble_report_path)
    fixed_report = make_fixed_csi(reassembled_path, fixed_path, fixed_report_path, fixed_len=FIXED_LEN)
    feature_report = extract_features_from_fixed(
        fixed_path,
        features_path,
        session_id=session_id,
        label=args.label,
        window_ms=2000,
    )

    metadata = {
        "session_id": session_id,
        "label": args.label,
        "start_time": start_iso,
        "end_time": end_iso,
        "duration": actual_duration,
        "requested_duration": args.duration,
        "prep_seconds": args.prep_seconds,
        "interrupted": interrupted,
        "udp_ip": UDP_IP,
        "udp_port": UDP_PORT,
        "ap_tx_mac": AP_TX_MAC,
        "wifi_channel": WIFI_CHANNEL,
        "expected_node_ids": EXPECTED_NODE_IDS,
        "source_mac": AP_TX_MAC,
        "source_mac_count": dict(source_mac_count),
        "fixed_len": FIXED_LEN,
        "rx_packet_count": {str(k): node_packet_count.get(k, 0) for k in EXPECTED_NODE_IDS},
        "node_packet_count": dict(node_packet_count),
        "raw_packet_count": count_all,
        "raw_csi_packet_count": count_csi,
        "heartbeat_count": count_heartbeat,
        "bad_json": count_bad_json,
        "prep_stats": prep_stats,
        "complete_samples": reassemble_report["complete_samples"],
        "incomplete_samples": reassemble_report["incomplete_samples"],
        "complete_rate": reassemble_report["complete_rate"],
        "csi_len_distribution": dict(csi_len_count),
        "fixed_csi_original_len_distribution": fixed_report["original_len_count"],
        "fixed_node_count": fixed_report["node_count"],
        "output_files": output_files,
        "reassemble_report": reassemble_report,
        "fixed128_report": fixed_report,
        "feature_report": feature_report,
        "notes": args.notes,
    }

    quality = quality_from_paths(raw_csi_path, reassembled_path, fixed_path, metadata=metadata)
    metadata.update(quality)
    save_metadata(metadata_path, metadata)

    print("")
    print(f"Session: {session_id}")
    print(f"Metadata: {metadata_path}")
    print(f"Quality: {quality['quality_status']}")
    if quality["fail_reasons"]:
        print("Fail reasons:")
        for reason in quality["fail_reasons"]:
            print(f"  - {reason}")
    if quality["warnings"]:
        print("Warnings:")
        for warning in quality["warnings"]:
            print(f"  - {warning}")
    print(f"raw_csi={count_csi} complete={metadata['complete_samples']} fixed128={fixed_report['count']}")


if __name__ == "__main__":
    main()
