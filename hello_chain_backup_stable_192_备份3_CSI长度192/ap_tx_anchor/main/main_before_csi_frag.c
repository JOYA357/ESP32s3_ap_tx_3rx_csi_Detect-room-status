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

#define WIFI_SSID              "CSI_AP_TX"
#define WIFI_PASS              "12345678"
#define WIFI_CHANNEL           6
#define MAX_STA_CONN           4

/*
 * Change this to your PC IP under CSI_AP_TX WiFi.
 * Check it with: ipconfig
 * Example:
 *   PC IPv4: 192.168.4.2
 *   Default Gateway: 192.168.4.1
 */
#define UDP_PC_IP              "192.168.4.2"
#define UDP_PORT               5005
#define UDP_SENSING_PORT       5006
#define UDP_SENSING_INTERVAL_MS 20

#define MAGIC_WORD             0x43484953
#define PKT_TYPE_HEARTBEAT     1
#define PKT_TYPE_CSI           2
#define CSI_DATA_MAX_LEN       64

#define SENSING_INTERVAL_MS    20

static const char *TAG = "AP_TX_ANCHOR";

static uint8_t s_broadcast_mac[6] = {0xff, 0xff, 0xff, 0xff, 0xff, 0xff};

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

typedef struct {
    uint8_t rx_mac[6];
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
    uint8_t sta_mac[6];
    ESP_ERROR_CHECK(esp_wifi_get_mac(WIFI_IF_AP, ap_mac));
    ESP_ERROR_CHECK(esp_wifi_get_mac(WIFI_IF_STA, sta_mac));

    ESP_LOGI(TAG, "SoftAP started");
    ESP_LOGI(TAG, "SSID: %s", WIFI_SSID);
    ESP_LOGI(TAG, "PASS: %s", WIFI_PASS);
    ESP_LOGI(TAG, "CHANNEL: %d", WIFI_CHANNEL);
    ESP_LOGI(TAG, "AP MAC:  %02X:%02X:%02X:%02X:%02X:%02X",
             ap_mac[0], ap_mac[1], ap_mac[2], ap_mac[3], ap_mac[4], ap_mac[5]);
    ESP_LOGI(TAG, "STA MAC: %02X:%02X:%02X:%02X:%02X:%02X",
             sta_mac[0], sta_mac[1], sta_mac[2], sta_mac[3], sta_mac[4], sta_mac[5]);
    ESP_LOGI(TAG, "UDP target PC: %s:%d", UDP_PC_IP, UDP_PORT);
}

static void espnow_recv_cb(const esp_now_recv_info_t *recv_info, const uint8_t *data, int len)
{
    if (!recv_info || !recv_info->src_addr || !data || len <= 0) {
        return;
    }

    espnow_rx_item_t item = {0};
    memcpy(item.rx_mac, recv_info->src_addr, 6);
    item.len = len > sizeof(item.data) ? sizeof(item.data) : len;
    memcpy(item.data, data, item.len);

    if (s_rx_queue) {
        xQueueSend(s_rx_queue, &item, 0);
    }
}

static void espnow_init(void)
{
    ESP_ERROR_CHECK(esp_now_init());
    ESP_ERROR_CHECK(esp_now_register_recv_cb(espnow_recv_cb));

    esp_now_peer_info_t peer = {0};
    memcpy(peer.peer_addr, s_broadcast_mac, 6);
    peer.channel = WIFI_CHANNEL;
    peer.ifidx = WIFI_IF_AP;
    peer.encrypt = false;

    esp_err_t ret = esp_now_add_peer(&peer);
    if (ret != ESP_OK && ret != ESP_ERR_ESPNOW_EXIST) {
        ESP_ERROR_CHECK(ret);
    }

    ESP_LOGI(TAG, "ESP-NOW initialized");
}

static void sensing_tx_task(void *arg)
{
    uint32_t seq = 0;
    char payload[32];

    while (1) {
        snprintf(payload, sizeof(payload), "sense:%" PRIu32, seq++);
        esp_err_t ret = esp_now_send(s_broadcast_mac, (uint8_t *)payload, strlen(payload) + 1);

        if (ret != ESP_OK) {
            ESP_LOGW(TAG, "sensing esp_now_send failed: %s", esp_err_to_name(ret));
        }

        vTaskDelay(pdMS_TO_TICKS(SENSING_INTERVAL_MS));
    }
}


static void udp_sensing_task(void *arg)
{
    int sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_IP);
    if (sock < 0) {
        ESP_LOGE(TAG, "Failed to create UDP sensing socket");
        vTaskDelete(NULL);
        return;
    }

    struct sockaddr_in dest_addr = {0};
    dest_addr.sin_family = AF_INET;
    dest_addr.sin_port = htons(UDP_SENSING_PORT);
    dest_addr.sin_addr.s_addr = inet_addr(UDP_PC_IP);

    uint32_t seq = 0;
    char payload[64];

    ESP_LOGI(TAG, "UDP sensing task ready: %s:%d every %d ms",
             UDP_PC_IP, UDP_SENSING_PORT, UDP_SENSING_INTERVAL_MS);

    while (1) {
        int len = snprintf(payload, sizeof(payload), "sensing_ping:%" PRIu32, seq++);
        sendto(sock, payload, len, 0, (struct sockaddr *)&dest_addr, sizeof(dest_addr));
        vTaskDelay(pdMS_TO_TICKS(UDP_SENSING_INTERVAL_MS));
    }
}

static int append_csi_array(char *json, int pos, int max_len, const int8_t *data, int len)
{
    if (pos >= max_len) {
        return pos;
    }

    pos += snprintf(json + pos, max_len - pos, "[");

    for (int i = 0; i < len; i++) {
        if (pos >= max_len - 16) {
            break;
        }

        if (i == 0) {
            pos += snprintf(json + pos, max_len - pos, "%d", data[i]);
        } else {
            pos += snprintf(json + pos, max_len - pos, ",%d", data[i]);
        }
    }

    if (pos < max_len - 4) {
        pos += snprintf(json + pos, max_len - pos, "]");
    }

    return pos;
}

static void udp_forward_task(void *arg)
{
    int sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_IP);
    if (sock < 0) {
        ESP_LOGE(TAG, "Failed to create UDP socket");
        vTaskDelete(NULL);
        return;
    }

    struct sockaddr_in dest_addr = {0};
    dest_addr.sin_family = AF_INET;
    dest_addr.sin_port = htons(UDP_PORT);
    dest_addr.sin_addr.s_addr = inet_addr(UDP_PC_IP);

    ESP_LOGI(TAG, "UDP forwarder ready: %s:%d", UDP_PC_IP, UDP_PORT);

    espnow_rx_item_t item;

    while (1) {
        if (xQueueReceive(s_rx_queue, &item, portMAX_DELAY) == pdTRUE) {
            char rx_mac_str[24];
            mac_to_str(item.rx_mac, rx_mac_str, sizeof(rx_mac_str));

            char json[2048];

            if (item.len == sizeof(wire_packet_t)) {
                wire_packet_t pkt;
                memcpy(&pkt, item.data, sizeof(pkt));

                if (pkt.magic == MAGIC_WORD) {
                    char source_mac_str[24];
                    mac_to_str(pkt.source_mac, source_mac_str, sizeof(source_mac_str));

                    if (pkt.pkt_type == PKT_TYPE_HEARTBEAT) {
                        snprintf(json, sizeof(json),
                                 "{\"type\":\"heartbeat\",\"node_id\":%u,\"seq\":%" PRIu32
                                 ",\"timestamp_us\":%" PRId64
                                 ",\"rx_mac\":\"%s\",\"source_mac\":\"%s\"}\n",
                                 pkt.node_id, pkt.seq, pkt.timestamp_us,
                                 rx_mac_str, source_mac_str);
                    } else if (pkt.pkt_type == PKT_TYPE_CSI) {
                        int csi_len = pkt.csi_len;
                        if (csi_len > CSI_DATA_MAX_LEN) {
                            csi_len = CSI_DATA_MAX_LEN;
                        }

                        int pos = snprintf(json, sizeof(json),
                                           "{\"type\":\"csi\",\"node_id\":%u,\"seq\":%" PRIu32
                                           ",\"timestamp_us\":%" PRId64
                                           ",\"rx_mac\":\"%s\",\"source_mac\":\"%s\""
                                           ",\"rssi\":%d,\"channel\":%u,\"csi_len\":%d,\"csi\":",
                                           pkt.node_id, pkt.seq, pkt.timestamp_us,
                                           rx_mac_str, source_mac_str,
                                           pkt.rssi, pkt.channel, csi_len);

                        pos = append_csi_array(json, pos, sizeof(json), pkt.csi_data, csi_len);

                        if (pos < sizeof(json) - 4) {
                            snprintf(json + pos, sizeof(json) - pos, "}\n");
                        } else {
                            snprintf(json + sizeof(json) - 4, 4, "}\n");
                        }
                    } else {
                        snprintf(json, sizeof(json),
                                 "{\"type\":\"unknown_packet\",\"rx_mac\":\"%s\",\"len\":%d}\n",
                                 rx_mac_str, item.len);
                    }
                } else {
                    snprintf(json, sizeof(json),
                             "{\"type\":\"bad_magic\",\"rx_mac\":\"%s\",\"len\":%d}\n",
                             rx_mac_str, item.len);
                }
            } else {
                snprintf(json, sizeof(json),
                         "{\"type\":\"raw\",\"rx_mac\":\"%s\",\"len\":%d}\n",
                         rx_mac_str, item.len);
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

    s_rx_queue = xQueueCreate(30, sizeof(espnow_rx_item_t));
    assert(s_rx_queue);

    wifi_init_softap();
    espnow_init();

    xTaskCreate(sensing_tx_task, "sensing_tx_task", 4096, NULL, 4, NULL);
    xTaskCreate(udp_sensing_task, "udp_sensing_task", 4096, NULL, 4, NULL);
    xTaskCreate(udp_forward_task, "udp_forward_task", 6144, NULL, 5, NULL);

    ESP_LOGI(TAG, "AP_TX anchor is running");
}


