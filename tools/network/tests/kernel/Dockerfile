# What a Raspberry Pi has, as far as the test ports need it.
FROM python:3.13-slim-trixie
RUN apt-get update -qq && apt-get install -y -qq iproute2 ethtool tcpdump wpasupplicant hostapd dnsmasq procps >/dev/null
RUN useradd -r ddt-network
