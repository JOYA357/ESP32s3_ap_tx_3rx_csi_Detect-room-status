#include <stdio.h>
#include <string.h>
#include <inttypes.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"

#include "esp_log.h"
#include "esp_err.h"
#include "esp_timer.h"
#include "esp_mac.h"
#include "nvs_flash.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "esp_now.h"

#define NODE_ID                1
#define WIFI_CHANNEL           6

#define MAGIC_WORD             0x43484953
#define PKT_TYPE_HEARTBEAT     1
#define PKT_TYPE_CSI           2
#define CSI_DATA_MAX_LEN       64

/*
 * First run with filter disabled.
 * After CSI data is visible on PC, you can set USE_AP_MAC_FILTER to 1
 * and fill AP_TX_MAC with the AP MAC printed by AP_TX monitor.
 */
#define USE_AP_MAC_FILTER      1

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
    uint16_t csi_len;
    int8_t csi_data[CSI_DATA_MAX_LEN];
} wire_packet_t;

static void __attribute__((unused)) mac_to_str(const uint8_t *mac, char *out, size_t out_len)
{
    snprintf(out, out_len, "%02X:%02X:%02X:%02X:%02X:%02X",
             mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
}

static bool __attribute__((unused)) mac_equal(const uint8_t *a, const uint8_t *b)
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

    /*
     * Promiscuous mode helps receive packets on the fixed channel
     * and makes CSI callback easier to trigger in this test stage.
     */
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

    wire_packet_t pkt = {0};

    pkt.magic = MAGIC_WORD;
    pkt.pkt_type = PKT_TYPE_CSI;
    pkt.node_id = NODE_ID;
    pkt.timestamp_us = esp_timer_get_time();

    memcpy(pkt.source_mac, info->mac, 6);

    pkt.rssi = info->rx_ctrl.rssi;
    pkt.channel = info->rx_ctrl.channel;

    int copy_len = info->len;
    if (copy_len > CSI_DATA_MAX_LEN) {
        copy_len = CSI_DATA_MAX_LEN;
    }

    pkt.csi_len = copy_len;
    memcpy(pkt.csi_data, info->buf, copy_len);

    if (s_csi_queue) {
        xQueueSend(s_csi_queue, &pkt, 0);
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
        ESP_LOGE(TAG, "CSI disabled, heartbeat will continue. Check cfg.csi_enable and CSI config.");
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

static void send_packet_task(void *arg)
{
    uint32_t seq = 0;
    wire_packet_t pkt;

    while (1) {
        if (xQueueReceive(s_csi_queue, &pkt, pdMS_TO_TICKS(10000)) == pdTRUE) {
            pkt.seq = seq++;

            esp_err_t ret = esp_now_send(s_broadcast_mac, (uint8_t *)&pkt, sizeof(pkt));
            if (ret == ESP_OK) {
                ESP_LOGI(TAG, "Sent CSI: node_id=%d seq=%" PRIu32 " rssi=%d csi_len=%u",
                         NODE_ID, pkt.seq, pkt.rssi, pkt.csi_len);
            } else {
                ESP_LOGE(TAG, "esp_now_send CSI failed: %s", esp_err_to_name(ret));
            }
        } else {
            memset(&pkt, 0, sizeof(pkt));

            pkt.magic = MAGIC_WORD;
            pkt.pkt_type = PKT_TYPE_HEARTBEAT;
            pkt.node_id = NODE_ID;
            pkt.seq = seq++;
            pkt.timestamp_us = esp_timer_get_time();
            memcpy(pkt.source_mac, s_self_mac, 6);
            pkt.rssi = 0;
            pkt.channel = WIFI_CHANNEL;
            pkt.csi_len = 0;

            esp_err_t ret = esp_now_send(s_broadcast_mac, (uint8_t *)&pkt, sizeof(pkt));
            if (ret == ESP_OK) {
                ESP_LOGI(TAG, "Sent heartbeat: node_id=%d seq=%" PRIu32, NODE_ID, pkt.seq);
            } else {
                ESP_LOGE(TAG, "esp_now_send heartbeat failed: %s", esp_err_to_name(ret));
            }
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

    s_csi_queue = xQueueCreate(30, sizeof(wire_packet_t));
    assert(s_csi_queue);

    wifi_init_sta_fixed_channel();
    espnow_init_sender();
    csi_init();

    xTaskCreate(send_packet_task, "send_packet_task", 4096, NULL, 5, NULL);

    ESP_LOGI(TAG, "RX CSI node is running");
}









