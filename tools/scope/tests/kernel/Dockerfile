# A Debian with its kernel, QEMU to run it in, and sigrok to compare with. Built by run.sh.
FROM debian:trixie
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
    linux-image-amd64 qemu-system-x86 initramfs-tools python3 python3-numpy sigrok-cli sigrok-firmware-fx2lafw kmod >/dev/null
RUN printf '9p\n9pnet_virtio\nvirtio_pci\n' >> /etc/initramfs-tools/modules && update-initramfs -u -k all
