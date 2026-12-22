#!/bin/bash
# The virtual machine's first and only program.
mount -t proc proc /proc; mount -t sysfs sys /sys; mount -t devtmpfs dev /dev 2>/dev/null; mount -t tmpfs tmp /tmp; mount -t tmpfs run /run
export PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/tmp
python3 /kernel/guest.py 2>&1
echo o > /proc/sysrq-trigger
sleep 5
