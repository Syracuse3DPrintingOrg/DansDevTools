#!/usr/bin/env bash
# Install the DDT console on this machine: a Raspberry Pi, a server or a PC, with 64-bit
# Raspberry Pi OS, Debian 12 or newer, or Ubuntu 24.04 or newer. Run it again to update.
#
#   ./install.sh                      the console, and every tool that suits this machine
#   ./install.sh --console-only       the console alone, to look after other devices
#   ./install.sh --port 8795          the port of the console (8795)
#   ./install.sh --local              the console answers on this machine only, not on the network
#   ./install.sh --password-stdin     read the console's password from standard input
#   ./install.sh --remove             take the console off again (its data stays)
#
# Everything it adds: /opt/ddt-console, /opt/ddt-python, /var/lib/ddt-console,
# /etc/ddt-console.env, the service and the user ddt-console, the command ddt-console, and,
# for the tools, the login ddt-deploy (see ddtlib/login.py) and /opt/ddt.
set -euo pipefail
# What is installed has to be readable by the services, whatever the person running this has set.
umask 022

APP=/opt/ddt-console
PYTHON=/opt/ddt-python
STATE=/var/lib/ddt-console
SETTINGS=/etc/ddt-console.env
SECRETS=/etc/ddt-console-secrets
UNIT=/etc/systemd/system/ddt-console.service
COMMAND=/usr/local/bin/ddt-console
PORT="" LISTEN="" TOOLS=yes PASSWORD=ask REMOVE=no LATER=no ADDED=no NEW_PASSWORD=""

say() { printf '\n%s\n' "$*"; }
fail() { echo "$*" >&2; exit 1; }
as_root() { if [ "$(id -u)" -eq 0 ]; then "$@"; else sudo "$@"; fi; }

while [ $# -gt 0 ]; do
  case "$1" in
    --console-only) TOOLS=no ;;
    --port) PORT="${2:?--port needs a number}"; shift ;;
    --local) LISTEN=127.0.0.1 ;;
    --password-stdin) PASSWORD=stdin ;;
    --remove) REMOVE=yes ;;
    -h|--help) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option $1. See ./install.sh --help" >&2; exit 2 ;;
  esac
  shift
done
HERE="$(cd "$(dirname "$0")" && pwd)"

[ -z "$PORT" ] || [[ "$PORT" =~ ^[0-9]{2,5}$ ]] || fail "--port needs a number"
if [ "$PASSWORD" = stdin ]; then IFS= read -r NEW_PASSWORD || true; fi
if [ "$(id -u)" -ne 0 ]; then
  command -v sudo >/dev/null || fail "Run this as root, or install sudo"
  # sudo -v alone asks for a password also where none is needed, when the login is in the sudo group as well.
  sudo -n true 2>/dev/null || sudo -v || fail "This needs administrator rights"
fi

if [ "$REMOVE" = yes ]; then
  as_root systemctl disable -q --now ddt-console.service 2>/dev/null || true
  as_root rm -rf "$APP" "$PYTHON" "$UNIT" "$COMMAND"
  as_root systemctl daemon-reload
  echo "The console is gone. Its data is in $STATE and its settings in $SETTINGS."
  echo "Installed tools keep running. To take away the login the console used:"
  echo "  sudo rm -f /etc/sudoers.d/ddt-deploy && sudo userdel -r ddt-deploy"
  exit 0
fi

[ -d /run/systemd/system ] || fail "This needs systemd. For Docker, see docs/INSTALL.md"
command -v apt-get >/dev/null || fail "This needs Raspberry Pi OS, Debian or Ubuntu"
case "$(uname -m)" in x86_64|aarch64) ;; *) fail "This needs a 64-bit system, and this one is $(uname -m)" ;; esac
[ "$(getconf LONG_BIT)" = 64 ] || fail "This is a 32-bit system on a 64-bit processor. Use Raspberry Pi OS (64-bit)"

cat <<'NOTICE'
Dan's Dev Tools. For hobby use only, provided as is, with no warranty. Use it only
in ways the law allows and on equipment you may work on. The maintainer is not
responsible for damage from it or from modules by others. The whole notice is in
DISCLAIMER.md, and the console shows it when you first sign in.
NOTICE

say "Installing packages"
need=()
for p in curl ca-certificates openssh-client sudo python3 openssh-server; do
  if [ "$p" = openssh-server ] && [ "$TOOLS" = no ]; then continue; fi
  dpkg -s "$p" >/dev/null 2>&1 || need+=("$p")
done
if [ ${#need[@]} -gt 0 ]; then
  as_root apt-get update -qq
  as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${need[@]}" >/dev/null
fi
if [ ! -x /usr/local/bin/uv ]; then
  curl -LsSf https://astral.sh/uv/install.sh | as_root env UV_UNMANAGED_INSTALL=/usr/local/bin sh >/dev/null 2>&1
fi

say "Installing the console"
commit="$(git -C "$HERE" rev-parse --short HEAD 2>/dev/null || echo unknown)"
as_root systemctl stop ddt-console.service 2>/dev/null || true
as_root install -d -m 755 "$APP" "$PYTHON"
# The new program beside the old one, then in its place. The Python packages stay and are brought up to date.
as_root rm -rf "$APP/app.new"
as_root install -d -m 755 "$APP/app.new"
tar -C "$HERE" --exclude=./.git --exclude=./.claude --exclude=.venv --exclude=__pycache__ --exclude=.pytest_cache \
    --exclude=./data --exclude=./secrets --exclude=./deploy/target.local.env -cf - . \
  | as_root tar -C "$APP/app.new" --no-same-owner -xf -
as_root rm -rf "$APP/app"
as_root mv "$APP/app.new" "$APP/app"
as_root env UV_PROJECT_ENVIRONMENT="$APP/venv" UV_PYTHON_INSTALL_DIR="$PYTHON" UV_CACHE_DIR=/var/cache/ddt-uv \
  /usr/local/bin/uv sync --quiet --frozen --no-dev --no-install-project --compile-bytecode \
  --managed-python --python 3.14 --project "$APP/app/console"
as_root chmod -R a+rX "$APP" "$PYTHON"
id ddt-console >/dev/null 2>&1 || as_root useradd --system --home-dir "$STATE" --shell /usr/sbin/nologin ddt-console
as_root install -d -m 700 -o ddt-console -g ddt-console "$STATE"

# Written once: after that the settings belong to whoever runs the machine. --port and --local change their own line.
if [ ! -f "$SETTINGS" ]; then
  as_root tee "$SETTINGS" >/dev/null <<EOF
# Settings of the DDT console. After a change: sudo systemctl restart ddt-console
# 127.0.0.1 is this machine only, 0.0.0.0 the whole network.
DDT_LISTEN=0.0.0.0
DDT_PORT=8795
# Other names the console is opened by, separated by commas. Its address and its .local name always work.
DDT_HOSTS=localhost
DDT_TZ=$(cat /etc/timezone 2>/dev/null || echo UTC)
EOF
fi
[ -z "$PORT" ] || as_root sed -i "s|^DDT_PORT=.*|DDT_PORT=$PORT|" "$SETTINGS"
[ -z "$LISTEN" ] || as_root sed -i "s|^DDT_LISTEN=.*|DDT_LISTEN=$LISTEN|" "$SETTINGS"
PORT="$(as_root sed -n 's/^DDT_PORT=//p' "$SETTINGS")"

as_root tee "$UNIT" >/dev/null <<EOF
[Unit]
Description=DDT console
After=network-online.target ssh.service
Wants=network-online.target

[Service]
User=ddt-console
WorkingDirectory=$APP/app/console
Environment=PYTHONPATH=$APP/app HOME=$STATE DDT_DATA_DIR=$STATE DDT_SECRETS_DIR=$SECRETS APP_COMMIT=$commit
EnvironmentFile=$SETTINGS
ExecStart=$APP/venv/bin/python -m ddt_console
Restart=on-failure
RestartSec=5
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
ReadWritePaths=$STATE
CapabilityBoundingSet=
AmbientCapabilities=
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
MemoryMax=768M

[Install]
WantedBy=multi-user.target
EOF
as_root tee "$COMMAND" >/dev/null <<EOF
#!/bin/sh
# The console's own commands, run as its user: sudo ddt-console password | public-key
[ "\$(id -u)" -eq 0 ] || { echo "Run it with sudo" >&2; exit 1; }
[ \$# -gt 0 ] || { echo "sudo ddt-console password | public-key" >&2; exit 2; }
cd $APP/app/console || exit 1
set -a
. $SETTINGS
set +a
exec setpriv --reuid=ddt-console --regid=ddt-console --init-groups env PYTHONPATH=$APP/app HOME=$STATE \\
  DDT_DATA_DIR=$STATE DDT_SECRETS_DIR=$SECRETS APP_COMMIT=$commit $APP/venv/bin/python -m ddt_console "\$@"
EOF
as_root chmod 755 "$COMMAND"
as_root systemctl daemon-reload

if [ "$PASSWORD" = stdin ]; then
  printf '%s\n' "$NEW_PASSWORD" | as_root "$COMMAND" password
elif ! as_root test -s "$STATE/console.db"; then
  if (exec </dev/tty) 2>/dev/null; then
    say "The console's password (at least 10 characters)"
    until as_root "$COMMAND" password </dev/tty; do :; done
  else
    LATER=yes
  fi
fi

if [ "$TOOLS" = yes ]; then
  say "Letting the console install tools on this machine"
  as_root systemctl enable -q --now ssh.service
  key="$(as_root "$COMMAND" public-key)"
  (cd "$APP/app" && python3 -c 'import sys; from ddtlib import login; print(login.script(sys.argv[1], only_here=True))' "$key") | as_root bash
  if said="$(as_root "$COMMAND" add-this-device "$(hostname)")"; then
    case "$said" in *"tools to install"*) ADDED=yes ;; esac
    echo "$said"
  else
    echo "$said"
    echo "The console is installed, but it cannot install tools here yet. Fix what is named above and run this again." >&2
  fi
fi

say "Starting"
as_root systemctl enable -q ddt-console.service
as_root systemctl restart ddt-console.service
for _ in $(seq 60); do
  if curl -fs -m 2 -H 'Host: localhost' "http://127.0.0.1:$PORT/ddt/healthz" >/dev/null 2>&1; then
    at="$(hostname -I 2>/dev/null | awk '{print $1}')"
    if as_root grep -q '^DDT_LISTEN=127\.' "$SETTINGS"; then at=127.0.0.1; fi
    say "The console is at http://${at:-127.0.0.1}:$PORT/"
    if [ "$LATER" = yes ]; then echo "Set its password first: sudo ddt-console password"; fi
    if [ "$ADDED" = yes ]; then echo "It installs the tools now, one after another. Activity shows how far it is."; fi
    exit 0
  fi
  sleep 1
done
echo "The console does not answer. Its log:" >&2
as_root journalctl -u ddt-console -n 40 --no-pager >&2
exit 1
