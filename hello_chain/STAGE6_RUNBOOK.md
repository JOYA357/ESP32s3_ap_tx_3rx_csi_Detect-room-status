# STAGE6_RUNBOOK.md

## 1. 阶段 6 目标

阶段 6 目标是采集三类训练数据：

- empty_room
- occupied_static
- occupied_moving

每段数据需要保存：

- raw JSONL。
- reassembled JSONL。
- fixed128 JSONL。
- features CSV。
- metadata JSON。

## 2. 采集前硬件检查

1. AP_TX 已启动。
2. PC 已连接 CSI_AP_TX。
3. RX1/RX2/RX3 已启动。
4. AP_TX 与 RX 远离金属。
5. 节点位置固定。
6. 天线方向固定。
7. PC 端能收到 CSI。
8. source_mac 为 AC:A7:04:30:B6:E1。

## 3. 推荐采集流程

1. 打开 AP_TX monitor。
2. PC 连接 AP_TX Wi-Fi。
3. reset RX1/RX2/RX3。
4. 运行 `record_dataset.py`。
5. 等待 prep-seconds 倒计时。
6. 按标签执行动作。
7. duration 到时自动停止。
8. 自动或手动运行检查。
9. PASS 的 session 保留。
10. FAIL 的 session 标记并重采。

## 4. 标签定义

empty_room：

- 采集区域无人。
- 操作者在 prep-seconds 内离开。
- 正式采集期间不要在 AP_TX/RX 附近移动。

occupied_static：

- 有人在采集区域内。
- 人体基本静止。
- 可以坐着或站着。
- 不要频繁走动。

occupied_moving：

- 有人在采集区域内持续移动。
- 可以横向走、靠近、远离、转身。
- 动作自然，不要过快。

## 5. 推荐采集数量

流程验证集：

- 每类 1 段，每段 30 秒。

第一版训练集：

- 每类 5 段，每段 120 秒。

推荐命令：

```powershell
python record_dataset.py --label empty_room --duration 120 --prep-seconds 15 --notes "无人，节点固定，远离金属"
python record_dataset.py --label occupied_static --duration 120 --prep-seconds 10 --notes "人在固定位置静坐"
python record_dataset.py --label occupied_moving --duration 120 --prep-seconds 10 --notes "人在 AP_TX 与 RX 覆盖区域内走动"
```

## 6. 一个人采集方式

一个人可以完成采集。

关键是使用 prep-seconds 倒计时：

- empty_room：运行命令后在倒计时内离开。
- occupied_static：倒计时内走到指定位置并保持静止。
- occupied_moving：倒计时内走到起点，正式采集期间持续移动。

## 7. 命令模板

所有命令用普通 PowerShell 执行：

```powershell
cd D:\v2.0.1_ESP32s3_ap_tx_3rx_csi\hello_chain\pc
```

流程测试：

```powershell
python record_dataset.py --label empty_room --duration 30 --prep-seconds 10 --notes "流程测试 empty"
python record_dataset.py --label occupied_static --duration 30 --prep-seconds 10 --notes "流程测试 static"
python record_dataset.py --label occupied_moving --duration 30 --prep-seconds 10 --notes "流程测试 moving"
```

正式采集：

```powershell
python record_dataset.py --label empty_room --duration 120 --prep-seconds 15 --notes "无人，门关闭，节点固定"
python record_dataset.py --label occupied_static --duration 120 --prep-seconds 10 --notes "人在椅子上静坐"
python record_dataset.py --label occupied_moving --duration 120 --prep-seconds 10 --notes "人在 AP_TX 与 RX 中间来回走动"
```

## 8. 采集后检查命令

当前阶段 6 工具链已经包含以下脚本：

```powershell
python check_dataset_session.py --latest
python check_dataset_session.py --latest --write-status
python summarize_dataset.py
python extract_features_dataset.py
```

`check_dataset_session.py --write-status` 会把最新质量状态写回 metadata。

## 9. 手动使用现有脚本的兼容流程

如果 `record_dataset.py` 尚未完成，可使用当前已有脚本临时采集：

```powershell
python receiver_session.py
```

采集结束后按 Ctrl+C 停止，然后执行：

```powershell
python reassemble_csi.py
python make_fixed_csi.py
python check_session.py
python extract_features.py
```

这种方式缺少 label 自动管理，正式阶段 6 应使用 `record_dataset.py`。

## 10. Session 质量标准

PASS：

- source_mac 全部或主要为 AC:A7:04:30:B6:E1。
- node_id 1/2/3 都有数据。
- complete_rate >= 90%。
- `raw_csi_fixed128.jsonl` 存在。
- features CSV 存在。
- bad_json 为 0 或极少。
- duration 接近设定值。

WARN：

- 某个 node 明显偏少。
- complete_rate 在 80% 到 90%。
- heartbeat 偏多但仍有可用 CSI。

FAIL：

- csi=0。
- 某个 node 完全无数据。
- source_mac 混乱。
- complete_rate < 80%。
- fixed128 未生成。
- metadata 缺失。

## 11. 失败 session 处理

- 不删除失败 session。
- 在 metadata 中标记 quality_status=FAIL。
- 记录 fail_reason。
- 不纳入训练。
- 按同 label 重新采一段。

## 12. 采集环境注意事项

- ESP32-S3 天线远离金属 30~50 cm。
- 避免金属桌腿、电脑金属外壳、电源适配器靠近天线。
- 节点高度、方向、距离固定。
- USB 线不要压住天线。
- 每次采集前确认 RX1/RX2/RX3 都在线。
- 如果某节点无数据，先检查位置和金属干扰。

## 13. 阶段 6 验收标准

- `record_dataset.py` 可用。
- `check_dataset_session.py` 可用。
- `summarize_dataset.py` 可用。
- `extract_features_dataset.py` 可用。
- 每类至少 5 段，每段不少于 120 秒。
- 每段都有 raw、reassembled、fixed128、features、metadata。
- 每段质量检查可追踪。
- `summarize_dataset.py` 能输出整体统计。
- 没有使用模拟数据。
- 没有训练模型。
