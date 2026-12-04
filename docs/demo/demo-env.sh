# Sourced, hidden, at the start of demo.tape. Run from the csp-lab checkout.
# LIBCSP: a libcsp checkout with the #1048 fix branch checked out.
export LAB="$PWD"
export LIBCSP="${LIBCSP:-$PWD/../libcsp}"
export XDG_STATE_HOME="$(mktemp -d)"
export CSP_LAB_PROJECT=csp-lab-demo
export PS1='$ '

docker build -q -t csp-lab-demo-unit -f "$LAB/docs/demo/Dockerfile.unit" "$LAB/docs/demo" >/dev/null

# libcsp unit tests in a Linux container (routing table on, default size 10).
unit() {
  docker run --rm -v "$PWD:/src:ro" csp-lab-demo-unit bash -c \
    'cmake -S /src -B /b -G Ninja -DCSP_USE_RTABLE=ON -DCSP_BUILD_SAMPLES=OFF >/dev/null 2>&1 \
     && cmake --build /b --target csp_tests >/dev/null \
     && CK_FORK=yes /b/unittests/csp_tests 2>&1 | grep -E "^[0-9]+%|1048"' \
    | sed -E 's#^/src/unittests/##; s#:F:route:# FAIL #; s#:0: Assertion .* failed:#:#'
}

lab() { uv run -q --project "$LAB" csp-lab "$@"; }
