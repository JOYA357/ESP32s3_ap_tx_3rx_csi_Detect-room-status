#include <stdio.h>
#include <string.h>
#include <inttypes.h>
#include <stdlib.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"

#include "esp_log.h"
#include "esp_err.h"
#include "esp_timer.h"
#include "esp_mac.h"
#include "esp_random.h"
#include "nvs_flash.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "esp_now.h"

#define NODE_ID                  1
#define WIFI_CHANNEL             6

#define MAGIC_WORD               0x43484953
#define PKT_TYPE_HEARTBEAT       1
#define PKT_TYPE_CSI_FRAG        3

/*
 * 完整 CSI 最大保留长度。
 * 384 个 int8 大约等于 192 个 I/Q 复数分量的原始字节。
 * 如果链路不稳，可以先降到 256。
 */
#define CSI_FULL_MAX_LEN         256

/*
 * 每个 ESP-NOW 分片携带的 CSI 字节数。
 * 160 比较安全，整个 ESP-NOW payload 小于 250 字节。
 */
#define CSI_FRAG_DATA_LEN        128

/*
 * 三个 RX 同时回传时加入随机延时，减少 ESP-NOW 碰撞。
 */
#define RX_RANDOM_DELAY_MAX_MS   100
#define RX_FRAG_GAP_MIN_MS      12
#define RX_FRAG_GAP_RANDOM_MS   25

#define HEARTBEAT_TIMEOUT_MS     10000

#define USE_AP_MAC_FILTER        1

static const uint8_t AP_TX_MAC[6] __attribute__((unused)) = {
    0xAC, 0xA7, 0x04, 0x30, 0xB6, 0xE1
};

static const char *TAG = "RX_CSI_NODE";

static uint8_t s_broadcast_mac[6] = {0xff, 0xff, 0xff, 0xff, 0xff, 0xff};
static uint8_t s_self_mac[6] = {0};

static QueueHandle_t s_csi_queue = NULL;

typedef struct __attribute__((packed)) {
    uint32_t magic;
    uint8_t pkt_type;
    uint8_t node_id;
    uint32_t seq;
    int64_t timestamp_us;
    uint8_t source_mac[6];
    int8_t rssi;
    uint8_t channel;
    uint16_t total_csi_len;
    uint8_t frag_id;
    uint8_t frag_count;
    uint16_t frag_offset;
    uint8_t frag_len;
    int8_t csi_data[CSI_FRAG_DATA_LEN];
} csi_frag_packet_t;

typedef struct __attribute__((packed)) {
    uint32_t magic;
    uint8_t pkt_type;
    uint8_t node_id;
    uint32_t seq;
    int64_t timestamp_us;
    uint8_t source_mac[6];
    int8_t rssi;
    uint8_t channel;
    uint16_t total_csi_len;
    uint8_t frag_id;
    uint8_t frag_count;
    uint16_t frag_offset;
    uint8_t frag_len;
    int8_t csi_data[CSI_FRAG_DATA_LEN];
} heartbeat_packet_t;

typedef struct {
    int64_t timestamp_us;
    uint8_t source_mac[6];
    int8_t rssi;
    uint8_t channel;
    uint16_t total_csi_len;
    int8_t csi_data[CSI_FULL_MAX_LEN];
} csi_record_t;

static bool mac_equal(const uint8_t *a, const uint8_t *b)
{
    return memcmp(a, b, 6) == 0;
}

static void wifi_init_sta_fixed_channel(void)
{
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());

    esp_netif_t *sta_netif = esp_netif_create_default_wifi_sta();
    assert(sta_netif);

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    cfg.csi_enable = 1;
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));

    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_start());

    ESP_ERROR_CHECK(esp_wifi_set_channel(WIFI_CHANNEL, WIFI_SECOND_CHAN_NONE));
    ESP_ERROR_CHECK(esp_wifi_set_promiscuous(true));

    ESP_ERROR_CHECK(esp_wifi_get_mac(WIFI_IF_STA, s_self_mac));

    ESP_LOGI(TAG, "RX node started");
    ESP_LOGI(TAG, "NODE_ID: %d", NODE_ID);
    ESP_LOGI(TAG, "CHANNEL: %d", WIFI_CHANNEL);
    ESP_LOGI(TAG, "STA MAC: %02X:%02X:%02X:%02X:%02X:%02X",
             s_self_mac[0], s_self_mac[1], s_self_mac[2],
             s_self_mac[3], s_self_mac[4], s_self_mac[5]);
}

static void csi_rx_cb(void *ctx, wifi_csi_info_t *info)
{
    if (!info || !info->buf || info->len <= 0) {
        return;
    }

#if USE_AP_MAC_FILTER
    if (!mac_equal(info->mac, AP_TX_MAC)) {
        return;
    }
#endif

    csi_record_t rec = {0};

    rec.timestamp_us = esp_timer_get_time();
    memcpy(rec.source_mac, info->mac, 6);
    rec.rssi = info->rx_ctrl.rssi;
    rec.channel = info->rx_ctrl.channel;

    int copy_len = info->len;
    if (copy_len > CSI_FULL_MAX_LEN) {
        copy_len = CSI_FULL_MAX_LEN;
    }

    rec.total_csi_len = copy_len;
    memcpy(rec.csi_data, info->buf, copy_len);

    if (s_csi_queue) {
        /*
         * 队列满时丢弃最新数据，避免 callback 阻塞。
         * 后续如果需要可改成 xQueueOverwrite 或统计 drop_count。
         */
        xQueueSend(s_csi_queue, &rec, 0);
    }
}

static void csi_init(void)
{
    wifi_csi_config_t csi_config = {
        .lltf_en = true,
        .htltf_en = true,
        .stbc_htltf2_en = false,
        .ltf_merge_en = false,
        .channel_filter_en = false,
        .manu_scale = false,
        .shift = 0,
    };

    ESP_ERROR_CHECK(esp_wifi_set_csi_rx_cb(csi_rx_cb, NULL));

    esp_err_t csi_cfg_ret = esp_wifi_set_csi_config(&csi_config);
    if (csi_cfg_ret != ESP_OK) {
        ESP_LOGE(TAG, "esp_wifi_set_csi_config failed: %s", esp_err_to_name(csi_cfg_ret));
        ESP_LOGE(TAG, "CSI disabled, heartbeat will continue.");
        return;
    }

    esp_err_t csi_en_ret = esp_wifi_set_csi(true);
    if (csi_en_ret != ESP_OK) {
        ESP_LOGE(TAG, "esp_wifi_set_csi(true) failed: %s", esp_err_to_name(csi_en_ret));
        return;
    }

    ESP_LOGI(TAG, "CSI callback enabled");
}

static void espnow_init_sender(void)
{
    ESP_ERROR_CHECK(esp_now_init());

    esp_now_peer_info_t peer = {0};
    memcpy(peer.peer_addr, s_broadcast_mac, 6);
    peer.channel = WIFI_CHANNEL;
    peer.ifidx = WIFI_IF_STA;
    peer.encrypt = false;

    esp_err_t ret = esp_now_add_peer(&peer);
    if (ret != ESP_OK && ret != ESP_ERR_ESPNOW_EXIST) {
        ESP_ERROR_CHECK(ret);
    }

    ESP_LOGI(TAG, "ESP-NOW sender initialized");
}

static void random_delay_ms(uint32_t max_ms)
{
    if (max_ms == 0) {
        return;
    }
    uint32_t d = esp_random() % (max_ms + 1);
    vTaskDelay(pdMS_TO_TICKS(d));
}

static void send_heartbeat(uint32_t *seq)
{
    heartbeat_packet_t pkt = {0};

    pkt.magic = MAGIC_WORD;
    pkt.pkt_type = PKT_TYPE_HEARTBEAT;
    pkt.node_id = NODE_ID;
    pkt.seq = (*seq)++;
    pkt.timestamp_us = esp_timer_get_time();
    memcpy(pkt.source_mac, s_self_mac, 6);
    pkt.rssi = 0;
    pkt.channel = WIFI_CHANNEL;
    pkt.total_csi_len = 0;
    pkt.frag_id = 0;
    pkt.frag_count = 1;
    pkt.frag_offset = 0;
    pkt.frag_len = 0;

    random_delay_ms(RX_RANDOM_DELAY_MAX_MS);

    esp_err_t ret = esp_now_send(s_broadcast_mac, (uint8_t *)&pkt, sizeof(pkt));
    if (ret == ESP_OK) {
        ESP_LOGI(TAG, "Sent heartbeat: node_id=%d seq=%" PRIu32, NODE_ID, pkt.seq);
    } else {
        ESP_LOGE(TAG, "esp_now_send heartbeat failed: %s", esp_err_to_name(ret));
    }
}

static void send_csi_fragments(const csi_record_t *rec, uint32_t *seq)
{
    if (!rec || rec->total_csi_len == 0) {
        return;
    }

    uint16_t total_len = rec->total_csi_len;
    uint8_t frag_count = (total_len + CSI_FRAG_DATA_LEN - 1) / CSI_FRAG_DATA_LEN;
    uint32_t sample_seq = (*seq)++;

    /*
     * 每个完整 CSI sample 发送前先随机错峰。
     */
    random_delay_ms(RX_RANDOM_DELAY_MAX_MS);

    for (uint8_t frag_id = 0; frag_id < frag_count; frag_id++) {
        uint16_t offset = frag_id * CSI_FRAG_DATA_LEN;
        uint16_t remain = total_len - offset;
        uint8_t frag_len = remain > CSI_FRAG_DATA_LEN ? CSI_FRAG_DATA_LEN : remain;

        csi_frag_packet_t pkt = {0};

        pkt.magic = MAGIC_WORD;
        pkt.pkt_type = PKT_TYPE_CSI_FRAG;
        pkt.node_id = NODE_ID;
        pkt.seq = sample_seq;
        pkt.timestamp_us = rec->timestamp_us;
        memcpy(pkt.source_mac, rec->source_mac, 6);
        pkt.rssi = rec->rssi;
        pkt.channel = rec->channel;
        pkt.total_csi_len = total_len;
        pkt.frag_id = frag_id;
        pkt.frag_count = frag_count;
        pkt.frag_offset = offset;
        pkt.frag_len = frag_len;
        memcpy(pkt.csi_data, rec->csi_data + offset, frag_len);

        esp_err_t ret = esp_now_send(s_broadcast_mac, (uint8_t *)&pkt, sizeof(pkt));

        if (ret == ESP_OK) {
            ESP_LOGI(TAG,
                     "Sent CSI frag: node_id=%d seq=%" PRIu32 " frag=%u/%u offset=%u len=%u total=%u rssi=%d",
                     NODE_ID, sample_seq, frag_id + 1, frag_count,
                     pkt.frag_offset, pkt.frag_len, pkt.total_csi_len, pkt.rssi);
        } else {
            ESP_LOGE(TAG, "esp_now_send CSI frag failed: %s", esp_err_to_name(ret));
        }

        /*
         * 分片之间也稍微错开，减少连续大包冲突。
         */
        vTaskDelay(pdMS_TO_TICKS(RX_FRAG_GAP_MIN_MS + (esp_random() % (RX_FRAG_GAP_RANDOM_MS + 1))));
    }
}

static void send_packet_task(void *arg)
{
    uint32_t seq = 0;
    csi_record_t rec;

    while (1) {
        if (xQueueReceive(s_csi_queue, &rec, pdMS_TO_TICKS(HEARTBEAT_TIMEOUT_MS)) == pdTRUE) {
            send_csi_fragments(&rec, &seq);
        } else {
            send_heartbeat(&seq);
        }
    }
}

void app_main(void)
{
    esp_err_t ret = nvs_flash_init();
    if (ret == ESP_ERR_NVS_NO_FREE_PAGES || ret == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        ESP_ERROR_CHECK(nvs_flash_init());
    } else {
        ESP_ERROR_CHECK(ret);
    }

    s_csi_queue = xQueueCreate(20, sizeof(csi_record_t));
    assert(s_csi_queue);

    wifi_init_sta_fixed_channel();
    espnow_init_sender();

    /*
     * 给 Wi-Fi/ESP-NOW 一点稳定时间，再开 CSI。
     */
    vTaskDelay(pdMS_TO_TICKS(2000));
    csi_init();

    xTaskCreate(send_packet_task, "send_packet_task", 6144, NULL, 5, NULL);

    ESP_LOGI(TAG, "RX CSI fragment node is running");
}


