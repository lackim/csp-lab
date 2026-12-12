# Versioning policy

Three version numbers matter here and they have different meanings:

| Layer | Current support | How it is selected |
| --- | --- | --- |
| libcsp library and API | v2.1, pinned as a Git submodule commit; or a local checkout | Build time (`--libcsp-path`) |
| CSP wire protocol | v1 or v2 | `csp-lab up --protocol 1` or `--protocol 2` |
| csp-lab CLI, Python, pytest, and MCP API | 0.7.x prototype | Project release |

The image builds its hub, probe, and demo nodes against libcsp v2.1. Selecting `--protocol 1` changes the wire format used by that library; it does **not** switch to libcsp 1.x. Since 0.6.0, `--legacy-node 2` or `--legacy-node 3` runs that demo node on libcsp 1.x instead, which needs `--protocol 1`. The two simulated nodes and the probe always use the same protocol setting. A running lab must be stopped before switching protocols.

Version 0.3 adds custom application images, raw request/reply, and pytest failure
diagnostics. Use the native image matching the Python package version; 0.2 images
do not implement the request mode. See the [0.3.0 changes](https://github.com/lackim/csp-lab/blob/main/docs/releases/0.3.0.md). Version 0.3.1 changes the probe
to ping several nodes at once, so 0.3.0 images do not work with it; see the
[0.3.1 changes](https://github.com/lackim/csp-lab/blob/main/docs/releases/0.3.1.md).
Version 0.4.0 can build the native image from a local libcsp checkout with
`up --libcsp-path`, and reports the libcsp source in `up`, `status`, and
`doctor`; see the [0.4.0 changes](https://github.com/lackim/csp-lab/blob/main/docs/releases/0.4.0.md).
A local checkout must stay API-compatible with libcsp 2.1 for the lab's native
program to build. A libcsp `develop` (2.2) checkout was checked by hand to build and pass `doctor` on both protocols.
Version 0.5.0 adds `send`, `stats`, and `soak` and the matching MCP tools. They
need the 0.5.0 image, whose nodes echo on port 10 and answer `CSP_BUF_FREE` and
CMP `IF_STATS`; see the [0.5.0 changes](https://github.com/lackim/csp-lab/blob/main/docs/releases/0.5.0.md).
Version 0.6.0 adds `--legacy-node`, which runs demo nodes on libcsp 1.x beside
libcsp 2.1 on one CSP v1 network. It needs the 0.6.0 image, which carries the
libcsp 1.x build; see the [0.6.0 changes](https://github.com/lackim/csp-lab/blob/main/docs/releases/0.6.0.md).
Version 0.7.0 runs the lab on an internal Docker network and adds `fault`
scenarios and the `csp_fault` MCP tool. Its probes refuse a lab started by 0.6
or earlier; run `down` and `up` again. See the [0.7.0 changes](https://github.com/lackim/csp-lab/blob/main/docs/releases/0.7.0.md).

## Updating libcsp 2.x

Update the pinned submodule in a dedicated change. Check the C API and ZMQ build, then run `uv run --locked pytest` and `bash test/integration.sh` for both wire protocols. Review the generated Docker image and record the new libcsp commit in the change. Keep the CLI and MCP output compatible within a csp-lab release unless a breaking change is intentional.

## Historical libcsp 1.x

libcsp 1.x has materially different build and API surfaces. The image carries a separate build of the `libcsp-1` branch (submodule `vendor/libcsp-1`, built with waf as a shared library) and a node program for it, `native/legacy_node.c`. It runs only when `--legacy-node` selects it; `--protocol` never switches library generations, because that option is reserved for the wire protocol.

A lab with `--legacy-node` is a mixed-library network on one CSP v1 wire format: libcsp 1.x and 2.x nodes on one ZMQ hub. It relies on the 2.x option `CSP_FIXUP_V1_ZMQ_LITTLE_ENDIAN` (on by default), and was tested on little-endian hosts only. Routing through a `via` node is not part of the lab: libcsp 2.x ignores `via` on ZMQ, so a 2.x node cannot route through a 1.x router. A mix of CSP v1 and v2 wire formats in one lab remains unsupported.

## Support matrix

| Native library | Wire protocol | Status |
| --- | --- | --- |
| libcsp v2.1 | CSP v1 | Tested locally; covered by the CI workflow |
| libcsp v2.1 | CSP v2 | Tested locally; covered by the CI workflow |
| Local libcsp 2.x checkout | CSP v1 and v2 | `--libcsp-path`; CI covers a clone of the pinned tree |
| libcsp 1.x (`libcsp-1` branch) beside v2.1 | CSP v1 | `--legacy-node`; covered by the CI workflow on x86-64 |
| Any library | Mixed CSP v1/v2 wire formats in one lab | Unsupported |
