# PROJECT_CONSTRAINTS.md

## 1. 总体约束

- 不要修改 RuView。
- 不要修改 references 中的 RuView。
- RuView 只作为算法思想参考。
- 不接 RuView UI。
- 不使用模拟数据冒充真实数据。
- 没有真实 UDP 数据时只能显示 waiting for real packets。
- 不删除已有 sessions。
- 不覆盖已有成功数据。
- 不随意改固件参数。
- 不随意改变 AP_TX MAC 过滤逻辑。
- 不随意改变 UDP 端口。
- 不在没有用户确认时训练模型。
- 不在阶段 6 修改固件，除非用户明确要求。
- 不要把 AP_TX 命名为 gateway，使用 anchor/coordinator/aggregator。

## 2. 数据约束

- raw 数据必须来自真实 UDP 5005。
- raw JSONL 必须保留原始字段。
- 分片数据必须保留 frag_id、frag_count、frag_offset、frag_len、total_csi_len。
- reassembled 数据只能由完整分片重组。
- incomplete sample 不能用于训练。
- fixed128 数据必须记录 csi_original_len。
- metadata 必须保存 label、session_id、时间、输出路径、节点统计、质量指标。
- 失败 session 不删除，只标记 FAIL 或 excluded。

## 3. 阶段 6 采集约束

- 只允许三个标签：
  - empty_room
  - occupied_static
  - occupied_moving
- `record_dataset.py` 必须支持倒计时准备。
- prep-seconds 期间不保存正式数据。
- duration 到时自动停止。
- Ctrl+C 必须优雅停止。
- 每段必须生成 metadata。
- 每段采完必须可以检查质量。
- 失败 session 不进入训练集。

## 4. 质量验收约束

有效 session 至少满足：

- 有 type=csi。
- source_mac 为 AC:A7:04:30:B6:E1。
- node_id 1/2/3 都有数据。
- complete_rate >= 90%。
- fixed128 文件存在。
- bad_json = 0 或非常少。
- RSSI 合理。
- csi 不是全 0。

## 5. 文档同步约束

每次执行以下操作后，必须同步更新 `PROJECT_CONTEXT.md` 和 `STAGE6_RUNBOOK.md`：

- 新增脚本。
- 修改脚本参数。
- 修改数据目录。
- 修改数据格式。
- 修改采集流程。
- 完成一批 session。
- 发现新问题。
- 修复新问题。
- 阶段状态变化。

如果涉及项目边界、禁止事项、数据质量规则变化，还必须更新 `PROJECT_CONSTRAINTS.md`。

## 6. 终端使用约束

ESP-IDF PowerShell 用于：

- `idf.py build`
- `idf.py flash`
- `idf.py monitor`

普通 PowerShell 用于：

- `python record_dataset.py`
- `python check_dataset_session.py`
- `python summarize_dataset.py`
- `python reassemble_csi.py`
- `python make_fixed_csi.py`
- `python extract_features_dataset.py`

## 7. 命名约束

- AP_TX 不叫 gateway。
- 使用 AP_TX anchor / coordinator / aggregator。
- 数据集标签只用：
  - empty_room
  - occupied_static
  - occupied_moving
