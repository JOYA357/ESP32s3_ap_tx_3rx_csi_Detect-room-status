# ESP32-S3 三 RX CSI 采集系统操作手册与调试记录

> 说明：当前仓库检查时 `hello_chain` 下原本没有 `docs` 目录；若在新环境中手工整理本文档，需要先创建 `docs` 目录，再放置本文档。

## 1. 项目目标

本项目目标是实现一个由 1 块 AP_TX、3 块 RX、1 台电脑组成的 ESP32-S3 三接收节点 CSI/RSSI 采集系统。整体链路为：

```text
RX1/RX2/RX3 -> ESP-NOW -> AP_TX -> UDP 5005 -> PC
```

AP_TX 使用 ESP32-S3，开启 SoftAP，固定 2.4 GHz Wi-Fi channel 6。它是系统内部中心锚点，也可称为 anchor、coordinator、aggregator，不称为额外 gateway。AP_TX 负责产生 AP_TX 相关 Wi-Fi 信号，接收 RX1/RX2/RX3 通过 ESP-NOW 回传的 CSI/RSSI 数据，并通过 UDP 5005 转发给电脑。

RX1/RX2/RX3 均使用 ESP32-S3，与 AP_TX 固定在同一 channel 6，开启 CSI callback，并过滤 AP_TX 的 AP MAC。每个 RX 采集来自 AP_TX 的 CSI/RSSI 后，通过 ESP-NOW 分片回传给 AP_TX。当前代码为三个 RX 增加了发送前随机延时和分片间随机间隔，以降低多 RX 同时回传造成的空口冲突。

电脑连接 AP_TX 的 SoftAP，监听 UDP 5005，保存 raw CSI/RSSI 为 JSONL，重组 ESP-NOW 分片 CSI，生成固定长度 CSI JSONL，提取窗口特征 CSV，并可实时绘制 CSI 幅度和相位曲线。

当前确认的 AP_TX MAC：

```text
AP_TX AP MAC:  AC:A7:04:30:B6:E1
AP_TX STA MAC: AC:A7:04:30:B6:E0
正式 CSI 过滤使用 AP MAC: AC:A7:04:30:B6:E1
```

当前代码中的推荐稳定参数：

```c
CSI_FULL_MAX_LEN       = 256
CSI_FRAG_DATA_LEN      = 128
RX_RANDOM_DELAY_MAX_MS = 100
RX_FRAG_GAP_MIN_MS     = 12
RX_FRAG_GAP_RANDOM_MS  = 25
```

实际采集结果中，大多数重组后的 CSI 样本长度为 128 int8，少量为 256 int8。因此训练前推荐使用 `make_fixed_csi.py` 统一生成 `fixed128` 数据。

代码与背景描述差异说明：

- `receiver_session.py` 和 `check_session.py` 中仍保留 `CSI_LEN_EXPECTED = 64` / `EXPECTED_CSI_LEN = 64`，这是早期检查参数；当前训练前推荐以重组后的 `raw_csi_fixed128.jsonl` 为准。
- `extract_features.py` 当前实际读取的是 `raw_csi.jsonl`，不是 `raw_csi_reassembled.jsonl` 或 `raw_csi_fixed128.jsonl`。
- `reassemble_report.json` 中 `frag_count_distribution` 是按完整样本组统计；手工分片统计脚本中的 `frag_count distribution` 是按 fragment packet 统计，因此 2 分片样本在手工统计中会体现为 26 个 packet，而重组报告中体现为 13 个 sample group。

## 2. 旧方案与新方案思路

旧方案中，RX1/RX2/RX3 连接 AP_TX SoftAP 后，直接通过 UDP 向电脑回传 CSI/RSSI。电脑连接 AP_TX 的 Wi-Fi 并监听 UDP 5005。

旧方案的问题是 RX 需要知道电脑 IP，并且依赖 AP_TX SoftAP 下的 STA-to-STA 转发能力。实验中链路还容易受到电脑防火墙、电脑 IP 变化、UDP 目标地址、SoftAP 客户端互通策略等因素影响。实际测试时电脑经常收不到 RX 发出的 UDP 包，而且很难快速判断故障来自 CSI callback、UDP 发送、SoftAP 转发、电脑防火墙还是 IP 配置。

新方案改为：

```text
RX1/RX2/RX3 -> ESP-NOW -> AP_TX -> UDP 5005 -> PC
```

新方案不使用外部路由器，不使用手机热点，不使用 PC 热点，也不引入独立网关设备。AP_TX 是系统内部已有的感知锚点，兼任汇聚与转发角色，不是额外 gateway。RX 不需要知道电脑 IP，只负责采集 CSI/RSSI 并通过 ESP-NOW 回传；AP_TX 统一汇聚三路 RX 数据，再转发给电脑。

该方案更容易分段调试：先验证 RX 到 AP_TX 的 ESP-NOW，再验证 AP_TX 到 PC 的 UDP。它也更适合基于 Espressif 官方 ESP-CSI、ESP-NOW 和 ESP-IDF UDP socket 示例做工程化集成。

因此，本系统可以概括为“无外部网关方案”，但 AP_TX 作为系统内部中心锚点负责汇聚转发。

## 3. 终端类型说明

ESP-IDF PowerShell 用于编译、烧录和串口监控：

```powershell
idf.py build
idf.py flash
idf.py monitor
idf.py -p COMx flash monitor
```

普通 PowerShell 用于电脑端 Python 脚本和 Windows 网络检查：

```powershell
python receiver_session.py
python check_session.py
python extract_features.py
python reassemble_csi.py
python make_fixed_csi.py
python plot_live_csi.py
ipconfig
```

普通 PowerShell 和 ESP-IDF PowerShell 通常都可以运行 Python，但 ESP-IDF 项目的编译、烧录、监控必须使用 ESP-IDF PowerShell。

## 4. 项目目录

项目根目录：

```text
D:\v2.0.1_ESP32s3_ap_tx_3rx_csi\hello_chain
```

主要目录：

```text
ap_tx_anchor/   AP_TX 固件
rx1_hello/      RX1 固件
rx2_hello/      RX2 固件
rx3_hello/      RX3 固件
pc/             电脑端 Python 脚本
pc/sessions/    采集数据保存目录
docs/           文档目录；若不存在，手工整理时需要创建
```

## 5. AP_TX 编译、烧录、监控

终端类型：ESP-IDF PowerShell

```powershell
cd D:\v2.0.1_ESP32s3_ap_tx_3rx_csi\hello_chain\ap_tx_anchor
idf.py build
idf.py -p COM3 flash monitor
```

`COM3` 需要替换为 AP_TX 实际串口。

AP_TX monitor 成功标志包括：

```text
SoftAP started
SSID: CSI_AP_TX
PASS: 12345678
CHANNEL: 6
AP MAC: AC:A7:04:30:B6:E1
STA MAC: AC:A7:04:30:B6:E0
UDP target PC: 192.168.4.x:5005
ESP-NOW initialized
UDP forwarder ready
AP_TX anchor with CSI fragment forwarding is running
```

当前 `ap_tx_anchor/main/main.c` 中启用了 AP_TX 主动 UDP sensing：

```c
#define ENABLE_UDP_SENSING       1
#define UDP_SENSING_PORT         5006
#define UDP_SENSING_INTERVAL_MS  20
```

因此如果运行正常，还应看到：

```text
UDP sensing task ready: 192.168.4.x:5006 every 20 ms
```

## 6. 电脑连接 AP_TX Wi-Fi

Windows Wi-Fi 连接：

```text
SSID: CSI_AP_TX
密码: 12345678
```

终端类型：普通 PowerShell

```powershell
ipconfig
```

期望结果：

```text
IPv4 Address = 192.168.4.x
Default Gateway = 192.168.4.1
```

AP_TX 固件中的 `UDP_PC_IP` 必须等于电脑在 `CSI_AP_TX` 网络下的 IPv4 地址。当前代码为：

```c
#define UDP_PC_IP "192.168.4.2"
```

如果电脑 IP 不是 `192.168.4.2`，需要修改 `ap_tx_anchor/main/main.c` 中的：

```c
#define UDP_PC_IP "192.168.4.x"
```

然后重新编译、烧录 AP_TX。

## 7. 电脑端接收脚本运行

终端类型：普通 PowerShell

```powershell
cd D:\v2.0.1_ESP32s3_ap_tx_3rx_csi\hello_chain\pc
python receiver_session.py
```

如果 `python` 不可用：

```powershell
py receiver_session.py
```

成功标志：

```text
Listening UDP 0.0.0.0:5005
Session dir: sessions/session_xxx
Saving all: raw_all.jsonl
Saving CSI: raw_csi.jsonl
Saving heartbeat: heartbeat.jsonl
Press Ctrl+C to stop.
```

`receiver_session.py` 会创建：

```text
sessions/session_xxx/
  raw_all.jsonl
  raw_csi.jsonl
  heartbeat.jsonl
  metadata.json
```

每条成功解析的 UDP JSON 会追加 `_pc_time_ms`、`_pc_iso`、`_udp_from_ip`、`_udp_from_port`、`_session_id` 字段。

## 8. RX1/RX2/RX3 编译、烧录、监控

RX1，终端类型：ESP-IDF PowerShell

```powershell
cd D:\v2.0.1_ESP32s3_ap_tx_3rx_csi\hello_chain\rx1_hello
idf.py build
idf.py -p COM4 flash monitor
```

RX2，终端类型：ESP-IDF PowerShell

```powershell
cd D:\v2.0.1_ESP32s3_ap_tx_3rx_csi\hello_chain\rx2_hello
idf.py build
idf.py -p COM5 flash monitor
```

RX3，终端类型：ESP-IDF PowerShell

```powershell
cd D:\v2.0.1_ESP32s3_ap_tx_3rx_csi\hello_chain\rx3_hello
idf.py build
idf.py -p COM6 flash monitor
```

`COM4`、`COM5`、`COM6` 需要替换成实际 RX 串口。

RX monitor 成功标志：

```text
RX node started
NODE_ID: 1 / 2 / 3
CHANNEL: 6
ESP-NOW sender initialized
CSI callback enabled
RX CSI fragment node is running
Sent CSI frag: node_id=... seq=... frag=.../... offset=... len=... total=... rssi=...
```

如果暂时没有 CSI，则可能看到：

```text
Sent heartbeat: node_id=... seq=...
```

## 9. 推荐启动顺序

推荐启动顺序：

1. 先启动 AP_TX，并确认 AP_TX monitor 正常。
2. 电脑连接 `CSI_AP_TX` Wi-Fi。
3. 电脑运行 `receiver_session.py`。
4. 再 reset 或上电 RX1/RX2/RX3。
5. 观察 RX monitor 是否出现 `Sent CSI frag`。
6. 观察 `receiver_session.py` 中 `csi` 是否持续增加。

如果 30 秒内 `csi=0`：

- 停止当前采集。
- reset RX1/RX2/RX3。
- 检查 AP_TX 是否运行。
- 检查电脑是否连接 `CSI_AP_TX`。
- 检查 ESP32 天线是否靠近金属物体。

## 10. 采集结束后的数据检查

终端类型：普通 PowerShell

进入 PC 目录：

```powershell
cd D:\v2.0.1_ESP32s3_ap_tx_3rx_csi\hello_chain\pc
```

运行基础检查：

```powershell
python check_session.py
```

说明：`check_session.py` 默认检查最新 `sessions/session_*` 目录，也可以手动传入 session 路径。当前脚本内的 `EXPECTED_CSI_LEN = 64` 是早期检查参数；当前 `raw_csi.jsonl` 中单片 `csi_len` 常为 128，重组后样本长度常为 128 或 256，因此看到 expected 64 的 WARN 不一定表示当前采集无效。

运行分片完整性统计。下面命令默认检查最新 session 的 `raw_csi.jsonl`，已修正 `source_mac_count[obj.get("source_mac")] += 1` 的括号问题：

```powershell
@'
import json
from pathlib import Path
from collections import defaultdict, Counter

sessions = sorted(Path("sessions").glob("session_*"))
if not sessions:
    print("No sessions found")
    raise SystemExit

session_dir = sessions[-1]
p = session_dir / "raw_csi.jsonl"

if not p.exists():
    print("raw_csi.jsonl not found:", p)
    raise SystemExit

groups = defaultdict(set)
frag_count_expected = {}
node_frag_packets = Counter()
frag_id_count = Counter()
frag_count_count = Counter()
source_mac_count = Counter()

with p.open("r", encoding="utf-8", errors="ignore") as f:
    for line in f:
        if not line.strip():
            continue
        obj = json.loads(line)
        if obj.get("type") != "csi":
            continue

        node = obj.get("node_id")
        seq = obj.get("seq")
        fid = obj.get("frag_id")
        fcnt = obj.get("frag_count")

        key = (node, seq)
        groups[key].add(fid)
        frag_count_expected[key] = fcnt

        node_frag_packets[node] += 1
        frag_id_count[(node, fid)] += 1
        frag_count_count[fcnt] += 1
        source_mac_count[obj.get("source_mac")] += 1

complete = 0
incomplete = 0
complete_by_node = Counter()
incomplete_by_node = Counter()

for key, got in groups.items():
    node, seq = key
    expected = frag_count_expected.get(key)
    if expected is not None and len(got) == expected:
        complete += 1
        complete_by_node[node] += 1
    else:
        incomplete += 1
        incomplete_by_node[node] += 1

print("session:", session_dir)
print("fragment packets by node:", dict(node_frag_packets))
print("frag_count distribution:", dict(frag_count_count))
print("source_mac:", dict(source_mac_count))
print("samples complete:", complete)
print("samples incomplete:", incomplete)
print("complete by node:", dict(complete_by_node))
print("incomplete by node:", dict(incomplete_by_node))

if complete + incomplete > 0:
    rate = complete / (complete + incomplete) * 100
    print(f"complete rate: {rate:.2f}%")

print("\nfrag_id count by node:")
for k, v in sorted(frag_id_count.items()):
    print(" ", k, v)

print("\nincomplete examples:")
shown = 0
for key, got in groups.items():
    expected = frag_count_expected.get(key)
    if expected is not None and len(got) != expected:
        print(" ", key, "got", sorted(got), "expected", expected)
        shown += 1
        if shown >= 10:
            break
'@ | python
```

分片统计成功示例：

```text
session: sessions\session_20260520_163212
fragment packets by node: {1: 407, 2: 227, 3: 218}
frag_count distribution: {1: 826, 2: 26}
source_mac: {'AC:A7:04:30:B6:E1': 852}
samples complete: 839
samples incomplete: 0
complete by node: {1: 401, 2: 224, 3: 214}
incomplete by node: {}
complete rate: 100.00%
```

## 11. 重组 CSI 分片

终端类型：普通 PowerShell

```powershell
cd D:\v2.0.1_ESP32s3_ap_tx_3rx_csi\hello_chain\pc
python reassemble_csi.py
```

输出：

```text
raw_csi_reassembled.jsonl
reassemble_report.json
```

成功示例：

```text
total_frag_packets: 852
total_sample_groups: 839
complete_samples: 839
incomplete_samples: 0
complete_by_node: {1: 401, 2: 224, 3: 214}
duplicate_frags: 0
```

当前代码逻辑：`reassemble_csi.py` 读取 `raw_csi.jsonl`，按 `(node_id, seq)` 分组，要求 `frag_id` 从 0 到 `frag_count - 1` 全部存在，按 `frag_id` 顺序拼接 `csi`，并丢弃 incomplete sample。

## 12. 生成固定长度 CSI

由于实际重组后的 `csi_len` 可能混合出现 128 和 256：

```text
csi_len: {128: 826, 256: 13}
```

后续训练需要统一输入长度，因此使用 `make_fixed_csi.py` 生成 `fixed128`。

终端类型：普通 PowerShell

```powershell
cd D:\v2.0.1_ESP32s3_ap_tx_3rx_csi\hello_chain\pc
python make_fixed_csi.py
```

输出：

```text
raw_csi_fixed128.jsonl
fixed128_report.json
```

规则：

- 如果 CSI 长度 `>= 128`，截取前 128。
- 如果 CSI 长度 `< 128`，补 0 到 128。

推荐后续训练优先使用：

```text
raw_csi_fixed128.jsonl
```

## 13. 提取窗口特征 CSV

终端类型：普通 PowerShell

```powershell
cd D:\v2.0.1_ESP32s3_ap_tx_3rx_csi\hello_chain\pc
python extract_features.py
```

输出：

```text
features.csv
```

当前 `extract_features.py` 实际读取：

```text
raw_csi.jsonl
```

也就是说，当前特征提取基于 AP_TX 转发到 PC 的原始 CSI fragment，而不是 `raw_csi_reassembled.jsonl` 或 `raw_csi_fixed128.jsonl`。如果后续特征用于训练，建议把输入改为 `raw_csi_fixed128.jsonl` 或至少改为 `raw_csi_reassembled.jsonl`，以避免同一个 CSI sample 的不同 fragment 被当作独立样本。

## 14. 实时绘图

终端类型：普通 PowerShell

运行实时图前，需要关闭 `receiver_session.py`，因为两个 Python 程序不能同时监听 UDP 5005。

```powershell
cd D:\v2.0.1_ESP32s3_ap_tx_3rx_csi\hello_chain\pc
python plot_live_csi.py
```

功能：

- 监听 UDP 5005。
- 只解析 `type=csi`。
- 绘制两张图：CSI 幅度变化、CSI 相位变化。
- 三条曲线分别代表 RX1、RX2、RX3。

当前代码中，CSI int8 按 `[imag0, real0, imag1, real1, ...]` 转换为复数；幅度为所有复数子载波幅度均值，相位为圆均值。

实时图断开不一定是绘图问题，可能是对应 RX 最近没有采到 CSI。判断方法：

- 如果 RX monitor 也没有 `Sent CSI frag`，说明采集端没有 CSI。
- 如果 RX monitor 有 `Sent CSI frag`，但图没有曲线，排查 UDP/绘图端。

## 15. 判断 CSI 是否正确采集

有效采集 checklist：

- `raw_csi.jsonl` 有 `type=csi`。
- `source_mac` 为 `AC:A7:04:30:B6:E1`。
- `node_id` 1/2/3 都有数据。
- `csi_len` 或 `total_csi_len` 合理。
- `rssi` 合理，一般在 -30 到 -80 dBm。
- `csi` 数组不是全 0。
- 分片完整率高，例如 `complete rate >= 90%`，理想 `>= 95%`。
- `reassemble_csi.py` 后有 `raw_csi_reassembled.jsonl`。
- `make_fixed_csi.py` 后有 `raw_csi_fixed128.jsonl`。
- 移动人体、遮挡路径、移动板子时 CSI 幅度/相位会变化。
- 关闭 AP_TX 后，`type=csi` 应该停止，只剩 heartbeat 或无数据。

无效采集表现：

- 只有 heartbeat，没有 csi。
- `source_mac` 混入大量非 AP_TX。
- 只有某一个 node 有数据。
- 分片 incomplete 很多。
- `csi` 数组全 0。
- `csi_len` 异常。

## 16. 问题排查记录

### 16.1 旧方案电脑收不到 UDP

现象：RX 直接 UDP 发电脑，但电脑 Python 监听 UDP 5005 没输出。

判断：问题不一定在 CSI，而在 RX -> PC UDP 链路。旧方案依赖 SoftAP 下 STA-to-STA 转发、电脑 IP、防火墙、Python bind 地址等因素。

修改：改为 `RX -> ESP-NOW -> AP_TX -> UDP -> PC`。

结果：AP_TX 统一转发后，链路可控，调试更简单。

### 16.2 AP_TX 使用广播 192.168.4.255 时电脑收不到

现象：AP_TX monitor 有 `Forwarded UDP`，但电脑 Python 没打印。

判断：RX -> AP_TX 已通，AP_TX -> PC UDP 不通。Windows 可能不接收广播包或被防火墙阻止。

修改：把 AP_TX UDP 目标改为电脑实际 IP，例如 `192.168.4.2`；Python 绑定 `0.0.0.0:5005`；必要时放行 Windows 防火墙 UDP 5005。

结果：定向发送到电脑 IPv4 后，AP_TX 转发链路更可控。

### 16.3 AP_TX_MAC defined but not used

现象：ESP-IDF v6.0 build 报错：

```text
AP_TX_MAC defined but not used [-Werror=unused-const-variable=]
```

原因：当 `USE_AP_MAC_FILTER=0` 时，`AP_TX_MAC` 未被使用；ESP-IDF v6.0 将 warning 当 error。

修改：为 `AP_TX_MAC` 添加：

```c
__attribute__((unused))
```

当前 RX 代码中已经采用该写法。

### 16.4 esp_wifi_set_csi_config ESP_FAIL

现象：RX 运行时报：

```text
ESP_ERROR_CHECK failed
expression: esp_wifi_set_csi_config(&csi_config)
```

判断：CSI 配置失败导致 abort。

修改：在 `wifi_init_sta_fixed_channel()` 中设置：

```c
cfg.csi_enable = 1;
```

并把：

```c
ESP_ERROR_CHECK(esp_wifi_set_csi_config(&csi_config));
```

改为 `esp_err_t` 返回值判断，失败时只打印错误，不 abort。当前代码中如果 `esp_wifi_set_csi_config()` 失败，会打印 `CSI disabled, heartbeat will continue.`。

### 16.5 只有 heartbeat 没有 csi

现象：PC 收到 heartbeat，但 `csi=0`。

判断：ESP-NOW 和 UDP 链路通，但 CSI callback 没有触发，或 AP MAC 过滤条件下没有 AP_TX 数据包。

排查：

- AP_TX 是否运行。
- RX 是否固定 `channel=6`。
- AP_TX MAC 是否填对。
- `USE_AP_MAC_FILTER` 是否开启。
- 节点是否靠近金属。
- AP_TX 是否稳定产生 Wi-Fi 包。

### 16.6 不开 MAC 过滤时 source_mac 很多

现象：CSI 很多，但 `source_mac` 包括很多非 AP_TX MAC。

原因：RX 在 promiscuous/CSI 模式下会采到周围同信道 Wi-Fi 设备、电脑或其他 ESP32 的包。

修改：打印 AP_TX AP MAC 和 STA MAC，确认 AP MAC 为 `AC:A7:04:30:B6:E1`；RX 开启 MAC 过滤，只保留 AP_TX AP MAC。

### 16.7 AP MAC 与 STA MAC 判断

实际结果：

```text
AP MAC:  AC:A7:04:30:B6:E1
STA MAC: AC:A7:04:30:B6:E0
```

结论：正式过滤使用 AP MAC：

```text
AC:A7:04:30:B6:E1
```

### 16.8 有时 csi 很多，有时全 heartbeat

现象：一次 `csi=0 heartbeat=61`，另一次 `csi=198 heartbeat=2`。

判断：系统可以采 CSI，但 CSI 触发不稳定，受启动顺序、AP_TX 发包、节点位置、金属环境影响。

修改：固定启动顺序为 `AP_TX -> PC receiver -> reset RX`；如果 30 秒 `csi=0`，停止并 reset RX；远离金属；AP_TX 增加周期性 UDP `sensing_ping`。

结果：当前 `ap_tx_anchor/main/main.c` 已启用 `UDP_SENSING_PORT=5006`，每 20 ms 发送一次 sensing ping。

### 16.9 金属导致 CSI 不稳定

现象：ESP32 靠近金属时更容易不发送 CSI，远离金属后更稳定。

解释：金属会强反射 2.4 GHz 信号，导致多径、深衰落、天线近场扰动，影响 ESP32 PCB 天线效率和 CSI 稳定性。

建议：

- ESP32 天线端远离金属 30 到 50 cm。
- 不要放在金属支架、金属桌腿、电脑外壳旁边。
- 使用纸盒、塑料、亚克力支架。

### 16.10 384 字节分片失败

现象：使用 384/160 等较长 CSI 分片时：

```text
samples complete: 0
samples incomplete: 461
```

判断：三 RX 同时 ESP-NOW 分片回传压力过大，每个样本 3 片，任何一片丢失都会导致样本不完整。

修改：退回更保守参数：

```text
192/96/2片 + 随机延时80ms
```

结果：

```text
complete_samples=909
incomplete_samples=32
完整率约 96.6%
```

### 16.11 256/128 参数测试成功

现象：最终测试：

```text
fragment packets by node: {1: 407, 2: 227, 3: 218}
frag_count distribution: {1: 826, 2: 26}
source_mac: {'AC:A7:04:30:B6:E1': 852}
samples complete: 839
samples incomplete: 0
complete rate: 100.00%
```

重组结果：

```text
complete_samples: 839
incomplete_samples: 0
complete_by_node: {1: 401, 2: 224, 3: 214}
duplicate_frags: 0
```

实际重组长度：

```text
csi_len: {128: 826, 256: 13}
```

结论：当前系统支持最长 256 int8，但多数 CSI callback 实际返回 128 int8；因此后续训练先统一 `fixed128`。
