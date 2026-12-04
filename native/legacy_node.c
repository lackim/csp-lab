/* A demo node built against libcsp 1.x (the libcsp-1 branch), for mixed CSP v1 labs.
 *
 * It serves the same things as a libcsp 2.x demo node: ping, echo on port 10,
 * CSP_BUF_FREE, and CMP interface statistics. Every other service is dropped.
 */
#include <csp/csp.h>
#include <csp/csp_cmp.h>
#include <csp/interfaces/csp_if_zmqhub.h>

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define ECHO_PORT 10

static int parse_address(const char *text, unsigned int *value) {
    if (*text == '\0') return -1;
    for (const char *p = text; *p; ++p) {
        if (*p < '0' || *p > '9') return -1;
    }
    errno = 0;
    char *end = NULL;
    unsigned long parsed = strtoul(text, &end, 10);
    if (errno == ERANGE || *end != '\0' || parsed == 0 || parsed > 30) return -1;
    *value = (unsigned int)parsed;
    return 0;
}

/* The stock CMP handler also peeks and pokes memory and sets routes and the clock. */
static void handle_cmp(csp_conn_t *conn, csp_packet_t *packet) {
    struct csp_cmp_message *cmp = (struct csp_cmp_message *)packet->data;
    if (packet->length == CMP_SIZE(if_stats) && cmp->type == CSP_CMP_REQUEST &&
        cmp->code == CSP_CMP_IF_STATS) {
        cmp->if_stats.interface[sizeof(cmp->if_stats.interface) - 1] = '\0';
        csp_service_handler(conn, packet);
        return;
    }
    csp_buffer_free(packet);
}

static void serve_packet(csp_conn_t *conn, csp_packet_t *packet) {
    switch (csp_conn_dport(conn)) {
    case ECHO_PORT:
        /* libcsp 1.x: the caller still owns the packet when csp_send() fails. */
        if (!csp_send(conn, packet, 1000)) csp_buffer_free(packet);
        break;
    case CSP_CMP:
        handle_cmp(conn, packet);
        break;
    case CSP_PING:
    case CSP_BUF_FREE:
        csp_service_handler(conn, packet);
        break;
    default:
        csp_buffer_free(packet);
    }
}

int main(int argc, char **argv) {
    unsigned int address;
    if (argc != 4 || strcmp(argv[1], "server") != 0 || parse_address(argv[2], &address) != 0) {
        fprintf(stderr, "usage: csp-lab-legacy server ADDRESS HUB\n"
                        "  libcsp 1.x node speaking CSP v1; ADDRESS is 1-30\n");
        return 2;
    }

    csp_conf_t conf;
    csp_conf_get_defaults(&conf);
    conf.address = (uint8_t)address;
    conf.hostname = "csp-lab-legacy";
    conf.model = "csp-lab";
    if (csp_init(&conf) != CSP_ERR_NONE || csp_route_start_task(0, 0) != CSP_ERR_NONE) {
        fprintf(stderr, "unable to start libcsp\n");
        return 1;
    }
    csp_iface_t *iface = NULL;
    if (csp_zmqhub_init((uint8_t)address, argv[3], 0, &iface) != CSP_ERR_NONE || iface == NULL ||
        csp_rtable_set(CSP_DEFAULT_ROUTE, 0, iface, CSP_NO_VIA_ADDRESS) != CSP_ERR_NONE) {
        fprintf(stderr, "unable to connect to ZMQ hub\n");
        return 1;
    }

    csp_socket_t *socket = csp_socket(CSP_SO_NONE);
    if (socket == NULL || csp_bind(socket, CSP_ANY) != CSP_ERR_NONE ||
        csp_listen(socket, 8) != CSP_ERR_NONE) {
        fprintf(stderr, "unable to listen for services\n");
        return 1;
    }
    fprintf(stderr, "CSP v1 node %u ready (libcsp 1.x)\n", address);
    while (1) {
        csp_conn_t *conn = csp_accept(socket, 1000);
        if (conn == NULL) continue;
        csp_packet_t *packet;
        while ((packet = csp_read(conn, 100)) != NULL) {
            serve_packet(conn, packet);
        }
        csp_close(conn);
    }
}
