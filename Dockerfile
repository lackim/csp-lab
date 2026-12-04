# csp-lab up --libcsp-path selects another source with a named build context.
ARG CSP_LAB_LIBCSP=libcsp-pinned

FROM scratch AS libcsp-pinned
COPY vendor/libcsp /

FROM ${CSP_LAB_LIBCSP} AS libcsp

FROM debian:bookworm-slim@sha256:734a72b3d6142a71993b4bc580ca01d8ca687f77a2c422d96a961d3376b179bc AS native-source
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake ninja-build patch pkg-config libzmq3-dev && \
    rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY CMakeLists.txt ./
COPY native ./native
COPY patches ./patches
COPY --from=libcsp / ./vendor/libcsp

# libcsp 1.x (LGPL-2.1) for --legacy-node, linked dynamically so it can be replaced.
FROM debian:bookworm-slim@sha256:734a72b3d6142a71993b4bc580ca01d8ca687f77a2c422d96a961d3376b179bc AS legacy-build
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential python3 pkg-config libzmq3-dev && \
    rm -rf /var/lib/apt/lists/*
WORKDIR /legacy
COPY vendor/libcsp-1 ./libcsp-1
COPY native/legacy_node.c ./
RUN cd libcsp-1 && \
    ./waf configure --with-os=posix --enable-if-zmqhub --enable-crc32 --enable-hmac \
      --enable-rdp --enable-shlib && \
    ./waf build && cd .. && \
    gcc -O2 -Wall -Wextra -Werror -Wshadow legacy_node.c -I libcsp-1/include \
      -I libcsp-1/build/include -L libcsp-1/build -lcsp -lzmq -lpthread \
      -Wl,-rpath,/usr/local/lib/csp-lab-legacy -o csp-lab-legacy

FROM native-source AS build
ARG CSP_LAB_LIBCSP_PATCH=REQUIRED
ARG CSP_LAB_LIBCSP_SOURCE=pinned
ARG CSP_LAB_LIBCSP_REV=
RUN cmake -G Ninja -B build -DCMAKE_BUILD_TYPE=Release \
      -DCSP_LAB_LIBCSP_PATCH="$CSP_LAB_LIBCSP_PATCH" \
      -DCSP_LAB_LIBCSP_SOURCE_KIND="$CSP_LAB_LIBCSP_SOURCE" \
      -DCSP_LAB_LIBCSP_REV="$CSP_LAB_LIBCSP_REV" && \
    cmake --build build --target csp-lab-native zmqproxy

FROM native-source AS native-tests
COPY test/native-bounds ./test/native-bounds
COPY --from=legacy-build /legacy/libcsp-1/build/libcsp.so /usr/local/lib/csp-lab-legacy/libcsp.so
COPY --from=legacy-build /legacy/csp-lab-legacy /usr/local/bin/csp-lab-legacy
RUN cmake -G Ninja -B build -DCMAKE_BUILD_TYPE=Debug -DCSP_LAB_BUILD_TESTS=ON \
    -DCMAKE_C_FLAGS='-fsanitize=address -fno-omit-frame-pointer' \
    -DCMAKE_EXE_LINKER_FLAGS='-fsanitize=address' && \
    cmake --build build --target csp-lab-frame-tests csp-lab-frame-injector \
    csp-lab-service-guard csp-lab-native zmqproxy
ENV ASAN_OPTIONS=detect_leaks=0:abort_on_error=1
ENTRYPOINT ["bash", "/app/test/native-bounds/run.sh"]

FROM debian:bookworm-slim@sha256:734a72b3d6142a71993b4bc580ca01d8ca687f77a2c422d96a961d3376b179bc
RUN apt-get update && apt-get install -y --no-install-recommends libzmq5 && \
    rm -rf /var/lib/apt/lists/*
COPY --from=build /app/build/csp-lab-native /usr/local/bin/csp-lab-native
COPY --from=build /app/build/vendor/libcsp/examples/zmqproxy /usr/local/bin/zmqproxy
COPY --from=build /app/build/libcsp-build.json /usr/share/csp-lab/libcsp-build.json
COPY --from=legacy-build /legacy/libcsp-1/build/libcsp.so /usr/local/lib/csp-lab-legacy/libcsp.so
COPY --from=legacy-build /legacy/csp-lab-legacy /usr/local/bin/csp-lab-legacy
COPY LICENSE /usr/share/licenses/csp-lab/LICENSE
COPY --from=libcsp /LICENSE /usr/share/licenses/libcsp/LICENSE
COPY --from=libcsp /AUTHORS /usr/share/licenses/libcsp/AUTHORS
COPY patches/libcsp /usr/share/licenses/libcsp/patches
COPY vendor/libcsp-1/COPYING /usr/share/licenses/libcsp-1/COPYING
COPY native/zmq_frame.h /usr/share/licenses/libcsp/patches/csp_lab_zmq_frame.h
COPY THIRD_PARTY_NOTICES.md /usr/share/licenses/csp-lab/THIRD_PARTY_NOTICES.md
USER 10001
ENTRYPOINT ["/usr/local/bin/csp-lab-native"]
