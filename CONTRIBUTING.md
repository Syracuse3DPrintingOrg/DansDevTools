# Contributing

Bug reports, fixes, register maps and modules are welcome.

## Before you start

```bash
git config core.hooksPath .githooks
cd console && uv run pytest -q
cd tools/<name> && uv run pytest -q
```

[AGENTS.md](AGENTS.md) holds the rules of the code and the traps found so far. It is written for coding assistants and is just as useful to people.

## A module

Start with [docs/MODULES.md](docs/MODULES.md). A module does not have to be part of DDT to be used: sharing the packed file is enough. One that goes into `tools/` also needs:

- `ddt check-module` with nothing to fix, and tests that run without the hardware.
- The MIT License, with every project it includes or learned from named in `ddtlib/credits.toml`. Then run `scripts/packages.py` and `scripts/credits.py`.
- A web page at `/` and a screen at `/panel`, made with the touch kit.
- A note on what was tried on real hardware and what was not.

## Every change

- Nothing about one site: no addresses, host names, people or credentials. Examples use `192.0.2.0/24` and `example.com`.
- A line in `CHANGELOG.md` for what a user would notice.
- By contributing you agree that your work is under the [MIT License](LICENSE).
