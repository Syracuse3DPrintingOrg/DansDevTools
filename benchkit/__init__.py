"""Shared parts of DDT's built-in bench tools: register codecs, register maps, checksums,
the writes switch, key checks and a small SQLite log.

Each tool links this folder into its own (`tools/<name>/benchkit`), and DDT's
bundle copies it in as files, so a tool on a device carries its own copy.
Standard library only; the tools bring their own drivers (pymodbus, pyserial).
"""

__version__ = "0.4.2"
