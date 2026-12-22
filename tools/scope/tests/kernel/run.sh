#!/bin/bash
# The USB half of this tool on a real Linux kernel, without the scope and without touching this computer's kernel: an
# ordinary container runs an emulated machine, and that has the pretend scope on its USB. About two minutes, and a 1 GB
# image the first time. Not part of the test suite: run it after a change to usbfs.py, hantek.py or stream.py.
#
#     tests/kernel/run.sh            (docker rmi ddt-scope-kernel to clean up)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
tool=$(cd "$here/../.." && pwd)
docker build -q --memory 3g -t ddt-scope-kernel "$here" >/dev/null
docker run --rm --memory 3g --cpus 4 --network none --cap-drop ALL \
    -v "$here:/kernel:ro" -v "$tool/oscilloscope:/tool/oscilloscope:ro" -v "$(readlink -f "$tool/benchkit"):/tool/benchkit:ro" ddt-scope-kernel bash -c '
    exec timeout 800 qemu-system-x86_64 -m 1500 -smp 3 -accel tcg,thread=multi -cpu max -nographic -no-reboot \
        -kernel $(ls /boot/vmlinuz-* | head -1) -initrd $(ls /boot/initrd.img-* | head -1) \
        -virtfs local,path=/,mount_tag=root,security_model=none,readonly=on,id=root \
        -append "console=ttyS0 quiet root=root rootfstype=9p rootflags=trans=virtio,version=9p2000.L,msize=262144 ro init=/kernel/init.sh"' |
    tr -d '\r' | grep --line-buffered -oE '(ok    |FAIL  |ALL GOOD|[A-Za-z]*Error).*|[0-9]+ FAILED' | tee /dev/stderr | grep -q '^ALL GOOD'
