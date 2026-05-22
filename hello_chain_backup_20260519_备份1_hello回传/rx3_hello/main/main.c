#include <stdio.h>
#include <string.h>
#include <inttypes.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "esp_log.h"
#include "esp_err.h"
#include "esp_timer.h"
#include "esp_mac.h"
#include "nvs_flash.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "esp_now.h"

#define NODE_ID         3
#define WIFI_CHANNEL    6
#define HELLO_MAGIC     0x43484953  // "CHIS"

static const char *TAG = "RX_HELLO";

static uint8_t s_broadcast_mac[6] = {0xff, 0xff, 0xff, 0xff, 0xff, 0xff};

typedef struct __attribute__((packed)) {
    uint32_t magic;
    uint8_t node_id;
    uint32_t seq;
    int64_t timestamp_us;
    char msg[16];
} rx_hello_packet_t;

static void wifi_init_sta_fixed_channel(void)
{
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());

    esp_netif_t *sta_netif = esp_netif_create_default_wifi_sta();
    assert(sta_netif);

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));

    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_start());

    ESP_ERROR_CHECK(esp_wifi_set_channel(WIFI_CHANNEL, WIFI_SECOND_CHAN_NONE));

    uint8_t sta_mac[6];
    ESP_ERROR_CHECK(esp_wifi_get_mac(WIFI_IF_STA, sta_mac));

    ESP_LOGI(TAG, "RX node started");
    ESP_LOGI(TAG, "NODE_ID: %d", NODE_ID);
    ESP_LOGI(TAG, "CHANNEL: %d", WIFI_CHANNEL);
    ESP_LOGI(TAG, "STA MAC: %02X:%02X:%02X:%02X:%02X:%02X",
             sta_mac[0], sta_mac[1], sta_mac[2], sta_mac[3], sta_mac[4], sta_mac[5]);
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

static void send_hello_task(void *arg)
{
    uint32_t seq = 0;

    while (1) {
        rx_hello_packet_t pkt = {0};
        pkt.magic = HELLO_MAGIC;
        pkt.node_id = NODE_ID;
        pkt.seq = seq++;
        pkt.timestamp_us = esp_timer_get_time();
        strncpy(pkt.msg, "hello", sizeof(pkt.msg) - 1);

        esp_err_t ret = esp_now_send(s_broadcast_mac, (uint8_t *)&pkt, sizeof(pkt));

        if (ret == ESP_OK) {
            ESP_LOGI(TAG, "Sent hello: node_id=%d seq=%" PRIu32, NODE_ID, pkt.seq);
        } else {
            ESP_LOGE(TAG, "esp_now_send failed: %s", esp_err_to_name(ret));
        }

        vTaskDelay(pdMS_TO_TICKS(1000));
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

    wifi_init_sta_fixed_channel();
    espnow_init_sender();

    xTaskCreate(send_hello_task, "send_hello_task", 4096, NULL, 5, NULL);

    ESP_LOGI(TAG, "RX hello node is running");
}
