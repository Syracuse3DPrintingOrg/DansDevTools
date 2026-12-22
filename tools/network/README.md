# Network Tester

The handheld a technician plugs into a wall socket: is this network working,
what is on it, which switch port is this, and where is it slow. With one or
two USB network adapters it also joins networks as a test port, measures
cables and lines, and sits in the middle of a wire.

The screen is at `http://<device>:8820/panel`, and the same page works at a
desk. It tests the Ethernet port with a cable in it (or the one picked in
Settings), and never takes that link down or changes its address.

| Page | Answers | With |
|---|---|---|
| Check | Is this network working? | One button: cable and link, address, router, name lookup, internet, time. It names the first thing that is wrong and what to do about it. It also runs by itself when a cable goes in |
| AutoTest | Is this socket as it should be? | A profile with your own limits, run the same way at every jack, and a list of results to export |
| Devices | What is on this network? | A sweep of the attached network, then each device's name, maker, kind and why, open ports, and the version and state of those that tell |
| Switches | What do the switches say? | SNMP: every port, its speed, load and errors, the device on it, a list of problems, a map, and the way between two devices |
| Port | Which switch port is this cable in? | LLDP and CDP from the switch, the VLANs in tagged traffic, power over Ethernet, and a way to blink the port's light. Test Ports are here too |
| Speed and Path | Is it slow, and where? | Pings to several places side by side, the path hop by hop, Performance (rate, loss, delay and jitter), iperf3 on the LAN and a speed test to the internet |
| Capture | Who talks to whom? | Packets in a pcap file, with filters, protocols, conversations and the packets themselves |
| Lookups | One question | DNS, a port, the open ports of a device, a certificate, the owner of a name or address, a MAC address, a subnet, and a Wi-Fi code for a phone to scan |

## Check

| Step | Looks at |
|---|---|
| Cable and Link | Speed, duplex, what each end offers, errors since the cable went in, and how much is sent to everybody |
| Address | DHCP or set by hand, the lease, whether another device uses the address, and how many DHCP servers answer |
| Router | Ping, loss, and whether two devices claim its address |
| Name Lookup | Each DNS server: how long it takes, and whether it makes answers up |
| Internet | Connections and ping to two providers, a sign-in page in the way, and IPv6 |
| Time | A time server, and this device's clock against it |

The last 200 checks are kept. A check says what changed since the one before
on the same network, and Export This Check saves it as a report to send. A
network is known again by its router's MAC address and its range.

## AutoTest

A profile holds what a good socket is: the lowest speed, the PoE class, the
VLAN, 802.1X, DHCP or a fixed address, how quickly DHCP, the router and DNS
have to answer, the switch port that is expected, and up to 12 targets (ping,
a TCP port, a web page with certain words on it). Each run is kept with the
name of the jack, and Export CSV gives the whole list.

| Run on | What it does |
|---|---|
| This device's own port | Looks at the link and address it has. It does not sign in, join a VLAN or ask for a new address |
| A test port | Does all of it, as a new device on that socket would |

An 802.1X password is asked for at each run and not kept. The sign-in shows
the certificate the server gave and accepts any: it tests the port, and is not
a check of the server.

## Test ports

Port, Test Ports lists the USB network adapters. Use as Test Port moves one
into a network of its own, where nothing on it can reach this device's own
connection: a wrong DHCP answer or a loop on the test network stays there. Give
Back, unplugging it or stopping the tool returns it.

| With | You can |
|---|---|
| One adapter | Join a network or VLAN by DHCP or with a fixed address, run AutoTest, capture, offer one speed only, and change the MAC address and packet size |
| Two adapters | Measure a cable, a switch or a whole line between them (Performance), or join them as one wire, capture what goes through it, and add delay, jitter, loss or a lower rate |

A built-in port, and an adapter this device is reached through, are refused.

What a USB adapter cannot do, and a cable tester can: draw PoE power to prove
it, find how far away a cable is broken (Cable Test asks, and nearly every USB
chip says no), map the wires of a cable with no link, and send a tone. An
adapter in a USB 2 socket carries about 300 Mb/s.

## Performance

Numbered frames go from one end to the other and are counted there. The two
ends are two test ports, or this device and a second DDT device where Be the
Other End is on (it turns itself off after an hour, and sends only to the
device that asks).

| Test | Says |
|---|---|
| Service | Whether a stream at a rate, frame size and priority stays inside limits for loss, delay and jitter, for up to 24 hours |
| Capacity | The most that gets through without loss for each frame size, by the method of RFC 2544 |
| Cable | How many frames are lost at full rate both ways, and how small an error rate that proves |

Frames this device could not take in itself are counted apart and never blamed
on the line, and a limit that is this device's own is marked as such. A
Raspberry Pi 4 fills a gigabit with 1518 byte frames, and not with 64 byte
ones. Between two test ports the delay is exact. Two devices have two clocks,
so there it is worked out as half of there and back, and left out when frames
go one way only.

## Switches

SNMP has to be on in the switch, and a login added here: version 1, 2c, or 3
with MD5 or SHA and AES. Find Switches asks every device on this network once
with those logins. Nothing is written to any device. The counters are read
twice, 6 seconds apart, for the load and for errors that happen now.

The device on a port comes from the switch's table of MAC addresses, and its
name from the Devices page. Map and Path need switches that name each other
with LLDP or CDP. DES encryption (version 3) is not offered.

### Cable Test

An Omada switch can measure the cable on a port: each pair good, broken or
shorted, and how far away (it does not tell lengths under 10 m apart). Cable
Test in the Switches page's menu asks its controller for it: a gateway with a
built-in controller, an OC200, or the software, version 6. Add the controller
with an account that may change things, best one made for this tester.

A test needs writes to be on and a confirmation, which names the devices that
lose their connection for some seconds. Uplinks and fibre ports are left out by
the controller, and the ports this tester is itself reached through by the tool.
"Good" for four pairs does not prove the wires are in the right order.

## Capture

tcpdump writes the file: up to 500 MB each, 30 captures and 1 GB in all, and
the oldest go first. Behind an ordinary switch port you see this device's own
traffic and what is sent to everybody. For another device's traffic, use a
mirror port, or two adapters as one wire.

## Devices

A sweep asks every address with ARP, asks the groups (mDNS, UPnP,
WS-Discovery), and looks once at each device it does not know: about 45
common ports, its front page, and its maker's own open address (ESPHome,
Shelly, Tasmota, WLED, Hue, Sonos, Roku, Google Cast). Nothing is sent to a
printer's port, no password is tried, and a maker's address is asked only
when something else points at that maker. While the page is open, a quiet
sweep each minute keeps the list fresh.

A network of more than 1,024 addresses is not swept whole: the 254 around the
device's own are asked. Sweep Another Range takes a private range of up to
1,024 addresses that the network can reach. Public ranges are refused.

Hold a device to name it or to watch it with ping. Watch for New Devices in
Settings sweeps every 5 minutes and leaves a notification.

## Port

Managed switches introduce themselves every 30 seconds (LLDP) or 60 (CDP).
Blink Port Light sends three short bursts of about 60 small frames a second
and pauses, to an address that switches keep to themselves, so the light of
this port flashes and the others do not. Some unmanaged switches pass those
frames on, and more lights then flash with it.

## With writes on

```
ddt allow-writes network <device>    # a Dev device only
```

| Then it can | How |
|---|---|
| Wake a device | Wake on LAN, from the device's page, after a confirmation |
| Ask the switch at once | It introduces itself with LLDP, after a confirmation. Many switches answer a new neighbour within seconds |

| Measure a cable | An Omada switch does it, after a confirmation |
| Send more than 10 Mb/s through a network | Performance, after a confirmation. Two test ports with one cable between them need neither |
| Give a test port another MAC address | Port Settings, after a confirmation |
| Make a wire worse | Delay, jitter, loss and rate on two joined adapters, after a confirmation |

Everything else works without: it measures, and changes no device.

## What it talks to outside

| Service | When | What it is sent |
|---|---|---|
| 1.1.1.1, 8.8.8.8 | Check, Ping | Connections, pings, and DNS questions for `one.one.one.one` and a made-up name under `example.com` |
| connectivitycheck.gstatic.com, nmcheck.gnome.org | Check | One request for a page known to be empty, to find a sign-in page |
| pool.ntp.org | Check | One time request |
| speed.cloudflare.com | Internet Speed, after it says how much data it will use | Filler data |
| rdap.org and the registries | Owner | The public name or address typed. Private ones are answered here |

Everything else, the makers of MAC addresses included, is looked up on the
device.

## Permissions and programs

The unit gives the tool `CAP_NET_RAW` for ARP, LLDP, CDP, the DHCP question
the port light and captures, and nothing else. Without it the Port page says so, and
sweeps fall back on the kernel's own table. Pings and paths need no
permission. A small root service, `ddt-network-helper`, sets USB adapters aside.
The program on a test port runs as the tool's own user, with rights over that
port only. SNMP logins are in `snmp.json` and the Omada login in `omada.json` in
the state folder, readable by the tool alone. `ethtool`, `iproute2`, `iperf3`, `tcpdump` and `wpasupplicant` come
from Debian; NetworkManager
is read when it is there.

`oui.tsv.gz` is made from the IEEE's own registries by `scripts/make_oui.py`,
one prefix and maker a line.

## Tests

```bash
uv run pytest -q
```

They use fakes and this machine's loopback: no network, no hardware.

```bash
tests/kernel/run.sh                  # test ports against the real kernel, in containers
uv run python tests/demo.py 8931     # the pages on a made-up network
```
