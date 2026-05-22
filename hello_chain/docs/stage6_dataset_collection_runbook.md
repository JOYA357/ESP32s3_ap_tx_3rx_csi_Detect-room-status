# stage6_dataset_collection_runbook.md

## 1. 阶段 6 目标

阶段 6 只做真实训练集采集与特征生成，不训练模型，不做 Dashboard，不修改固件，不修改 RuView，不生成模拟数据，不删除已有 sessions。

当前链路：

```text
RX1/RX2/RX3 -> ESP-NOW 分片 -> AP_TX anchor/coordinator/aggregator -> UDP 5005 -> PC
```

PC 端推荐训练前数据为 `raw_csi_fixed128.jsonl`。阶段 6 数据集工具会把每段采集保存到 `pc/dataset/`。

## 2. 一个人采集数据集的流程

1. 确认 AP_TX 已启动，PC 已连接 `CSI_AP_TX`。
2. 确认 RX1/RX2/RX3 已启动，并且位置、方向、高度固定。
3. 打开普通 PowerShell。
4. 进入 PC 脚本目录：

```powershell
cd D:\v2.0.1_ESP32s3_ap_tx_3rx_csi\hello_chain\pc
```

5. 运行对应 label 的 `record_dataset.py` 命令。
6. 在 `--prep-seconds` 倒计时内完成就位：
   - `empty_room`：操作者离开采集区域。
   - `occupied_static`：操作者走到指定位置并保持静止。
   - `occupied_moving`：操作者走到移动起点。
7. 正式采集期间按 label 要求执行动作。
8. `--duration` 到时自动停止；必要时可按 Ctrl+C 优雅停止。
9. 运行质量检查：

```powershell
python check_dataset_session.py --latest --write-status
```

10. PASS/WARN session 可按实验目的保留；FAIL session 不删除，标记后按同 label 重采。

## 3. 三类标签定义

`empty_room`：

- 采集区域无人。
- 操作者在 prep-seconds 倒计时内离开。
- 正式采集期间不要在 AP_TX/RX 附近移动。

`occupied_static`：

- 有人在采集区域内。
- 人体基本静止，可以坐着或站着。
- 不要频繁走动或大幅摆动。

`occupied_moving`：

- 有人在采集区域内持续移动。
- 可以横向走、靠近、远离、转身。
- 动作自然，不要过快。

## 4. 推荐采集数量

第一版小数据集，用于验证流程：

- 每类 3 段。
- 每段 60 秒。

正式数据集：

- 每类至少 5 段。
- 每段 120 秒。

## 5. 采集前环境准备

- AP_TX AP MAC/source_mac 应为 `AC:A7:04:30:B6:E1`。
- Wi-Fi channel 固定为 6。
- PC 已连接 AP_TX SoftAP。
- UDP 5005 未被其他程序占用。
- ESP32-S3 天线远离金属 30~50 cm。
- 避免金属桌腿、电脑金属外壳、电源适配器靠近天线。
- USB 线不要压住天线。
- RX1/RX2/RX3 节点位置固定，方向固定。
- 如果某个 node 无数据，优先检查该 RX 是否在线、是否被金属遮挡、是否位置过近或过远。

## 6. 采集命令

第一版小数据集，每类 3 段，每段 60 秒：

```powershell
python record_dataset.py --label empty_room --duration 60 --prep-seconds 10 --notes "小数据集，无人，节点固定"
python record_dataset.py --label occupied_static --duration 60 --prep-seconds 10 --notes "小数据集，人在椅子上静坐"
python record_dataset.py --label occupied_moving --duration 60 --prep-seconds 10 --notes "小数据集，人在 AP_TX 与 RX 中间走动"
```

正式数据集，每类至少 5 段，每段 120 秒：

```powershell
python record_dataset.py --label empty_room --duration 120 --prep-seconds 10 --notes "无人，门关闭，节点固定"
python record_dataset.py --label occupied_static --duration 120 --prep-seconds 10 --notes "人在椅子上静坐"
python record_dataset.py --label occupied_moving --duration 120 --prep-seconds 10 --notes "人在 AP_TX 与 RX 中间走动"
```

可选自定义 session 名称：

```powershell
python record_dataset.py --label empty_room --duration 120 --prep-seconds 10 --session-name empty_room_day1_001 --notes "无人，门关闭，节点固定"
```

## 7. 数据质量验收标准

PASS 至少满足：

- 存在 raw CSI 数据。
- 存在 reassembled CSI 数据。
- 存在 fixed128 CSI 数据。
- source_mac 全部或主要为 `AC:A7:04:30:B6:E1`。
- node_id 1/2/3 都有数据。
- complete_rate >= 90%。
- fixed128 的 csi_len 为 128。
- RSSI 在合理 Wi-Fi 范围内。
- CSI 不是全 0。

WARN：

- 某个 node 样本明显偏少。
- complete_rate 在 80% 到 90%。
- bad_json 很少但非 0。
- RSSI 缺失或存在少量异常值。

FAIL：

- 没有 CSI 数据。
- 某个 node 完全无数据。
- source_mac 混乱。
- complete_rate < 80%。
- fixed128 未生成。
- metadata 缺失。
- CSI 全 0。

检查命令：

```powershell
python check_dataset_session.py --latest
python check_dataset_session.py dataset\sessions\<session_id>.json --write-status
```

## 8. 如何重采失败 session

失败 session 不删除。

处理方式：

1. 用 `check_dataset_session.py --write-status` 把 `quality_status=FAIL` 和失败原因写回 metadata。
2. 在实验记录或 metadata notes 中保留失败原因。
3. 不把 FAIL session 纳入训练集。
4. 使用同一个 label 重新采集一段。

示例：

```powershell
python check_dataset_session.py --latest --write-status
python record_dataset.py --label occupied_moving --duration 120 --prep-seconds 10 --notes "重采：上一段 RX2 无数据"
```

## 9. 输出文件说明

`record_dataset.py` 会创建并维护以下目录：

```text
pc/dataset/
  raw/
  reassembled/
  fixed128/
  features/
  sessions/
```

每段 session 至少包含：

- `dataset/raw/<session_id>_raw_all.jsonl`：正式采集期间收到的真实 UDP JSONL。
- `dataset/raw/<session_id>_raw_csi.jsonl`：正式采集期间的 CSI 分片 JSONL。
- `dataset/raw/<session_id>_heartbeat.jsonl`：正式采集期间的 heartbeat JSONL。
- `dataset/reassembled/<session_id>_raw_csi_reassembled.jsonl`：完整分片重组后的 CSI。
- `dataset/reassembled/<session_id>_reassemble_report.json`：重组统计。
- `dataset/fixed128/<session_id>_raw_csi_fixed128.jsonl`：统一 128 长度后的 CSI。
- `dataset/fixed128/<session_id>_fixed128_report.json`：fixed128 统计。
- `dataset/features/<session_id>_features.csv`：单 session 窗口特征。
- `dataset/sessions/<session_id>.json`：metadata，包含 label、时间、路径、节点统计、质量指标和 notes。

全数据集特征提取：

```powershell
python extract_features_dataset.py
python extract_features_dataset.py --window-ms 2000
```

输出：

- `dataset/features/all_features.csv`
- `dataset/features/feature_extraction_report.json`

全数据集汇总：

```powershell
python summarize_dataset.py
```

输出：

- `dataset/dataset_summary.csv`
- `dataset/dataset_summary.json`
