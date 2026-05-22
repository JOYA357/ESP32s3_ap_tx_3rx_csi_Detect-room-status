# PROJECT_CONTEXT.md

## 1. 项目名称

ESP32-S3 AP_TX + 3RX CSI/RSSI 感知系统

## 2. 当前阶段

当前阶段：阶段 6 前准备

阶段 5 状态：已完成

下一阶段：阶段 6 训练集采集

## 3. 项目目标

- 采集 AP_TX 到 RX 的 Wi-Fi CSI/RSSI。
- 构建三 RX 感知数据集。
- 训练 empty_room / occupied_static / occupied_moving 三分类模型。
- 后续可做轻量 Dashboard。
- 不接 RuView UI。

## 4. 当前硬件组成

- AP_TX：ESP32-S3。
- RX1/RX2/RX3：ESP32-S3。
- PC：Windows 电脑。
- AP_TX 开启 SoftAP。
- PC 连接 AP_TX Wi-Fi。
- RX 使用 ESP-NOW 回传给 AP_TX。
- AP_TX 通过 UDP 转发给 PC。

## 5. 当前网络与链路架构

当前链路：

```text
RX1/RX2/RX3 -> ESP-NOW 分片 -> AP_TX -> UDP 5005 -> PC
```

ASCII 架构图：

```text
+------+      ESP-NOW fragments
| RX1  |  ----------------------+
+------+                        |
                                v
+------+      ESP-NOW fragments   +-------------------------------+      UDP 5005      +------------------+
| RX2  |  -----------------------> | AP_TX anchor/coordinator/     | -----------------> | PC               |
+------+                           | aggregator                    |                    | receiver/scripts |
                                   +-------------------------------+                    +------------------+
+------+      ESP-NOW fragments
| RX3  |  ----------------------+
+------+
```

## 6. 关键 MAC 与信道

- Channel = 6。
- AP_TX AP MAC = AC:A7:04:30:B6:E1。
- AP_TX STA MAC = AC:A7:04:30:B6:E0。
- RX CSI 过滤 source_mac = AC:A7:04:30:B6:E1。

## 7. 当前稳定参数

```text
CSI_FULL_MAX_LEN = 256
CSI_FRAG_DATA_LEN = 128
RX_RANDOM_DELAY_MAX_MS = 100
RX_FRAG_GAP_MIN_MS = 12
RX_FRAG_GAP_RANDOM_MS = 25
```

## 8. 当前数据流程

阶段 6 数据集采集流程：

```text
record_dataset.py
  -> dataset/raw/<session_id>_raw_all.jsonl
  -> dataset/raw/<session_id>_raw_csi.jsonl
  -> dataset/raw/<session_id>_heartbeat.jsonl
  -> dataset/reassembled/<session_id>_raw_csi_reassembled.jsonl
  -> dataset/fixed128/<session_id>_raw_csi_fixed128.jsonl
  -> dataset/features/<session_id>_features.csv
  -> dataset/sessions/<session_id>.json

check_dataset_session.py
  -> PASS / WARN / FAIL

summarize_dataset.py
  -> dataset/dataset_summary.csv
  -> dataset/dataset_summary.json

extract_features_dataset.py
  -> dataset/features/all_features.csv
```

阶段 0-5 兼容脚本流程：

```text
receiver_session.py
  -> raw_all.jsonl
  -> raw_csi.jsonl
  -> heartbeat.jsonl
  -> metadata.json

reassemble_csi.py
  -> raw_csi_reassembled.jsonl
  -> reassemble_report.json

make_fixed_csi.py
  -> raw_csi_fixed128.jsonl
  -> fixed128_report.json

extract_features.py 或后续 extract_features_dataset.py
  -> features.csv
```

## 9. 当前已验证结果

256/128 配置下：

- samples complete = 839
- samples incomplete = 0
- complete rate = 100%
- source_mac 全部为 AC:A7:04:30:B6:E1
- node_count = {1: 401, 2: 224, 3: 214}
- csi_len = {128: 826, 256: 13}

## 10. 当前推荐训练输入

优先使用 `raw_csi_fixed128.jsonl`。

原因：

- 模型训练需要固定长度输入。
- 当前实际 CSI 长度主要集中在 128。
- fixed128 会截断或补零，保证输入一致。

## 11. 阶段状态表

| 阶段 | 状态 |
| --- | --- |
| 阶段 0-5 | 旧方案/新方案探索与链路跑通，已完成 |
| 阶段 6 | 训练集采集，准备开始 |
| 阶段 7 | 模型训练，未开始 |
| 阶段 8 | Dashboard，未开始 |

## 12. 后续更新规则

任何以下变化都必须更新 `PROJECT_CONTEXT.md`：

- 固件参数变化。
- AP_TX MAC / channel / IP 变化。
- 数据格式变化。
- 脚本输入输出变化。
- 采集标签变化。
- 数据集路径变化。
- 阶段状态变化。
- 重要实验结果变化。
