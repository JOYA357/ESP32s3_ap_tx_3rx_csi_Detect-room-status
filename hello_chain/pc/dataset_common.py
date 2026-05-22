import csv
import datetime
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

AP_TX_MAC = "AC:A7:04:30:B6:E1"
UDP_IP = "0.0.0.0"
UDP_PORT = 5005
WIFI_CHANNEL = 6
EXPECTED_NODE_IDS = [1, 2, 3]
FIXED_LEN = 128
ALLOWED_LABELS = ["empty_room", "occupied_static", "occupied_moving"]
DATASET_ROOT = Path("dataset")


def iso_now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def make_session_id(label, session_name=None):
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    base = session_name.strip() if session_name else f"{label}_{stamp}"
    base = re.sub(r"[^A-Za-z0-9_.-]+", "_", base).strip("._-")
    return base or f"{label}_{stamp}"


def ensure_dataset_dirs(root=DATASET_ROOT):
    dirs = {
        "root": root,
        "raw": root / "raw",
        "reassembled": root / "reassembled",
        "fixed128": root / "fixed128",
        "features": root / "features",
        "sessions": root / "sessions",
    }
    for path in dirs.values():
        path.mkdir(parents=True, exist_ok=True)
    return dirs


def rel(path):
    try:
        return str(Path(path).resolve().relative_to(Path.cwd().resolve()))
    except Exception:
        return str(path)


def read_jsonl(path):
    records = []
    bad_json = 0
    if not path or not Path(path).exists():
        return records, bad_json
    with Path(path).open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except Exception:
                bad_json += 1
    return records, bad_json


def mean(values):
    return sum(values) / len(values) if values else 0.0


def std(values):
    if len(values) < 2:
        return 0.0
    return statistics.pstdev(values)


def variance(values):
    if len(values) < 2:
        return 0.0
    return statistics.pvariance(values)


def numeric_list(values):
    if not isinstance(values, list):
        return []
    out = []
    for value in values:
        if isinstance(value, (int, float)):
            out.append(float(value))
    return out


def reassemble_raw_csi(raw_csi_path, out_path, report_path=None):
    groups = {}
    duplicate_frags = 0
    total_frag_packets = 0
    bad_json = 0

    raw_csi_path = Path(raw_csi_path)
    out_path = Path(out_path)

    if raw_csi_path.exists():
        with raw_csi_path.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    bad_json += 1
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
                        "frags": {},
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
    source_mac_count = Counter()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as out:
        for key, group in sorted(groups.items()):
            node_id, seq = key
            expected = int(group["frag_count"])
            got_ids = sorted(group["frags"].keys())
            frag_count_dist[expected] += 1

            if len(got_ids) != expected or got_ids != list(range(expected)):
                incomplete += 1
                incomplete_by_node[node_id] += 1
                continue

            meta = group["meta"]
            csi_full = []
            ok = True
            for frag_id in range(expected):
                csi = group["frags"][frag_id].get("csi", [])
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
                "_pc_iso": meta.get("_pc_iso"),
            }

            out.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
            complete += 1
            complete_by_node[node_id] += 1
            source_mac_count[record.get("source_mac")] += 1

    report = {
        "raw_csi_path": rel(raw_csi_path),
        "out_path": rel(out_path),
        "total_frag_packets": total_frag_packets,
        "total_sample_groups": len(groups),
        "complete_samples": complete,
        "incomplete_samples": incomplete,
        "complete_rate": complete / len(groups) if groups else 0.0,
        "complete_by_node": dict(complete_by_node),
        "incomplete_by_node": dict(incomplete_by_node),
        "duplicate_frags": duplicate_frags,
        "frag_count_distribution": dict(frag_count_dist),
        "source_mac_count": dict(source_mac_count),
        "bad_json": bad_json,
    }

    if report_path:
        report_path = Path(report_path)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    return report


def make_fixed_csi(reassembled_path, out_path, report_path=None, fixed_len=FIXED_LEN):
    reassembled_path = Path(reassembled_path)
    out_path = Path(out_path)
    count = 0
    bad_json = 0
    original_len_count = Counter()
    node_count = Counter()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as out:
        if reassembled_path.exists():
            with reassembled_path.open("r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        bad_json += 1
                        continue

                    csi = obj.get("csi", [])
                    if not isinstance(csi, list):
                        continue

                    original_len = len(csi)
                    original_len_count[original_len] += 1
                    if original_len >= fixed_len:
                        csi_fixed = csi[:fixed_len]
                    else:
                        csi_fixed = csi + [0] * (fixed_len - original_len)

                    obj["type"] = "csi_fixed"
                    obj["csi_original_len"] = original_len
                    obj["csi_len"] = fixed_len
                    obj["csi"] = csi_fixed
                    out.write(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n")
                    count += 1
                    node_count[obj.get("node_id")] += 1

    report = {
        "input": rel(reassembled_path),
        "output": rel(out_path),
        "fixed_len": fixed_len,
        "count": count,
        "original_len_count": dict(original_len_count),
        "node_count": dict(node_count),
        "bad_json": bad_json,
    }

    if report_path:
        report_path = Path(report_path)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    return report


FEATURE_FIELDS = [
    "session_id",
    "label",
    "node_id",
    "window_id",
    "window_start_ms",
    "window_end_ms",
    "packet_count",
    "rssi_mean",
    "rssi_std",
    "rssi_min",
    "rssi_max",
    "csi_abs_mean",
    "csi_abs_std",
    "csi_energy",
    "csi_variance",
    "csi_delta_mean",
    "csi_delta_std",
]


def feature_rows_from_records(records, session_id, label, window_ms=2000):
    records = [r for r in records if r.get("_pc_time_ms") is not None and r.get("node_id") is not None]
    if not records:
        return []

    t0 = min(int(r["_pc_time_ms"]) for r in records)
    buckets = defaultdict(list)
    for record in records:
        window_id = int((int(record["_pc_time_ms"]) - t0) // window_ms)
        buckets[(record.get("node_id"), window_id)].append(record)

    rows = []
    for (node_id, window_id), bucket in sorted(buckets.items()):
        bucket.sort(key=lambda r: int(r.get("_pc_time_ms", 0)))
        rssis = [float(r.get("rssi")) for r in bucket if isinstance(r.get("rssi"), (int, float))]
        csi_values = []
        deltas = []
        prev_csi = None

        for record in bucket:
            csi = numeric_list(record.get("csi", []))
            csi_values.extend(csi)
            if prev_csi is not None and csi:
                n = min(len(prev_csi), len(csi))
                deltas.extend(abs(csi[i] - prev_csi[i]) for i in range(n))
            prev_csi = csi

        csi_abs = [abs(x) for x in csi_values]
        csi_energy = mean([x * x for x in csi_values])
        start_ms = t0 + window_id * window_ms
        end_ms = start_ms + window_ms

        rows.append({
            "session_id": session_id,
            "label": label,
            "node_id": node_id,
            "window_id": window_id,
            "window_start_ms": start_ms,
            "window_end_ms": end_ms,
            "packet_count": len(bucket),
            "rssi_mean": mean(rssis),
            "rssi_std": std(rssis),
            "rssi_min": min(rssis) if rssis else 0.0,
            "rssi_max": max(rssis) if rssis else 0.0,
            "csi_abs_mean": mean(csi_abs),
            "csi_abs_std": std(csi_abs),
            "csi_energy": csi_energy,
            "csi_variance": variance(csi_values),
            "csi_delta_mean": mean(deltas),
            "csi_delta_std": std(deltas),
        })

    return rows


def extract_features_from_fixed(fixed_path, features_path, session_id, label, window_ms=2000):
    records, bad_json = read_jsonl(fixed_path)
    records = [r for r in records if r.get("type") == "csi_fixed"]
    rows = feature_rows_from_records(records, session_id, label, window_ms=window_ms)

    features_path = Path(features_path)
    features_path.parent.mkdir(parents=True, exist_ok=True)
    with features_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FEATURE_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    return {
        "input": rel(fixed_path),
        "output": rel(features_path),
        "window_ms": window_ms,
        "record_count": len(records),
        "feature_rows": len(rows),
        "bad_json": bad_json,
    }


def count_raw_fragments(raw_csi_path):
    records, bad_json = read_jsonl(raw_csi_path)
    records = [r for r in records if r.get("type") == "csi"]
    return {
        "records": records,
        "bad_json": bad_json,
        "node_packet_count": dict(Counter(r.get("node_id") for r in records)),
        "source_mac_count": dict(Counter(r.get("source_mac") for r in records)),
        "rssi_values": [float(r.get("rssi")) for r in records if isinstance(r.get("rssi"), (int, float))],
    }


def fixed_stats(fixed_path):
    records, bad_json = read_jsonl(fixed_path)
    records = [r for r in records if r.get("type") == "csi_fixed"]
    csi_len_count = Counter()
    original_len_count = Counter()
    node_count = Counter()
    source_mac_count = Counter()
    all_zero_count = 0
    rssi_values = []

    for record in records:
        node_count[record.get("node_id")] += 1
        source_mac_count[record.get("source_mac")] += 1
        csi_len_count[record.get("csi_len")] += 1
        original_len_count[record.get("csi_original_len")] += 1
        csi = numeric_list(record.get("csi", []))
        if csi and all(value == 0 for value in csi):
            all_zero_count += 1
        if isinstance(record.get("rssi"), (int, float)):
            rssi_values.append(float(record.get("rssi")))

    return {
        "records": records,
        "bad_json": bad_json,
        "count": len(records),
        "node_count": dict(node_count),
        "source_mac_count": dict(source_mac_count),
        "csi_len_distribution": dict(csi_len_count),
        "csi_original_len_distribution": dict(original_len_count),
        "all_zero_csi_count": all_zero_count,
        "rssi_min": min(rssi_values) if rssi_values else None,
        "rssi_max": max(rssi_values) if rssi_values else None,
        "rssi_mean": mean(rssi_values) if rssi_values else None,
    }


def quality_from_paths(raw_csi_path, reassembled_path, fixed_path, metadata=None, complete_rate_threshold=0.90):
    metadata = metadata or {}
    output_files = metadata.get("output_files", {})
    reassemble_report = metadata.get("reassemble_report", {})

    raw_info = count_raw_fragments(raw_csi_path)
    fixed_info = fixed_stats(fixed_path)
    reassembled_records, reassembled_bad_json = read_jsonl(reassembled_path)
    reassembled_records = [r for r in reassembled_records if r.get("type") == "csi_reassembled"]

    complete_samples = int(reassemble_report.get("complete_samples", len(reassembled_records)))
    incomplete_samples = int(reassemble_report.get("incomplete_samples", 0))
    sample_total = complete_samples + incomplete_samples
    complete_rate = complete_samples / sample_total if sample_total else 0.0

    reasons = []
    warnings = []

    raw_csi_path = Path(raw_csi_path)
    reassembled_path = Path(reassembled_path)
    fixed_path = Path(fixed_path)

    if not raw_csi_path.exists() or raw_csi_path.stat().st_size == 0 or not raw_info["records"]:
        reasons.append("no raw CSI data")
    if not reassembled_path.exists() or not reassembled_records:
        reasons.append("no reassembled CSI data")
    if not fixed_path.exists() or fixed_info["count"] == 0:
        reasons.append("no fixed128 CSI data")

    source_macs = set(k for k in raw_info["source_mac_count"].keys() if k is not None)
    fixed_source_macs = set(k for k in fixed_info["source_mac_count"].keys() if k is not None)
    all_source_macs = source_macs | fixed_source_macs
    if all_source_macs and all_source_macs != {AP_TX_MAC}:
        reasons.append(f"unexpected source_mac: {sorted(all_source_macs)}")
    elif not all_source_macs and raw_info["records"]:
        warnings.append("source_mac missing")

    raw_nodes = set(k for k in raw_info["node_packet_count"].keys() if k is not None)
    fixed_nodes = set(k for k in fixed_info["node_count"].keys() if k is not None)
    nodes_seen = raw_nodes | fixed_nodes
    missing_nodes = sorted(set(EXPECTED_NODE_IDS) - nodes_seen)
    if missing_nodes:
        reasons.append(f"missing node_id: {missing_nodes}")

    if sample_total > 0 and complete_rate < 0.80:
        reasons.append(f"complete_rate below 80%: {complete_rate:.2%}")
    elif sample_total > 0 and complete_rate < complete_rate_threshold:
        warnings.append(f"complete_rate below {complete_rate_threshold:.0%}: {complete_rate:.2%}")
    elif sample_total == 0:
        reasons.append("no complete/incomplete sample groups")

    csi_len_keys = set(fixed_info["csi_len_distribution"].keys())
    if csi_len_keys and csi_len_keys != {FIXED_LEN}:
        reasons.append(f"fixed csi_len is not {FIXED_LEN}: {sorted(csi_len_keys)}")

    rssi_values = raw_info["rssi_values"]
    if not rssi_values:
        warnings.append("RSSI missing")
    else:
        if min(rssi_values) < -100 or max(rssi_values) > 0:
            warnings.append(f"RSSI out of expected Wi-Fi range: min={min(rssi_values)}, max={max(rssi_values)}")

    if fixed_info["all_zero_csi_count"] > 0:
        reasons.append(f"all-zero fixed CSI records: {fixed_info['all_zero_csi_count']}")

    bad_json = raw_info["bad_json"] + fixed_info["bad_json"] + reassembled_bad_json
    if bad_json > 0:
        warnings.append(f"bad_json={bad_json}")

    features_path = output_files.get("features_csv")
    if features_path and not Path(features_path).exists():
        warnings.append("features CSV missing")

    status = "PASS"
    if reasons:
        status = "FAIL"
    elif warnings:
        status = "WARN"

    return {
        "quality_status": status,
        "fail_reasons": reasons,
        "warnings": warnings,
        "raw_packet_count": len(raw_info["records"]),
        "node_packet_count": raw_info["node_packet_count"],
        "fixed_node_count": fixed_info["node_count"],
        "source_mac_count": raw_info["source_mac_count"] or fixed_info["source_mac_count"],
        "complete_samples": complete_samples,
        "incomplete_samples": incomplete_samples,
        "complete_rate": complete_rate,
        "csi_len_distribution": fixed_info["csi_len_distribution"],
        "csi_original_len_distribution": fixed_info["csi_original_len_distribution"],
        "bad_json": bad_json,
        "rssi_min": fixed_info["rssi_min"],
        "rssi_max": fixed_info["rssi_max"],
        "rssi_mean": fixed_info["rssi_mean"],
        "all_zero_csi_count": fixed_info["all_zero_csi_count"],
    }


def load_metadata(path):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8"))


def save_metadata(path, metadata):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
