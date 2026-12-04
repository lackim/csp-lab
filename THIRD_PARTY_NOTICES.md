# Third party notices

The container image includes these components. Their original notices and license
terms remain in the image.

| Component | Source | License and notice location in the image |
| --- | --- | --- |
| libcsp v2.1 | [libcsp](https://github.com/libcsp/libcsp/tree/v2.1) | MIT; `/usr/share/licenses/libcsp/LICENSE` and `AUTHORS` |
| libcsp 1.x, branch `libcsp-1` at `affe7a62` | [libcsp-1 source](https://github.com/libcsp/libcsp/tree/affe7a62480c2e3840378d5bf14d4924019b5f2f) | LGPL-2.1; `/usr/share/licenses/libcsp-1/COPYING`. Built unmodified as the shared library `/usr/local/lib/csp-lab-legacy/libcsp.so`, used only by `csp-lab-legacy` |
| ZeroMQ (`libzmq5`, Debian bookworm package) | [Debian package](https://packages.debian.org/bookworm/libzmq5) | LGPL-3.0+ with a special exception and package-specific terms; `/usr/share/doc/libzmq5/copyright` |
| Debian base image and runtime packages | [Debian](https://www.debian.org/) | Individual package notices under `/usr/share/doc/` |

The libcsp build includes local frame-length guards for the ZMQ interface and hub
diagnostic receiver. The pinned source submodule is unchanged; the build applies
the documented patch and companion header in `patches/libcsp` and
`native/zmq_frame.h`. These are also shipped under
`/usr/share/licenses/libcsp/patches/` in the image.

The csp-lab source and its own MIT license are at
`/usr/share/licenses/csp-lab/LICENSE` in the image. The installed package versions
can be inspected with `dpkg-query -W` inside a container.

libcsp 1.x is linked dynamically so that it can be replaced: rebuild the
`libcsp-1` source at the commit above, or a modified copy, with
`./waf configure --with-os=posix --enable-if-zmqhub --enable-crc32 --enable-hmac --enable-rdp --enable-shlib`,
and mount the resulting `libcsp.so` over `/usr/local/lib/csp-lab-legacy/libcsp.so`.
The node program that uses it is `native/legacy_node.c` in this repository.
