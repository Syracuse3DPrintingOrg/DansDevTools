#!/usr/bin/env bash
# Test ports against the real kernel, in throwaway containers. Needs Docker. Each part has a container of its own, and
# they run beside each other: about half a minute. A part's name runs that one alone.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
docker build -q -t ddt-network-kernel-test "$here" >/dev/null
one() {
  docker run --rm --cap-add NET_ADMIN --cap-add SYS_ADMIN --cap-add NET_RAW --security-opt apparmor=unconfined --security-opt systempaths=unconfined \
    -v "$here/../..:/src:ro" ddt-network-kernel-test timeout 200 python3 /src/tests/kernel/inside.py "$1" 2>&1 | sed "s/^/$1: /"
}
[ $# -gt 0 ] || set -- ports sign_in pair packets wire direct measure
pids=()
for part in "$@"; do one "$part" & pids+=($!); done
bad=0
for pid in "${pids[@]}"; do wait "$pid" || bad=1; done
exit $bad
