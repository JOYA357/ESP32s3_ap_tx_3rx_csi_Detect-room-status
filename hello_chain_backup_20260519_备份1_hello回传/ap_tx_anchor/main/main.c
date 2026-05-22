#include <stdio.h>
#include <string.h>
#include <inttypes.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>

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

#define WIFI_SSID       "CSI_AP_TX"
#define WIFI_PASS       "12345678"
#define WIFI_CHANNEL    6
#define MAX_STA_CONN    4

#define UDP_PORT        5005
#define UDP_BCAST_IP    "192.168.4.2"

#define HELLO_MAGIC     0x43484953  // "CHIS"

static const char *TAG = "AP_TX_ANCHOR";

typedef struct __attribute__((packed)) {
    uint32_t magic;
    uint8_t node_id;
    uint32_t seq;
    int64_t timestamp_us;
    char msg[16];
} rx_hello_packet_t;

typedef struct {
    uint8_t src_mac[6];
    int len;
    uint8_t data[250];
} espnow_rx_item_t;

static QueueHandle_t s_rx_queue = NULL;

static void mac_to_str(const uint8_t *mac, char *out, size_t out_len)
{
    snprintf(out, out_len, "%02X:%02X:%02X:%02X:%02X:%02X",
             mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
}

static void wifi_init_softap(void)
{
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());

    esp_netif_t *ap_netif = esp_netif_create_default_wifi_ap();
    assert(ap_netif);

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));

    wifi_config_t wifi_config = {0};
    strncpy((char *)wifi_config.ap.ssid, WIFI_SSID, sizeof(wifi_config.ap.ssid));
    strncpy((char *)wifi_config.ap.password, WIFI_PASS, sizeof(wifi_config.ap.password));
    wifi_config.ap.ssid_len = strlen(WIFI_SSID);
    wifi_config.ap.channel = WIFI_CHANNEL;
    wifi_config.ap.max_connection = MAX_STA_CONN;
    wifi_config.ap.authmode = WIFI_AUTH_WPA2_PSK;

    if (strlen(WIFI_PASS) == 0) {
        wifi_config.ap.authmode = WIFI_AUTH_OPEN;
    }

    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_AP));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &wifi_config));
    ESP_ERROR_CHECK(esp_wifi_start());

    uint8_t ap_mac[6];
    ESP_ERROR_CHECK(esp_wifi_get_mac(WIFI_IF_AP, ap_mac));

    ESP_LOGI(TAG, "SoftAP started");
    ESP_LOGI(TAG, "SSID: %s", WIFI_SSID);
    ESP_LOGI(TAG, "PASS: %s", WIFI_PASS);
    ESP_LOGI(TAG, "CHANNEL: %d", WIFI_CHANNEL);
    ESP_LOGI(TAG, "AP MAC: %02X:%02X:%02X:%02X:%02X:%02X",
             ap_mac[0], ap_mac[1], ap_mac[2], ap_mac[3], ap_mac[4], ap_mac[5]);
    ESP_LOGI(TAG, "PC should connect to WiFi SSID: %s", WIFI_SSID);
}

static void espnow_recv_cb(const esp_now_recv_info_t *recv_info, const uint8_t *data, int len)
{
    if (!recv_info || !recv_info->src_addr || !data || len <= 0) {
        return;
    }

    espnow_rx_item_t item = {0};
    memcpy(item.src_mac, recv_info->src_addr, 6);
    item.len = len > sizeof(item.data) ? sizeof(item.data) : len;
    memcpy(item.data, data, item.len);

    if (s_rx_queue) {
        xQueueSend(s_rx_queue, &item, 0);
    }
}

static void espnow_init_receiver(void)
{
    ESP_ERROR_CHECK(esp_now_init());
    ESP_ERROR_CHECK(esp_now_register_recv_cb(espnow_recv_cb));

    ESP_LOGI(TAG, "ESP-NOW receiver initialized");
}

static void udp_forward_task(void *arg)
{
    int sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_IP);
    if (sock < 0) {
        ESP_LOGE(TAG, "Failed to create UDP socket");
        vTaskDelete(NULL);
        return;
    }

    int broadcast = 1;
    setsockopt(sock, SOL_SOCKET, SO_BROADCAST, &broadcast, sizeof(broadcast));

    struct sockaddr_in dest_addr = {0};
    dest_addr.sin_family = AF_INET;
    dest_addr.sin_port = htons(UDP_PORT);
    dest_addr.sin_addr.s_addr = inet_addr(UDP_BCAST_IP);

    ESP_LOGI(TAG, "UDP forwarder ready: %s:%d", UDP_BCAST_IP, UDP_PORT);

    espnow_rx_item_t item;

    while (1) {
        if (xQueueReceive(s_rx_queue, &item, portMAX_DELAY) == pdTRUE) {
            char mac_str[24];
            mac_to_str(item.src_mac, mac_str, sizeof(mac_str));

            char json[512];

            if (item.len == sizeof(rx_hello_packet_t)) {
                rx_hello_packet_t pkt;
                memcpy(&pkt, item.data, sizeof(pkt));

                if (pkt.magic == HELLO_MAGIC) {
                    snprintf(json, sizeof(json),
                             "{\"type\":\"hello\",\"node_id\":%u,\"seq\":%" PRIu32
                             ",\"rx_timestamp_us\":%" PRId64
                             ",\"src_mac\":\"%s\",\"msg\":\"%s\"}\n",
                             pkt.node_id, pkt.seq, pkt.timestamp_us, mac_str, pkt.msg);
                } else {
                    snprintf(json, sizeof(json),
                             "{\"type\":\"unknown_magic\",\"src_mac\":\"%s\",\"len\":%d}\n",
                             mac_str, item.len);
                }
            } else {
                snprintf(json, sizeof(json),
                         "{\"type\":\"raw\",\"src_mac\":\"%s\",\"len\":%d}\n",
                         mac_str, item.len);
            }

            int sent = sendto(sock, json, strlen(json), 0,
                              (struct sockaddr *)&dest_addr, sizeof(dest_addr));

            if (sent < 0) {
                ESP_LOGE(TAG, "UDP send failed");
            } else {
                ESP_LOGI(TAG, "Forwarded UDP: %s", json);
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

    s_rx_queue = xQueueCreate(20, sizeof(espnow_rx_item_t));
    assert(s_rx_queue);

    wifi_init_softap();
    espnow_init_receiver();

    xTaskCreate(udp_forward_task, "udp_forward_task", 4096, NULL, 5, NULL);

    ESP_LOGI(TAG, "AP_TX anchor is running");
}
