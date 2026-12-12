# csp-lab

A local CubeSat Space Protocol test environment powered by [libcsp](https://github.com/libcsp/libcsp). Run your application image beside two demo nodes and a ZMQ hub in Docker, then check real request/reply behavior with Python and pytest. The CLI and MCP server provide lab diagnostics.

![libcsp #1048: regression tests fail, pass with the fix, then csp-lab builds a CSP v2 network from the fixed checkout and pings its nodes](https://raw.githubusercontent.com/lackim/csp-lab/main/docs/demo/csp-lab-demo.gif)

The recording replays a [libcsp bug fix](https://github.com/lackim/csp-agent-skills/blob/main/examples/rtable-last-slot-1048.md) checked with `--libcsp-path` ([how it is made](https://github.com/lackim/csp-lab/blob/main/docs/demo/README.md)).

## Quick start

With [uv](https://docs.astral.sh/uv/) and Docker Compose installed and Docker running:

```sh
uvx csp-lab up --protocol 2
uvx csp-lab ping 2
uvx csp-lab down
```

The published [Python package](https://pypi.org/project/csp-lab/) uses its matching [prebuilt Docker image](https://github.com/lackim/csp-lab/pkgs/container/csp-lab), so this does not require a source checkout or a local libcsp build. The image is pulled only when it is not already present locally, so later starts work offline. You can also install the CLI with `uv tool install csp-lab` and run `csp-lab` directly.

## Why use it?

The lab gives you a repeatable place to try CSP v1 and v2, check whether simulated nodes respond, and inspect failures through the CLI or MCP tools. It is useful when developing CSP integrations or experimenting with an MCP client without arranging physical CubeSat hardware.

The Python `Lab` API also accepts up to eight user-owned application images via
`Node(address=5, image="my-service:dev")`. See the [independent C application](https://github.com/lackim/csp-lab/blob/main/examples/custom-node/README.md)
for the container contract, image preparation, readiness, and stop/start example.
`lab.request(5, port=10, payload=b"hello")` returns raw application reply bytes;
the example checks the service's result, binary boundaries, and timeout behavior.
Custom nodes currently belong to the Python API; CLI and MCP use the demo nodes.

`Lab` saves failure diagnostics under `artifacts/csp-lab` on startup failure or
an exception leaving its context. Pytest also snapshots failures in shared labs
before teardown; use `--csp-lab-artifacts DIRECTORY` to choose its directory.
Fixture snapshots follow pytest's final outcome: skips and expected failures
create no bundle, while strict XPASS failures do.
Each bundle keeps a manifest and the last 200 lines per service, with a 2 MiB
total limit, five-second capture budget, and at most 20 bundles per lab. The
saved path is printed and remains after container cleanup. The manifest records
status, image IDs, operation parameters, and the exception class; it excludes
environments, payloads, probe output, and exception/assertion text. Service logs
are captured verbatim and can contain application data. Use
`Lab(artifacts_dir=None)` or pytest `--csp-lab-artifacts none` to disable capture.

## Requirements

- Python 3.10 or newer and uv
- Docker with Compose

The native code is built against the pinned `libcsp` v2.1 submodule. That library supports CSP protocol v1 and v2 at runtime. The Docker image uses Linux because recent libcsp releases do not provide maintained native macOS support. See [versioning policy](https://github.com/lackim/csp-lab/blob/main/docs/versioning.md) for the supported combinations.

Lab state is stored in `~/.local/state/csp-lab` or under `XDG_STATE_HOME` when set, so commands work from any directory.

Start and stop operations using the same state directory are protected by a process lock. An overlapping operation fails with a retry message. State is saved atomically; if a state file is corrupt or unsupported, `csp-lab down` can still stop the lab and remove that file. If `down` cannot finish Docker cleanup, it retains the state so you can retry.

If a lab was started by the earlier checkout-based CLI, run `csp-lab down` from that checkout once before switching to `uvx` from another directory. The CLI recognizes and removes the earlier path-based Docker project there.

To test CSP v1, start a fresh lab with `up --protocol 1`. `up` refuses to change the protocol of an existing lab; run `down` first. The two versions never share a running network.

`up` waits up to 30 seconds for both demo nodes to answer a CSP ping. The CLI commands are `up`, `down`, `status`, `topology`, `ping <address>`, and `doctor`. `status` checks whether the hub and both nodes are running in Docker. Use `--json` for machine-readable output. `ping` and `doctor` return a nonzero exit code when a node does not respond. Addresses must be 1–31 for CSP v1 or 1–16383 for CSP v2. The demo nodes use addresses 2 and 3; the probe uses address 4.

Since 0.5.0, three commands exercise a node beyond ping:

- `send <address> [--port 10] [--payload HEX] [--timeout-ms 1500]` sends one packet to an application port (10–63) and prints the reply as hexadecimal. The demo nodes echo on port 10. It sends once, without retries, and exits nonzero when no reply arrives.
- `stats <address>` reads the node's free packet buffers through the standard `CSP_BUF_FREE` service and its ZMQ interface counters (`tx`, `rx`, `txError`, `rxError`, `drop`, `frame`, bytes) through CMP `IF_STATS`.
- `soak <address> [--count 1000] [--size 64]` echoes packets one at a time through port 10 and compares the statistics before and after. It reports `sent`, `received`, `mismatched`, `lost`, `buffersLost`, and the increase of each error counter, and exits nonzero unless every echo returned intact with no buffer lost and no error counter raised. Use it to check a libcsp change for buffer leaks and dropped packets.
- `fault node-kill [--node 3]` kills a demo node with SIGKILL while a 10000-packet soak runs on the other one, then starts it again. `fault hub-restart` kills the ZMQ hub and starts it again. Each reports `held` and a list of invariants with what was observed: the other node lost no packet or buffer, the killed node or both nodes answer ping within 30 s (`recoveryMs`), no other container restarted, and after a hub restart each node has its buffers back. It exits nonzero when any invariant did not hold. Use it to check that a libcsp change survives a peer or hub going away.

### libcsp 1.x nodes

Since 0.6.0, a lab on CSP v1 can run one or both demo nodes on libcsp 1.x, which much flight software still uses, beside libcsp 2.x for the hub, the probe, and the other node:

```sh
uvx csp-lab up --protocol 1 --legacy-node 3
uvx csp-lab soak 3
```

The legacy node serves the same things as a 2.x demo node: ping, echo on port 10, `CSP_BUF_FREE`, and CMP `IF_STATS` only. So `ping`, `send`, `stats`, `soak`, `doctor`, and the MCP tools work on it unchanged. `up`, `status`, `topology`, and `doctor` list it under `legacyNodes`. It is built from the `libcsp-1` branch at a pinned commit; see [versioning](https://github.com/lackim/csp-lab/blob/main/docs/versioning.md) for what was tested and what a mixed network does not cover, such as routing through a `via` node.

## MCP

Start the lab first, then configure an MCP client to launch `csp-lab mcp` over stdio:

```json
{
  "mcpServers": {
    "csp-lab": {
      "command": "uvx",
      "args": ["csp-lab", "mcp"]
    }
  }
}
```

With `uv tool install`, set the command to `csp-lab` and the argument to `mcp`. GUI clients may not see the shell's `PATH`; use the full path to `uvx` or the installed `csp-lab` executable when needed. For a local clone after `uv sync`, use `/absolute/path/to/csp-lab/.venv/bin/csp-lab` as the command. Keep the lab running in a separate terminal while using the MCP tools.

The stdio server provides `csp_topology`, `csp_ping`, `csp_diagnose`, and `csp_stats`, which are read-only, `csp_send` and `csp_soak`, which send packets to application ports and are annotated as not read-only, and `csp_fault`, which runs the `fault` scenarios and is annotated as destructive: it kills and restarts lab containers. No tool reboots or shuts down a node through CSP, reads or writes node memory, or changes routes. The demo nodes bind ping, `CSP_BUF_FREE`, the CMP port, and echo on port 10. Their CMP handler answers `IF_STATS` only and drops `PEEK`, `POKE`, `ROUTE_SET`, `CLOCK`, and `IDENT`; reboot and shutdown ports are not bound. `csp_send` reaches only ports 10–63.

## Python tests

The package includes a context-managed Python API and an automatically discovered pytest fixture. Install `csp-lab[pytest]` in your test environment, or use `uv sync --locked` from a clone. Custom nodes and raw application requests require 0.3.0 or newer; during development, use the checkout with `build=True`.

```python
from csp_lab import Lab

with Lab(protocol=2) as lab:
    assert lab.ping(2).reachable
    print(lab.topology().nodes)
```

```python
import pytest

@pytest.mark.csp_lab(protocol=2)
def test_node_responds(csp_lab):
    assert csp_lab.ping(2).reachable
```

To test an application image, build the [independent uppercase example](https://github.com/lackim/csp-lab/blob/main/examples/custom-node/README.md), then use:

```python
import pytest
from csp_lab import Node

@pytest.mark.csp_lab(nodes=(Node(5, "uppercase-node:dev"),))
def test_application(csp_lab):
    assert csp_lab.request(5, port=10, payload=b"hello") == b"HELLO"
```

Tests using `csp_lab` share a lab for the pytest session by default, keyed by
protocol, native-build setting, and normalized nodes (address and image reference).
Reordering the same nodes shares a lab; changing an image, address, or protocol
creates another. Use `@pytest.mark.csp_lab(scope="function", nodes=(...))` for
stop/start tests. The nearest marker supplies the whole configuration; marker
values are not merged, and every level is validated. If a shared lab fails to start, the remaining tests with that configuration fail immediately with the original error rather than starting it again. The fixture skips when Docker or Compose is unavailable. An interrupted process can leave containers behind: list their project names with `docker ps -a --filter label=com.docker.compose.project --format '{{.Label "com.docker.compose.project"}}' | sort -u`, then run `csp-lab cleanup <csp-lab-py-project>` for the affected project.

Each probe is created stopped on the lab's private network and started only after
Docker acknowledges its ID. The caller confirms removal before returning its
result, including after a timeout or interruption. If cleanup cannot be confirmed,
that `Lab` rejects further operations; exit its context and use the reported
cleanup command to recover. A killed worker's probe containers are also covered
by project cleanup.

The lab network is a Docker `internal` network: hub, nodes, custom nodes, and
probes reach each other but nothing outside the host, so a node image under test
cannot reach the internet. Probes refuse to start on a lab network that is not
internal, such as one started by csp-lab 0.6 or earlier; run `down` and `up` again.

## Local development

From a clone of this repository:

```sh
git submodule update --init --recursive
uv sync --locked
uv run --locked csp-lab up --protocol 2 --build
uv run --locked csp-lab ping 2 --json
uv run --locked csp-lab doctor --json
uv run --locked csp-lab down
```

`--build` compiles the native image from this checkout, so it needs the libcsp submodule. Without `--build`, the CLI uses the image matching its own version from GHCR.

### Testing your own libcsp

Since 0.4.0, to run the hub, demo nodes, and probe on a libcsp branch of your own, such as a fix you are preparing, point `up` at that checkout:

```sh
uv run --locked csp-lab up --protocol 2 --libcsp-path ../libcsp
uv run --locked csp-lab doctor --json
```

This is the layer 2 check in the `verify` skill of [csp-agent-skills](https://github.com/lackim/csp-agent-skills), agent skills for libcsp work; its [case study of libcsp #1048](https://github.com/lackim/csp-agent-skills/blob/main/examples/rtable-last-slot-1048.md) shows a full run. `--libcsp-path` implies `--build` and still needs this repository's checkout for the Dockerfile. A compile error in your tree fails `up` and shows the compiler output. `up`, `status`, and `doctor` report a `libcsp` object with `source` (`local`), `path`, `version` from libcsp's `CMakeLists.txt`, `revision` (the checkout's commit, with `-dirty` when it has uncommitted changes), and `labPatch`. The lab's [ZMQ frame guard](https://github.com/lackim/csp-lab/blob/main/patches/libcsp/README.md) is applied when it applies cleanly. Otherwise `labPatch` is `skipped` and your libcsp runs unmodified. Your branch must stay API-compatible with libcsp 2.1 for the lab's native node program to build. Custom node images build their own libcsp and are not affected by this option. With 0.5.0 or newer, follow `doctor` with `csp-lab soak 2` on each protocol to check the build for lost buffers and packets.

## What is tested

`uv run --locked pytest` checks protocol validation, unavailable Docker, cleanup after a failed start, and unresponsive nodes without requiring Docker. Run `uv run --locked ruff check src/csp_lab tests examples/custom-node/tests` and `uv run --locked mypy src/csp_lab` for lint and types. The Docker integration flow exercises real libcsp, ZMQ, CLI/MCP, custom images, raw requests, failure artifacts, and pytest for both protocols. It checks that a container on the lab network cannot reach the internet while one on the default bridge can. It requires the intentionally broken image to fail the same application assertion after readiness ping succeeds:

```sh
bash test/integration.sh
```

`bash test/native-bounds.sh` builds a separate AddressSanitizer image, verifies
frame boundaries directly, and injects malformed ZMQ frames into a live hub and
node for both protocol versions. It also checks that a node refuses every
management request except interface statistics, and that a 300-packet soak
loses no packets or buffers. The build applies the documented
[local libcsp guards](https://github.com/lackim/csp-lab/blob/main/patches/libcsp/README.md) without modifying the pinned submodule.

The GitHub Actions workflow is configured to run both checks on Ubuntu with Docker Compose. The integration script uses its own temporary `XDG_STATE_HOME` and unique `CSP_LAB_PROJECT`, and cleans only those resources on exit, including after a failure. It does not adopt checkout-based legacy labs. If cleanup fails, it reports the project and retains the temporary state for recovery.

## Scope and license

This lab uses the pinned libcsp release as a build dependency and selects CSP v1 or v2 as a runtime protocol. With `--legacy-node`, it also runs demo nodes on libcsp 1.x (LGPL-2.1, linked dynamically) on the same CSP v1 network. It does not mix CSP v1 and v2 wire formats in one lab. ZMQ is the only transport in this lab. The project is licensed under [MIT](https://github.com/lackim/csp-lab/blob/main/LICENSE); the libcsp submodule retains its own license. Thanks to the libcsp and ZeroMQ projects that make the image possible; their licenses and source links are listed in [THIRD_PARTY_NOTICES.md](https://github.com/lackim/csp-lab/blob/main/THIRD_PARTY_NOTICES.md).
