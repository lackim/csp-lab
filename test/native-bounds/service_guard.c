/* A demo node must refuse every management request except interface statistics. */
#include <endian.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <csp/csp.h>
#include <csp/csp_cmp.h>
#include <csp/interfaces/csp_if_zmqhub.h>

static uint16_t NODE = 2;
#define TIMEOUT_MS 500

static void *route_loop(void *unused) {
    (void)unused;
    while (true) csp_route_work();
    return NULL;
}

static int failures;

/* The transaction writes into msg only when the node replies. */
static void expect_refused(const char *name, int (*call)(uint16_t, uint32_t, struct csp_cmp_message *),
                           struct csp_cmp_message *msg) {
    call(NODE, TIMEOUT_MS, msg);
    if (msg->type == CSP_CMP_REPLY) {
        fprintf(stderr, "node answered CMP %s\n", name);
        failures++;
    }
}

int main(int argc, char **argv) {
    if ((argc != 2 && argc != 3) || (strcmp(argv[1], "1") != 0 && strcmp(argv[1], "2") != 0)) {
        fprintf(stderr, "usage: csp-lab-service-guard VERSION [NODE]\n");
        return 2;
    }
    if (argc == 3) NODE = (uint16_t)atoi(argv[2]);
    csp_conf.version = (uint8_t)atoi(argv[1]);
    csp_init();
    pthread_t router;
    if (pthread_create(&router, NULL, route_loop, NULL) != 0) return 1;
    csp_iface_t *iface = NULL;
    if (csp_zmqhub_init(5, "hub", 0, &iface) != CSP_ERR_NONE || iface == NULL) return 1;
    iface->netmask = (uint16_t)(csp_conf.version == 1 ? 5 : 14);
    iface->is_default = 1;
    if (csp_rtable_set(0, 0, iface, CSP_NO_VIA_ADDRESS) != CSP_ERR_NONE) return 1;
    usleep(500000);

    static volatile uint32_t secret = 0x5ec2e7;
    struct csp_cmp_message msg;

    memset(&msg, 0, sizeof(msg));
    msg.peek.addr = htobe32((uint32_t)(uintptr_t)&secret);
    msg.peek.len = sizeof(secret);
    expect_refused("PEEK", csp_cmp_peek, &msg);

    memset(&msg, 0, sizeof(msg));
    msg.poke.addr = htobe32((uint32_t)(uintptr_t)&secret);
    msg.poke.len = sizeof(secret);
    expect_refused("POKE", csp_cmp_poke, &msg);

    memset(&msg, 0, sizeof(msg));
    msg.route_set_v2.dest_node = htobe16(9);
    msg.route_set_v2.next_hop_via = htobe16(CSP_NO_VIA_ADDRESS);
    msg.route_set_v2.netmask = htobe16(14);
    strncpy(msg.route_set_v2.interface, CSP_ZMQHUB_IF_NAME, sizeof(msg.route_set_v2.interface) - 1);
    expect_refused("ROUTE_SET_V2", csp_cmp_route_set_v2, &msg);

    memset(&msg, 0, sizeof(msg));
    expect_refused("CLOCK", csp_cmp_clock, &msg);

    memset(&msg, 0, sizeof(msg));
    expect_refused("IDENT", csp_cmp_ident, &msg);

    /* A wrong length or a reply-typed packet must not reach the stock handler either. */
    memset(&msg, 0, sizeof(msg));
    strncpy(msg.if_stats.interface, CSP_ZMQHUB_IF_NAME, sizeof(msg.if_stats.interface) - 1);
    msg.type = CSP_CMP_REQUEST;
    msg.code = CSP_CMP_IF_STATS;
    csp_transaction_w_opts(CSP_PRIO_NORM, NODE, CSP_CMP, TIMEOUT_MS, &msg, 2, &msg,
                           CMP_SIZE(if_stats), CSP_O_CRC32);
    if (msg.type == CSP_CMP_REPLY) {
        fprintf(stderr, "node answered a truncated IF_STATS request\n");
        failures++;
    }

    csp_reboot(NODE);
    csp_shutdown(NODE);
    usleep(200000);

    /* Positive controls: statistics and ping still work. */
    memset(&msg, 0, sizeof(msg));
    strncpy(msg.if_stats.interface, CSP_ZMQHUB_IF_NAME, sizeof(msg.if_stats.interface) - 1);
    if (csp_cmp_if_stats(NODE, 1000, &msg) != CSP_ERR_NONE || msg.type != CSP_CMP_REPLY) {
        fprintf(stderr, "node did not answer IF_STATS\n");
        failures++;
    }
    if (csp_ping(NODE, 1000, 1, CSP_O_NONE) < 0) {
        fprintf(stderr, "node stopped answering ping\n");
        failures++;
    }
    if (failures == 0) printf("service guard passed for CSP v%s node %u\n", argv[1], NODE);
    return failures == 0 ? 0 : 1;
}
