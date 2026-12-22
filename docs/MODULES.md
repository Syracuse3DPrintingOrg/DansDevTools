# Modules

Every tool in DDT is a module: a folder with a manifest (`tool.toml`), a program that serves a web page, and a systemd unit. The modules that come with DDT are in `tools/` and are made the same way as one of your own.

## Quick start

```bash
./ddt new soil-probe --title "Soil Probe" --author "Your Name" --dir ~/my-modules
cd ~/my-modules/tools/soil-probe
uv run python -m soil_probe             # try it here
```

That is a working module, copied from `examples/catalog/tools/hello-bench`. From DDT's folder:

| Command | Does |
|---|---|
| `./ddt --catalog ~/my-modules check-module soil-probe` | Says what is missing or would go wrong |
| `./ddt --catalog ~/my-modules fly soil-probe ddt-deploy@192.0.2.10 -i KEY` | Installs it on a device from here |
| `./ddt --catalog ~/my-modules publish soil-probe` | Sends it to your console |
| `./ddt --catalog ~/my-modules pack soil-probe` | Makes one file of it to share |

`publish` needs `DDT_CONSOLE` (the console's address) and `DDT_PUBLISH_KEY` (from the console's Settings).

## What is in one

| File | |
|---|---|
| `tool.toml` | The manifest |
| `pyproject.toml`, `uv.lock` | The program's packages, at exact versions |
| `soil_probe/` | The program. It takes `--host` and `--port`, and answers `/healthz` |
| `deploy/soil-probe.service` | Its unit. It runs as `ddt-soil-probe`, never as root, and keeps data in `/var/lib/soil-probe` |
| `icon.svg` | Its tile: square, 64 KB at most |
| `README.md` | What it is for and what it needs |
| `tests/` | Its tests. They are not sent to devices |

Python is what the template uses, not a requirement. A tool written in anything else brings its own installer with `[source]`, described under Tool manifests in the [README](../README.md).

## Version and source

A module says what it is and where it came from. The console shows this wherever the module is listed, and on the device.

```toml
name = "soil-probe"
version = "0.1.0"
author = "Your Name"
license = "MIT"
homepage = "https://github.com/you/soil-probe"
title = "Soil Probe"
description = "Reads soil sensors on RS-485"
port = 9100
```

| Field | |
|---|---|
| `version` | Raise it with every change you share, here and in `pyproject.toml` |
| `author` | A person or a group |
| `license` | The licence's short name ([SPDX](https://spdx.org/licenses/)). Without one, nobody else may use it |
| `homepage` | Where it lives: the place to look for a newer version |
| `port` | From 9100 to 9399 for modules of your own. DDT's are below. Two modules on one device cannot share a port |

`check-module` and Add Module refuse a module with no version, author or licence. The rest of the manifest (what the module needs, what it holds, its place on the home screen) is described in the [README](../README.md#tool-manifests).

The console marks each module:

| Mark | It |
|---|---|
| Built-in | came with DDT |
| A catalog's name | was sent with `ddt publish` from that folder |
| Third-party | was added with Add Module |

## Safety

- Read only until told otherwise. If the module can change something in the real world, say what in `writes`, and check `/etc/ddt/<name>.allow-writes` before each change. The console then offers Allow Writes. A Python module can use `benchkit.gate`.
- Refuse a changing request from another site's page: compare its `Origin` with its `Host`, as `benchkit.web.same_origin` does.
- Check everything that comes from the network or a form before it reaches a shell or a path.
- Take secrets from `/etc/ddt/<name>.<secret>`, listed in `secrets`. Never put one in the module. `check-module` looks for private addresses, home folders, keys and email addresses.
- Keep the unit's limits: `NoNewPrivileges`, `ProtectSystem=strict`, `MemoryMax`.

## Using DDT's parts

`benchkit/` has what the built-in tools share: the touch kit for screens, charts, the writes switch, register maps, and the Home Assistant connection. `benchkit/touch/README.md` is its reference. Copy the folder into your module, with DDT's `LICENSE`. `tools/reference` is a small tool to read as an example.

## Licences

Name every project your module includes or builds on, in its README, and include the licence text of what you copied.

DDT is under the MIT License, and code under the GPL is not taken into it. A module that includes GPL code is welcome as a module of its own: give it a repository and that licence, and share the packed file. Calling a GPL program that is installed from Debian (`apt` in the manifest) is fine in either.

## Sharing

`ddt pack` writes `soil-probe-0.1.0.ddt.tar.gz`. Attach it to a release of your repository. Others add it with Tools, Add Module.

Add only modules from people you trust. A module is installed with administrator rights and its page opens inside the console. Nobody reviews modules made by others, and [the notice](../DISCLAIMER.md) applies to them.

To have a module considered for DDT itself, see [CONTRIBUTING.md](../CONTRIBUTING.md).
