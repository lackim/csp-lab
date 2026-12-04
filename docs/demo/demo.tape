# Regenerate from the csp-lab checkout: vhs docs/demo/demo.tape
# Needs vhs, Docker, uv, jq, and LIBCSP pointing at a libcsp checkout on the
# fix branch for #1048 (default ../libcsp). See docs/demo/README.md.
Output docs/demo/csp-lab-demo.gif

Require docker
Require uv
Require jq

Set Shell bash
Set FontSize 16
Set Width 1200
Set Height 640
Set Padding 20
Set TypingSpeed 30ms
Set WaitTimeout 300s
Set WaitPattern /\$\s*$/

Hide
Type `source docs/demo/demo-env.sh && cd "$LIBCSP"` Enter
# Warm the Docker build cache so the visible `up` does not compile from scratch.
Type `lab up --protocol 2 --libcsp-path "$PWD" >/dev/null && lab down >/dev/null; clear` Enter
Wait
Show

Type "# libcsp #1048: a route in the last routing table slot is never found" Enter
Sleep 1s
Type "git log --oneline -2" Enter
Sleep 2.5s

Type "git switch -q --detach HEAD~1   # regression tests only, no fix" Enter
Type "unit" Enter
Wait
Sleep 3.5s

Type "git switch -q -   # with the fix" Enter
Type "unit" Enter
Wait
Sleep 3s

Type "# run the fixed libcsp as a CSP v2 network: hub, nodes, and probe" Enter
Type `lab up --protocol 2 --libcsp-path "$PWD" --json | jq '.libcsp | del(.path)'` Enter
Wait
Sleep 3s
Type "lab ping 2 | jq -c . && lab ping 3 | jq -c ." Enter
Wait
Sleep 2s
Type "lab down | jq -c ." Enter
Wait
Sleep 3s
