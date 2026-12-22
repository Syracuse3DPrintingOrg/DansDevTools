# Hello bench

Shows the name of the device it runs on and how long it has been up.

## Requirements

A Raspberry Pi, or any 64-bit Debian or Ubuntu machine. No other hardware.

## Development

```bash
uv run python -m hello_bench      # http://127.0.0.1:8799
uv run pytest -q
```

| File | What it is |
|---|---|
| `tool.toml` | The manifest: name, version, port, author, licence, and what the module needs |
| `hello_bench/` | The program |
| `deploy/hello-bench.service` | The service it runs as on a device |
| `icon.svg` | Its tile |
