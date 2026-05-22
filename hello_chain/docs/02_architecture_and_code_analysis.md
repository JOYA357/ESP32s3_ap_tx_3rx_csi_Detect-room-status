# ESP32-S3 三 RX CSI 系统技术架构与代码分析

> 说明：当前仓库检查时 `hello_chain` 下原本没有 `docs` 目录；若在新环境中手工整理本文档，需要先创建 `docs` 目录，再放置本文档。

## 1. 总体技术架构

系统组成：

- AP_TX：ESP32-S3，SoftAP + ESP-NOW 接收 + UDP 转发。
- RX1/RX2/RX3：ESP32-S3，CSI callback + ESP-NOW 分片发送。
- PC：Python UDP 接收、JSONL 保存、分片重组、固定长度生成、特征提取、实时绘图。

ASCII 架构图：

```text
AP_TX SoftAP / Sensing Anchor
  -> Wi-Fi frames on channel 6
      -> RX1/RX2/RX3 capture CSI/RSSI

RX1/RX2/RX3
  -> ESP-NOW fragmented CSI
      -> AP_TX
          -> UDP 5005 JSONL
              -> PC receiver_session.py
                  -> raw_all.jsonl
                  -> raw_csi.jsonl
                  -> heartbeat.jsonl
                  -> metadata.json
                  -> reassemble_csi.py
                  -> raw_csi_reassembled.jsonl
                  -> make_fixed_csi.py
                  -> raw_csi_fixed128.jsonl
                  -> extract_features.py
                  -> features.csv
```

## 2. 数据发送链路

完整数据发送流程：

1. AP_TX 开启 SoftAP，固定 channel 6。
2. RX 固定同一 channel 6。
3. RX 进入 promiscuous + CSI 模式。
4. RX 的 `csi_rx_cb` 被 Wi-Fi 包触发。
5. `csi_rx_cb` 读取 `info->mac`、`info->rx_ctrl.rssi`、`info->rx_ctrl.channel`、`info->buf`、`info->len`。
6. RX 判断 `source_mac` 是否等于 AP_TX AP MAC。
7. RX 将 CSI 保存到 `csi_record_t`。
8. `send_packet_task` 从 queue 中取出 `csi_record_t`。
9. 将 CSI 按 `CSI_FRAG_DATA_LEN` 分片。
10. 每个 fragment 使用 ESP-NOW 发送给 AP_TX。
11. 每个 RX 发送前加入随机延时，分片之间也加入随机间隔。
12. AP_TX 的 `espnow_recv_cb` 接收数据。
13. AP_TX 将数据放入 FreeRTOS queue。
14. `udp_forward_task` 从 queue 取出数据。
15. AP_TX 解析 `csi_frag_packet_t`。
16. AP_TX 将 fragment 转为 JSON。
17. AP_TX 使用 UDP `sendto()` 发给 PC。
18. PC `receiver_session.py` 监听 UDP 5005。
19. PC 保存 JSONL。
20. PC 后处理重组分片和固定长度。

## 3. 技术栈

固件端：

- ESP-IDF v6.0。
- ESP32-S3。
- C。
- FreeRTOS task。
- FreeRTOS queue。
- NVS flash。
- `esp_event`。
- `esp_netif`。
- `esp_wifi`。
- ESP-NOW。
- Wi-Fi CSI API。
- lwIP socket UDP。
- `esp_timer`。
- `esp_random`。
- `ESP_LOG`。

电脑端：

- Python。
- `socket`。
- `json` / JSONL。
- `pathlib`。
- `datetime`。
- `csv`。
- `collections.Counter`。
- `collections.defaultdict`。
- `numpy`。
- `matplotlib`。
- `threading`。
- `queue`。
- `deque`。
- `FuncAnimation`。

## 4. AP_TX 固件代码分析

AP_TX 固件入口位于 `ap_tx_anchor/main/main.c`。当前 AP_TX 的角色是 SoftAP sensing anchor、ESP-NOW 接收端和 UDP 转发端。

### 4.1 nvs_flash_init

`app_main()` 首先调用 `nvs_flash_init()`。NVS 是 Wi-Fi/ESP-NOW 初始化前的必要基础组件。如果遇到 `ESP_ERR_NVS_NO_FREE_PAGES` 或 `ESP_ERR_NVS_NEW_VERSION_FOUND`，代码会擦除 NVS 并重新初始化。

### 4.2 wifi_init_softap

`wifi_init_softap()` 使用的主要接口：

- `esp_netif_init`
- `esp_event_loop_create_default`
- `esp_netif_create_default_wifi_ap`
- `WIFI_INIT_CONFIG_DEFAULT`
- `esp_wifi_init`
- `esp_wifi_set_storage`
- `esp_wifi_set_mode(WIFI_MODE_AP)`
- `esp_wifi_set_config(WIFI_IF_AP, &wifi_config)`
- `esp_wifi_start`
- `esp_wifi_get_mac(WIFI_IF_AP)`
- `esp_wifi_get_mac(WIFI_IF_STA)`

SoftAP 参数：

```text
SSID: CSI_AP_TX
Password: 12345678
Channel: 6
Max connection: 4
Authmode: WPA2_PSK
```

打印 AP MAC 和 STA MAC 的意义：

- AP MAC 用于 RX 过滤 `source_mac`，当前正式值为 `AC:A7:04:30:B6:E1`。
- STA MAC 用于排查 ESP-NOW/接口 MAC，当前确认值为 `AC:A7:04:30:B6:E0`。

### 4.3 espnow_init

`espnow_init()` 使用的主要接口：

- `esp_now_init`
- `esp_now_register_recv_cb`
- `esp_now_add_peer`

AP_TX 作为 ESP-NOW 接收端，注册 `espnow_recv_cb`，并添加 broadcast peer。当前 peer 配置为：

```c
peer.channel = WIFI_CHANNEL;
peer.ifidx = WIFI_IF_AP;
peer.encrypt = false;
```

### 4.4 espnow_recv_cb

`espnow_recv_cb()` 是 ESP-NOW 接收回调。回调里不做 JSON 拼接、UDP 发送等重处理，只将收到的 `src_addr`、数据长度和数据内容复制到 `espnow_rx_item_t`，再放入 `s_rx_queue`。

这样可以避免在回调上下文中阻塞，真正的解析和转发由 `udp_forward_task` 异步完成。

### 4.5 udp_forward_task

`udp_forward_task()` 的主要职责：

- 创建 UDP socket。
- 目标为 `UDP_PC_IP:UDP_PORT`，当前代码为 `192.168.4.2:5005`。
- 从 `s_rx_queue` 取 ESP-NOW 数据。
- 判断长度是否等于 `sizeof(csi_frag_packet_t)`。
- 根据 `pkt_type` 区分 heartbeat / CSI fragment。
- 将数据封装为 JSON。
- 使用 `sendto()` 发给电脑。
- 日志输出 `Forwarded UDP: ...`。

输出 JSON 类型包括：

- `type=csi`
- `type=heartbeat`
- `type=unknown_packet`
- `type=raw`

### 4.6 udp_sensing_task

当前代码存在并启用了 `udp_sensing_task()`：

```c
#define ENABLE_UDP_SENSING       1
#define UDP_SENSING_PORT         5006
#define UDP_SENSING_INTERVAL_MS  20
```

该任务主动向 PC 的 UDP 5006 端口发送 `sensing_ping:<seq>`。目的不是保存训练数据，而是让 AP_TX SoftAP 侧持续产生 Wi-Fi 数据帧，提高 RX 采到 AP_TX CSI 的稳定性。

### 4.7 append_csi_array

`append_csi_array()` 将 `int8_t` CSI fragment 转成 JSON 数组字符串，例如：

```json
"csi":[-3,10,4,-8]
```

该函数直接在 AP_TX 的 JSON 字符串缓冲区中追加数组内容，避免额外动态内存分配。

## 5. RX 固件代码分析

RX 固件入口分别位于：

- `rx1_hello/main/main.c`
- `rx2_hello/main/main.c`
- `rx3_hello/main/main.c`

三份代码当前基本一致，主要差异是 `NODE_ID` 分别为 1、2、3。

### 5.1 主要宏定义

`NODE_ID`：RX 节点 ID，RX1=1，RX2=2，RX3=3。

`WIFI_CHANNEL`：固定为 6，与 AP_TX SoftAP 保持一致。

`MAGIC_WORD`：自定义数据包识别字，当前为 `0x43484953`。

`PKT_TYPE_HEARTBEAT`：表示 RX 存活，但当前没有 CSI。

`PKT_TYPE_CSI_FRAG`：表示 CSI 分片。

`CSI_FULL_MAX_LEN`：完整 CSI 最大保存长度，当前为 256。

`CSI_FRAG_DATA_LEN`：每片 CSI 长度，当前为 128。

`RX_RANDOM_DELAY_MAX_MS`：发送前随机延时，当前为 100 ms，用于减少多 RX 冲突。

`RX_FRAG_GAP_MIN_MS` / `RX_FRAG_GAP_RANDOM_MS`：分片之间的固定最小间隔和随机附加间隔，当前为 12 ms 和 25 ms。

`HEARTBEAT_TIMEOUT_MS`：没有 CSI 时多久发送 heartbeat，当前为 10000 ms。

`USE_AP_MAC_FILTER`：是否启用 AP_TX MAC 过滤，当前为 1。

`AP_TX_MAC`：正式过滤 MAC，当前为 `AC:A7:04:30:B6:E1`，代码中加了 `__attribute__((unused))` 以兼容关闭过滤时的编译检查。

### 5.2 wifi_init_sta_fixed_channel

`wifi_init_sta_fixed_channel()` 使用的主要接口：

- `esp_netif_init`
- `esp_event_loop_create_default`
- `esp_netif_create_default_wifi_sta`
- `WIFI_INIT_CONFIG_DEFAULT`
- `cfg.csi_enable = 1`
- `esp_wifi_init`
- `esp_wifi_set_storage`
- `esp_wifi_set_mode(WIFI_MODE_STA)`
- `esp_wifi_start`
- `esp_wifi_set_channel(WIFI_CHANNEL, WIFI_SECOND_CHAN_NONE)`
- `esp_wifi_set_promiscuous(true)`
- `esp_wifi_get_mac(WIFI_IF_STA)`

RX 不连接外部路由器，也不需要知道电脑 IP。它固定在 channel 6，并开启 promiscuous，用于接收 AP_TX Wi-Fi 帧并触发 CSI callback。

### 5.3 csi_init

`csi_init()` 使用的主要接口：

- `esp_wifi_set_csi_rx_cb`
- `esp_wifi_set_csi_config`
- `esp_wifi_set_csi(true)`

当前 CSI config：

```c
.lltf_en = true
.htltf_en = true
.stbc_htltf2_en = false
.ltf_merge_en = false
.channel_filter_en = false
.manu_scale = false
.shift = 0
```

曾经 `esp_wifi_set_csi_config()` 失败会触发 `ESP_ERROR_CHECK` abort。当前代码已改为返回值判断，失败时打印错误并保留 heartbeat 发送能力。

### 5.4 csi_rx_cb

`csi_rx_cb()` 是 RX 端 CSI 采集核心回调。处理流程：

- 检查 `info`、`info->buf`、`info->len`。
- 如果开启 `USE_AP_MAC_FILTER`，判断 `info->mac` 是否等于 `AP_TX_MAC`。
- 读取 `esp_timer_get_time()` 作为采集时间戳。
- 复制 `source_mac`。
- 读取 `info->rx_ctrl.rssi`。
- 读取 `info->rx_ctrl.channel`。
- 最多复制 `CSI_FULL_MAX_LEN` 字节 CSI。
- 将 `csi_record_t` 放入 FreeRTOS queue。

回调内不做 ESP-NOW 发送，避免阻塞 Wi-Fi/CSI 回调。

### 5.5 espnow_init_sender

`espnow_init_sender()` 调用 `esp_now_init()`，添加 broadcast peer，使用 `WIFI_IF_STA`，并设置 `encrypt=false`。RX 通过 ESP-NOW broadcast 将 heartbeat 和 CSI fragment 发给 AP_TX。

### 5.6 send_packet_task

`send_packet_task()` 从 `s_csi_queue` 读取 `csi_record_t`：

- 如果在 `HEARTBEAT_TIMEOUT_MS` 内读到 CSI，则调用 `send_csi_fragments()`。
- 如果超时没有 CSI，则调用 `send_heartbeat()`。

heartbeat 用于判断 RX 节点仍在线，也能帮助区分“链路不通”和“链路通但没有 CSI”。

### 5.7 send_csi_fragments

`send_csi_fragments()` 的处理逻辑：

- 每个完整 CSI sample 分配一个 `seq`。
- 根据 `total_csi_len` 和 `CSI_FRAG_DATA_LEN` 计算 `frag_count`。
- 发送前执行 `random_delay_ms(RX_RANDOM_DELAY_MAX_MS)`。
- 每片填充 `frag_id`、`frag_count`、`frag_offset`、`frag_len`、`total_csi_len` 和 `csi_data`。
- 使用 `esp_now_send()` 发送。
- 分片之间执行 `RX_FRAG_GAP_MIN_MS + random(0..RX_FRAG_GAP_RANDOM_MS)` 的延时。

### 5.8 random delay 的意义

三个 RX 可能在同一时间被 AP_TX 的 Wi-Fi 帧触发 CSI callback。如果三个 RX 同时 ESP-NOW 发送，会产生空口竞争和丢包。随机延时让不同 RX 的发送时间错开，分片间隔则降低连续大包造成的冲突概率，从而提高样本分片完整率。

## 6. 数据结构分析

`csi_frag_packet_t` 是 RX 通过 ESP-NOW 发给 AP_TX 的核心结构。

`magic`：识别自定义包，避免误解析其他 ESP-NOW 数据。

`pkt_type`：heartbeat 或 CSI fragment。

`node_id`：RX 节点 ID。

`seq`：同一个完整 CSI sample 的所有 fragment 使用同一个 `seq`。

`timestamp_us`：RX 采集时间戳，来自 `esp_timer_get_time()`。

`source_mac`：触发 CSI 的 Wi-Fi 源 MAC，正式采集应为 AP_TX AP MAC。

`rssi`：触发 CSI 的包 RSSI。

`channel`：Wi-Fi channel。

`total_csi_len`：完整 CSI 长度。

`frag_id`：当前分片编号，从 0 开始。

`frag_count`：该 sample 总分片数。

`frag_offset`：当前分片在完整 CSI 中的偏移。

`frag_len`：当前分片有效长度。

`csi_data`：当前分片的 CSI int8 数组。

## 7. JSONL 数据格式

heartbeat JSON 示例：

```json
{
  "type": "heartbeat",
  "node_id": 1,
  "seq": 10,
  "timestamp_us": 12345678,
  "rx_mac": "...",
  "source_mac": "..."
}
```

CSI fragment JSON 示例：

```json
{
  "type": "csi",
  "node_id": 1,
  "seq": 10,
  "timestamp_us": 12345678,
  "rx_mac": "...",
  "source_mac": "AC:A7:04:30:B6:E1",
  "rssi": -56,
  "channel": 6,
  "total_csi_len": 256,
  "frag_id": 0,
  "frag_count": 2,
  "frag_offset": 0,
  "frag_len": 128,
  "csi_len": 128,
  "csi": [...]
}
```

reassembled JSON 示例：

```json
{
  "type": "csi_reassembled",
  "node_id": 1,
  "seq": 10,
  "timestamp_us": 12345678,
  "source_mac": "AC:A7:04:30:B6:E1",
  "rssi": -56,
  "channel": 6,
  "total_csi_len": 128,
  "csi_len": 128,
  "csi": [...]
}
```

fixed128 JSON 示例：

```json
{
  "type": "csi_fixed",
  "node_id": 1,
  "seq": 10,
  "csi_original_len": 128,
  "csi_len": 128,
  "csi": [...]
}
```

实际由 `receiver_session.py` 保存的记录还会追加 `_pc_time_ms`、`_pc_iso`、`_udp_from_ip`、`_udp_from_port`、`_session_id`。

## 8. PC 端脚本分析

### 8.1 receiver_session.py

`receiver_session.py` 的功能：

- 监听 UDP `0.0.0.0:5005`。
- 自动创建 `sessions/session_xxx`。
- 写 `raw_all.jsonl`。
- 写 `raw_csi.jsonl`。
- 写 `heartbeat.jsonl`。
- 写 `metadata.json`。
- 给每条记录添加 `_pc_time_ms`、`_pc_iso`、`_udp_from_ip`、`_udp_from_port`、`_session_id`。
- 实时打印 `all/csi/heartbeat/bad_json/rate`。

代码差异说明：当前 `metadata.json` 中的 `csi_len_expected` 来自脚本常量 `CSI_LEN_EXPECTED = 64`，这是早期元数据字段；当前数据处理推荐以后处理生成的 `fixed128` 为准。

### 8.2 check_session.py

`check_session.py` 的功能：

- 统计 `type_count`。
- 统计 `node_id`。
- 统计 `source_mac`。
- 统计 `csi_len`。
- 检查 node 1/2/3 是否都有数据。
- 检查 `source_mac` 是否为 AP_TX。
- 检查 CSI 前 8 个值是否有变化。
- 输出 `PASS_BASIC` 或 `FAIL`。

代码差异说明：当前脚本内 `EXPECTED_CSI_LEN = 64`。对于当前 `256/128` 分片方案，如果出现 expected 64 not found 的 WARN，需要结合 `raw_csi.jsonl`、重组报告和 fixed128 报告一起判断。

### 8.3 reassemble_csi.py

`reassemble_csi.py` 的功能：

- 读取 `raw_csi.jsonl`。
- 按 `node_id + seq` 分组。
- 收集 `frag_id`。
- 判断 `frag_id` 是否完整。
- 按 `frag_id` 拼接 `csi`。
- 输出 `raw_csi_reassembled.jsonl`。
- 输出 `reassemble_report.json`。
- 丢弃 incomplete samples。

当前脚本会保留源记录中的 `rx_mac`、`source_mac`、`rssi`、`channel`、`_session_id`、`_pc_time_ms`、`_pc_iso` 等信息。

### 8.4 make_fixed_csi.py

`make_fixed_csi.py` 的功能：

- 读取 `raw_csi_reassembled.jsonl`。
- 将每条 CSI 统一为 `FIXED_LEN=128`。
- 长于 128 则截断。
- 短于 128 则补 0。
- 输出 `raw_csi_fixed128.jsonl`。
- 输出 `fixed128_report.json`。

后续训练建议优先使用：

```text
sessions/session_xxx/raw_csi_fixed128.jsonl
```

### 8.5 extract_features.py

`extract_features.py` 的功能：

- 当前读取 `raw_csi.jsonl`。
- 按窗口聚合，当前 `WINDOW_MS=2000`。
- 按 `node_id + window_id` 分组。
- 输出 `features.csv`。

输出特征包括：

- `packet_count`
- `rssi_mean`
- `rssi_std`
- `rssi_min`
- `rssi_max`
- `csi_len_mean`
- `csi_raw_mean`
- `csi_raw_std`
- `csi_abs_mean`
- `csi_abs_std`
- `csi_energy`
- `source_mac`

注意：因为当前脚本读取的是原始 fragment 文件，所以一个完整 CSI sample 的多个 fragment 可能被当成多条记录参与窗口统计。

### 8.6 plot_live_csi.py

`plot_live_csi.py` 的功能：

- 监听 UDP 5005。
- 只处理 `type=csi`。
- 按 `node_id` 分三条曲线。
- 将 CSI int8 按 `imag, real` 组成复数。
- 幅度 = `abs(complex CSI)` 的均值。
- 相位 = `angle` 的圆均值。
- 使用 `matplotlib FuncAnimation`。
- 绘制两张实时图：CSI amplitude、CSI phase。

运行前需要关闭 `receiver_session.py`，因为两个程序不能同时绑定 UDP 5005。

## 9. 当前实验结果总结

早期 384 分片结果：

```text
samples complete: 0
samples incomplete: 461
```

结论：384 太激进，三 RX 同时回传时分片丢失严重。

192/96/2片结果：

```text
fragment packets by node: {1: 1202, 2: 577, 3: 71}
frag_count distribution: {2: 1850}
source_mac: {'AC:A7:04:30:B6:E1': 1850}
samples complete: 909
samples incomplete: 32
complete rate ≈ 96.6%
```

结论：192/96 可用。

256/128 结果：

```text
fragment packets by node: {1: 407, 2: 227, 3: 218}
frag_count distribution: {1: 826, 2: 26}
source_mac: {'AC:A7:04:30:B6:E1': 852}
samples complete: 839
samples incomplete: 0
complete rate: 100.00%
```

重组后：

```text
csi_len: {128: 826, 256: 13}
node_count: {1: 401, 2: 224, 3: 214}
```

当前 `reassemble_report.json` 中按样本组统计的结果：

```text
total_frag_packets: 852
total_sample_groups: 839
complete_samples: 839
incomplete_samples: 0
complete_by_node: {1: 401, 2: 224, 3: 214}
duplicate_frags: 0
frag_count_distribution: {1: 826, 2: 13}
```

结论：

```text
当前推荐稳定版本：
CSI_FULL_MAX_LEN=256
CSI_FRAG_DATA_LEN=128
```

但实际多数 CSI callback 返回 128 int8，因此训练前使用 `fixed128` 更稳定。

## 10. 当前结论

当前系统已经实现：

- 无外部网关。
- AP_TX SoftAP。
- 三 RX CSI/RSSI 采集。
- AP_TX MAC 过滤。
- RX ESP-NOW 分片回传。
- AP_TX UDP 转发。
- PC JSONL 保存。
- CSI 分片重组。
- 固定长度 CSI 生成。
- 窗口特征 CSV 提取。
- 实时幅度/相位绘图。

当前最稳定训练数据来源：

```text
sessions/session_xxx/raw_csi_fixed128.jsonl
```
