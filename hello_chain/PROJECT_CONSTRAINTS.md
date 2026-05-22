# PROJECT_CONSTRAINTS.md

本文件是项目统一约束手册。每次修改代码、脚本、数据流程、文档或 Git 状态前，必须先阅读并遵守本文件。

## 1. 项目边界约束

- 不要修改 RuView。
- 不要修改 references 中的 RuView。
- RuView 只作为算法思想参考。
- 不接 RuView UI。
- 不使用模拟数据冒充真实数据。
- 没有真实 UDP 数据时只能显示 `waiting for real packets`。
- 不删除已有 sessions。
- 不覆盖已有成功数据。
- 不随意改固件参数。
- 不随意改变 AP_TX MAC 过滤逻辑。
- 不随意改变 UDP 端口。
- 不在没有用户确认时训练模型。
- 不在阶段 6 修改固件，除非用户明确要求。
- 不要把 AP_TX 命名为 gateway，使用 anchor/coordinator/aggregator。

## 2. 数据采集与数据资产约束

- raw 数据必须来自真实 UDP 5005。
- raw JSONL 必须保留原始字段。
- 分片数据必须保留 frag_id、frag_count、frag_offset、frag_len、total_csi_len。
- reassembled 数据只能由完整分片重组。
- incomplete sample 不能用于训练。
- fixed128 数据必须记录 csi_original_len。
- metadata 必须保存 label、session_id、时间、输出路径、节点统计、质量指标。
- 失败 session 不删除，只标记 FAIL 或 excluded。
- 禁止删除 sessions。
- 禁止覆盖已有成功数据。
- 禁止把失败数据伪装成成功数据或训练数据。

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
- 阶段 6 默认不改固件；如需修改固件，必须先得到用户明确确认。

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

## 6. Git/GitHub 开发流程约束

- 每次开发前必须先运行：
  - `git status`
  - `git remote -v`
  - `git branch --show-current`
- 每次修改代码前，必须先阅读并遵守 `PROJECT_CONSTRAINTS.md`。
- 每次完成一个可运行阶段后，必须检查 `git diff`。
- 每次完成一个可运行阶段后，必须更新相关文档。
- 每次完成一个可运行阶段后，必须 commit。
- 网络正常且权限可用时，每次完成一个可运行阶段后必须 push 到 GitHub。
- commit 前必须确认暂存内容只包含本次任务相关文件。
- 工作区存在用户未确认的无关改动时，禁止擅自暂存、回滚或覆盖。
- 禁止提交 `.venv`、`__pycache__`、`.env`、密钥、缓存、构建产物。
- 禁止提交 ESP-IDF `build/` 目录和生成的二进制构建输出。
- 禁止提交任何明文 token、密码、私钥、Wi-Fi 密码或其他敏感凭据。

未经用户明确确认，禁止执行以下危险操作：

- `git reset --hard`
- `git clean -fd`
- `git push --force`
- `rm -rf`
- 删除 sessions。
- 覆盖已有成功数据。
- 大范围删除、移动或重命名项目文件。

## 7. 终端使用约束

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

## 8. 命名约束

- AP_TX 不叫 gateway。
- 使用 AP_TX anchor / coordinator / aggregator。
- 数据集标签只用：
  - empty_room
  - occupied_static
  - occupied_moving
