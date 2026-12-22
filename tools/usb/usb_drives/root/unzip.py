"""Unpacks one file of a zip, given open as standard input, to standard output. Run as the tool's own user, never as root."""

import sys
import zipfile

with zipfile.ZipFile(sys.stdin.buffer) as z, z.open(sys.argv[1]) as f:
    while part := f.read(1 << 20):
        sys.stdout.buffer.write(part)
