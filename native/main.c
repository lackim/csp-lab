#include <csp/csp.h>
#include <csp/csp_cmp.h>
#include <csp/interfaces/csp_if_zmqhub.h>

#include <endian.h>
#include <pthread.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static void *route_loop(void *unused) {
    (void)unused;
    while (true) {
        csp_route_work();
    }
    return NULL;
}

static int parse_uint(const char *text, unsigned int limit, unsigned int *value) {
    if (*text == '\0') return -1;
    for (const char *p = text; *p; ++p) {
        if (*p < '0' || *p > '9') return -1;
    }
    char *end = NULL;
    errno = 0;
    unsigned long parsed = strtoul(text, &end, 10);
    if (errno == ERANGE || *end != '\0' || parsed > limit) {
        return -1;
    }
    *value = (unsigned int)parsed;
    return 0;
}

static uint64_t now_ms(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (uint64_t)now.tv_sec * 1000 + (uint64_t)now.tv_nsec / 1000000;
}

#define MAX_TARGETS 16
/* libcsp's pinned build has eight connections; leave room for late closes. */
#define PING_BATCH 4

/* Ping one batch concurrently so unreachable nodes share a single timeout. */
static void ping_batch(const uint16_t *targets, size_t count, int *rtt) {
    const uint32_t timeout = 1500;
    const uint64_t start = now_ms();
    csp_conn_t *conns[PING_BATCH] = {0};
    uint8_t tokens[PING_BATCH][16];
    size_t pending = 0;

    for (size_t i = 0; i < count; i++) {
        rtt[i] = -1;
        conns[i] = csp_connect(CSP_PRIO_NORM, targets[i], CSP_PING, timeout, CSP_O_NONE);
        if (conns[i] == NULL) continue;
        csp_packet_t *request = csp_buffer_get(0);
        if (request == NULL) {
            csp_close(conns[i]);
            conns[i] = NULL;
            continue;
        }
        uint64_t nonce = start ^ ((uint64_t)getpid() << 32) ^ ((uint64_t)i << 48) ^ targets[i];
        for (size_t b = 0; b < sizeof(tokens[i]); b++)
            tokens[i][b] = (uint8_t)(nonce >> ((b % 8) * 8));
        memcpy(request->data, tokens[i], sizeof(tokens[i]));
        request->length = sizeof(tokens[i]);
        csp_send(conns[i], request);
        pending++;
    }

    while (pending > 0 && now_ms() - start < timeout) {
        for (size_t i = 0; i < count; i++) {
            if (conns[i] == NULL || rtt[i] >= 0) continue;
            uint64_t elapsed = now_ms() - start;
            if (elapsed >= timeout) break;
            uint32_t remaining = (uint32_t)(timeout - elapsed);
            /* A lone pending connection may block; several are polled in turn. */
            csp_packet_t *reply = csp_read(conns[i], pending == 1 ? remaining : 10);
            if (reply == NULL) {
                if (pending == 1) pending = 0;
                continue;
            }
            bool matches = reply->id.src == targets[i] && reply->length == sizeof(tokens[i]) &&
                           memcmp(reply->data, tokens[i], sizeof(tokens[i])) == 0;
            csp_buffer_free(reply);
            if (matches) {
                rtt[i] = (int)(now_ms() - start);
                pending--;
            }
        }
    }
    for (size_t i = 0; i < count; i++) {
        if (conns[i] != NULL) csp_close(conns[i]);
    }
}

static int hex_digit(int ch) {
    if (ch >= '0' && ch <= '9') return ch - '0';
    if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
    if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
    return -1;
}

static int read_payload(uint8_t payload[256], size_t *length) {
    size_t digits = 0;
    int high = 0, ch;
    while ((ch = getchar()) != '\n') {
        int digit = hex_digit(ch);
        if (digit < 0 || digits >= 512) return -1;
        if (digits % 2 == 0) high = digit;
        else payload[digits / 2] = (uint8_t)((high << 4) | digit);
        ++digits;
    }
    if (digits % 2 || getchar() != EOF) return -1;
    *length = digits / 2;
    return 0;
}

static int request_reply(uint16_t address, uint16_t target, uint8_t port,
                         uint32_t timeout, const uint8_t *payload, size_t length) {
    csp_conn_t *conn = csp_connect(CSP_PRIO_NORM, target, port, 0, CSP_O_NONE);
    if (conn == NULL) return 1;
    csp_packet_t *packet = csp_buffer_get(0);
    if (packet == NULL) {
        csp_close(conn);
        return 1;
    }
    memcpy(packet->data, payload, length);
    packet->length = (uint16_t)length;
    const uint64_t deadline = now_ms() + timeout;
    csp_send(conn, packet);  /* One application send; no retries or RDP. */
    while (true) {
        uint64_t current = now_ms();
        if (current >= deadline) break;
        csp_packet_t *reply = csp_read(conn, (uint32_t)(deadline - current));
        if (reply == NULL) break;
        bool matches = reply->id.src == target && reply->id.sport == port &&
                       reply->id.dst == address &&
                       reply->id.dport == (unsigned int)csp_conn_dport(conn);
        if (matches && reply->length <= sizeof(reply->data)) {
            printf("{\"status\":\"ok\",\"reply\":\"");
            for (size_t i = 0; i < reply->length; ++i) printf("%02x", reply->data[i]);
            printf("\"}\n");
            csp_buffer_free(reply);
            csp_close(conn);
            return 0;
        }
        csp_buffer_free(reply);
    }
    csp_close(conn);
    printf("{\"status\":\"timeout\"}\n");
    return 0;
}

/* Demo node services beyond ping. Application ports start at 10. */
#define ECHO_PORT 10
#define SERVICE_TIMEOUT_MS 1000
#define ECHO_TIMEOUT_MS 500
#define SOAK_DEADLINE_MS 60000
#define SOAK_MAX_COUNT 10000
#define SOAK_MIN_SIZE 4
#define SOAK_MAX_SIZE 256

struct node_stats {
    uint32_t buffers_free, tx, rx, tx_error, rx_error, drop, autherr, frame, txbytes, rxbytes;
};

/* Free buffers via CSP_BUF_FREE and ZMQ interface counters via CMP IF_STATS. */
static int read_stats(uint16_t target, struct node_stats *stats) {
    if (csp_get_buf_free(target, SERVICE_TIMEOUT_MS, &stats->buffers_free) != CSP_ERR_NONE)
        return -1;
    struct csp_cmp_message msg;
    memset(&msg, 0, sizeof(msg));
    strncpy(msg.if_stats.interface, CSP_ZMQHUB_IF_NAME, sizeof(msg.if_stats.interface) - 1);
    if (csp_cmp_if_stats(target, SERVICE_TIMEOUT_MS, &msg) != CSP_ERR_NONE ||
        msg.type != CSP_CMP_REPLY || msg.code != CSP_CMP_IF_STATS)
        return -1;
    stats->tx = be32toh(msg.if_stats.tx);
    stats->rx = be32toh(msg.if_stats.rx);
    stats->tx_error = be32toh(msg.if_stats.tx_error);
    stats->rx_error = be32toh(msg.if_stats.rx_error);
    stats->drop = be32toh(msg.if_stats.drop);
    stats->autherr = be32toh(msg.if_stats.autherr);
    stats->frame = be32toh(msg.if_stats.frame);
    stats->txbytes = be32toh(msg.if_stats.txbytes);
    stats->rxbytes = be32toh(msg.if_stats.rxbytes);
    return 0;
}

static void print_stats(uint16_t target, const struct node_stats *s) {
    printf("{\"target\":%u,\"buffersFree\":%u,\"interface\":{\"name\":\"%s\",\"tx\":%u,\"rx\":%u,"
           "\"txError\":%u,\"rxError\":%u,\"drop\":%u,\"autherr\":%u,\"frame\":%u,"
           "\"txBytes\":%u,\"rxBytes\":%u}}",
           (unsigned int)target, s->buffers_free, CSP_ZMQHUB_IF_NAME, s->tx, s->rx, s->tx_error,
           s->rx_error, s->drop, s->autherr, s->frame, s->txbytes, s->rxbytes);
}

static int stats_once(uint16_t target) {
    struct node_stats stats;
    if (read_stats(target, &stats) != 0) {
        printf("{\"status\":\"timeout\"}\n");
        return 0;
    }
    printf("{\"status\":\"ok\",\"stats\":");
    print_stats(target, &stats);
    printf("}\n");
    return 0;
}

static void soak_pattern(uint8_t *data, unsigned int sequence, unsigned int size) {
    data[0] = (uint8_t)(sequence >> 24);
    data[1] = (uint8_t)(sequence >> 16);
    data[2] = (uint8_t)(sequence >> 8);
    data[3] = (uint8_t)sequence;
    for (unsigned int b = 4; b < size; b++) data[b] = (uint8_t)(sequence * 31u + b);
}

/* Echo COUNT packets one at a time and read the node's statistics before and after. */
static int soak(uint16_t target, unsigned int count, unsigned int size) {
    struct node_stats before, after;
    if (read_stats(target, &before) != 0) {
        printf("{\"status\":\"timeout\"}\n");
        return 0;
    }
    csp_conn_t *conn = csp_connect(CSP_PRIO_NORM, target, ECHO_PORT, 0, CSP_O_NONE);
    if (conn == NULL) return 1;
    uint8_t expected[SOAK_MAX_SIZE];
    unsigned int sent = 0, received = 0, mismatched = 0, lost = 0;
    const uint64_t deadline = now_ms() + SOAK_DEADLINE_MS;
    for (unsigned int i = 0; i < count && now_ms() < deadline; i++) {
        csp_packet_t *packet = csp_buffer_get(0);
        if (packet == NULL) break;
        soak_pattern(expected, i, size);
        memcpy(packet->data, expected, size);
        packet->length = (uint16_t)size;
        csp_send(conn, packet);
        sent++;
        const uint64_t until = now_ms() + ECHO_TIMEOUT_MS;
        bool matched = false;
        while (!matched) {
            uint64_t current = now_ms();
            if (current >= until) break;
            csp_packet_t *reply = csp_read(conn, (uint32_t)(until - current));
            if (reply == NULL) break;
            matched = reply->id.src == target && reply->length == size &&
                      memcmp(reply->data, expected, size) == 0;
            csp_buffer_free(reply);
            if (!matched) mismatched++;
        }
        if (matched) received++;
        else lost++;
    }
    csp_close(conn);
    /* The node closes its side after 100 ms without packets. */
    usleep(300000);
    bool after_ok = read_stats(target, &after) == 0;
    printf("{\"status\":\"ok\",\"count\":%u,\"size\":%u,\"sent\":%u,\"received\":%u,"
           "\"mismatched\":%u,\"lost\":%u,\"before\":",
           count, size, sent, received, mismatched, lost);
    print_stats(target, &before);
    printf(",\"after\":");
    if (after_ok) print_stats(target, &after);
    else printf("null");
    printf("}\n");
    return 0;
}

/* The stock CMP handler also peeks and pokes memory and sets routes and the clock.
 * Demo nodes answer interface statistics only and drop everything else. */
static void handle_cmp(csp_packet_t *packet) {
    struct csp_cmp_message *cmp = (struct csp_cmp_message *)packet->data;
    if (packet->length == CMP_SIZE(if_stats) && cmp->type == CSP_CMP_REQUEST &&
        cmp->code == CSP_CMP_IF_STATS) {
        cmp->if_stats.interface[sizeof(cmp->if_stats.interface) - 1] = '\0';
        csp_service_handler(packet);
        return;
    }
    csp_buffer_free(packet);
}

static void serve_packet(csp_conn_t *conn, csp_packet_t *packet) {
    switch (packet->id.dport) {
    case ECHO_PORT:
        csp_send(conn, packet);
        break;
    case CSP_CMP:
        handle_cmp(packet);
        break;
    case CSP_PING:
    case CSP_BUF_FREE:
        csp_service_handler(packet);
        break;
    default:
        csp_buffer_free(packet);
    }
}

int main(int argc, char **argv) {
    bool request = argc == 7 && strcmp(argv[1], "request") == 0;
    bool stats = argc == 5 && strcmp(argv[1], "stats") == 0;
    bool soak_mode = argc == 7 && strcmp(argv[1], "soak") == 0;
    bool server = argc == 5 && strcmp(argv[1], "server") == 0;
    bool ping = argc >= 5 && argc <= 4 + MAX_TARGETS && strcmp(argv[1], "probe") == 0;
    if (!request && !stats && !soak_mode && !server && !ping) {
        fprintf(stderr, "usage: csp-lab-native server VERSION ADDRESS HUB\n"
                        "       csp-lab-native probe VERSION ADDRESS TARGET...\n"
                        "       csp-lab-native request VERSION ADDRESS TARGET PORT TIMEOUT_MS\n"
                        "       csp-lab-native stats VERSION ADDRESS TARGET\n"
                        "       csp-lab-native soak VERSION ADDRESS TARGET COUNT SIZE\n");
        return 2;
    }
    /* Modes addressing one node, which must not be the probe or a broadcast. */
    bool single = request || stats || soak_mode;

    unsigned int version, address, target = 0, port = 0, timeout = 0, soak_count = 0, soak_size = 0;
    uint16_t targets[MAX_TARGETS];
    size_t target_count = 0;
    uint8_t payload[256];
    size_t length = 0;
    if (parse_uint(argv[2], 2, &version) != 0 || version < 1 ||
        parse_uint(argv[3], version == 1 ? (single ? 30 : 31) :
                   (single ? 16382 : 16383), &address) != 0 || address == 0) {
        fprintf(stderr, "invalid CSP version or address\n");
        return 2;
    }

    bool probe = single || ping;
    const char *hub = argv[4];
    if (probe) {
        const int last = single ? 4 : argc - 1;
        for (int i = 4; i <= last; i++) {
            if (parse_uint(argv[i], version == 1 ? (single ? 30 : 31) :
                          (single ? 16382 : 16383), &target) != 0 || target == 0) {
                fprintf(stderr, "invalid target\n");
                return 2;
            }
            targets[target_count++] = (uint16_t)target;
        }
        hub = "hub";
    }
    if (single && target == address) {
        fprintf(stderr, "invalid target\n");
        return 2;
    }
    if (soak_mode && (parse_uint(argv[5], SOAK_MAX_COUNT, &soak_count) != 0 || soak_count == 0 ||
        parse_uint(argv[6], SOAK_MAX_SIZE, &soak_size) != 0 || soak_size < SOAK_MIN_SIZE)) {
        fprintf(stderr, "invalid soak arguments\n");
        return 2;
    }
    if (request && (parse_uint(argv[5], 63, &port) != 0 || port < 10 ||
        parse_uint(argv[6], 10000, &timeout) != 0 || timeout < 100 ||
        read_payload(payload, &length) != 0)) {
        fprintf(stderr, "invalid request arguments or bounded hexadecimal input\n");
        return 2;
    }

    csp_conf.version = (uint8_t)version;
    csp_init();

    pthread_t router;
    if (pthread_create(&router, NULL, route_loop, NULL) != 0) {
        fprintf(stderr, "unable to start CSP router\n");
        return 1;
    }

    csp_iface_t *iface = NULL;
    if (csp_zmqhub_init((uint16_t)address, hub, 0, &iface) != CSP_ERR_NONE || iface == NULL) {
        fprintf(stderr, "unable to connect to ZMQ hub\n");
        return 1;
    }
    /* A zero netmask makes every destination look like a subnet broadcast. */
    iface->netmask = (uint16_t)(version == 1 ? 5 : 14);
    iface->is_default = 1;
    if (csp_rtable_set(0, 0, iface, CSP_NO_VIA_ADDRESS) != CSP_ERR_NONE) {
        fprintf(stderr, "unable to set default route\n");
        return 1;
    }

    if (probe) {
        usleep(500000);
        if (request) return request_reply((uint16_t)address, (uint16_t)target,
                                          (uint8_t)port, timeout, payload, length);
        if (stats) return stats_once((uint16_t)target);
        if (soak_mode) return soak((uint16_t)target, soak_count, soak_size);
        for (size_t first = 0; first < target_count; first += PING_BATCH) {
            size_t count = target_count - first < PING_BATCH ? target_count - first : PING_BATCH;
            int rtt[PING_BATCH];
            ping_batch(targets + first, count, rtt);
            for (size_t i = 0; i < count; i++) {
                printf("{\"target\":%u,\"reachable\":%s,\"rttMs\":%d}\n",
                       (unsigned int)targets[first + i], rtt[i] >= 0 ? "true" : "false", rtt[i]);
            }
        }
        return 0;
    }

    csp_socket_t socket = {0};
    if (csp_bind(&socket, CSP_PING) != CSP_ERR_NONE || csp_bind(&socket, CSP_CMP) != CSP_ERR_NONE ||
        csp_bind(&socket, CSP_BUF_FREE) != CSP_ERR_NONE ||
        csp_bind(&socket, ECHO_PORT) != CSP_ERR_NONE || csp_listen(&socket, 8) != CSP_ERR_NONE) {
        fprintf(stderr, "unable to listen for services\n");
        return 1;
    }
    fprintf(stderr, "CSP v%u node %u ready\n", version, address);
    while (true) {
        csp_conn_t *conn = csp_accept(&socket, 1000);
        if (conn == NULL) continue;
        csp_packet_t *packet;
        while ((packet = csp_read(conn, 100)) != NULL) {
            serve_packet(conn, packet);
        }
        csp_close(conn);
    }
}
