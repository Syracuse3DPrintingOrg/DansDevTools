"""The workbench as a Home Assistant dashboard card.

`python -m workbench ha-card OUT --layout workbench.toml` writes two files:

  workbench-card.js    the card: UIBroker's styles, ui.js and the card glue in one
                       module, for Home Assistant's /config/www (served at /local/)
  workbench-card.yaml  the card's configuration, with the layout written out, to
                       paste into a dashboard

The card holds no token and no address: it uses the dashboard's own connection
and acts as whoever is signed in to Home Assistant.
"""

import json
import re
from pathlib import Path

from . import __version__, config
from .ha import KEEP

STATIC = Path(__file__).parent / "static"
STYLES = ["uibroker/uibroker.css", "uibroker/base.css", "uibroker/touch-panel.css", "app.css"]
THEME = re.compile(r"data-theme=['\"]([\w-]+)['\"]")


def blocks(css: str) -> list[tuple[str, str]]:
    """Top-level (prelude, body) pairs of a stylesheet with its comments removed."""
    out, i, n = [], 0, len(css)
    while i < n:
        j = css.find("{", i)
        if j < 0:
            break
        depth, k = 1, j + 1
        while k < n and depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        out.append((css[i:j].strip(), css[j + 1:k - 1]))
        i = k
    return out


def one_theme(css: str, theme: str) -> str:
    """Only the rules for one colour theme: the card carries one, not all of UIBroker's."""
    kept = []
    for prelude, body in blocks(css):
        if prelude.startswith("@media"):
            inner = one_theme(body, theme)
            if inner.strip():
                kept.append(f"{prelude} {{{inner}}}")
            continue
        names = set(THEME.findall(prelude))
        if names and theme not in names:
            continue
        kept.append(f"{prelude} {{{body}}}")
    return "\n".join(kept)


def scoped_css(theme: str = "brass") -> str:
    """The page's stylesheets, moved from the document root onto the card's .wb-shell element."""
    css = "\n".join((STATIC / name).read_text() for name in STYLES)
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = one_theme(css, theme)
    css = css.replace(":root", ".wb-shell")
    # Rules written for html and body belong to the shell in a shadow root.
    css = re.sub(r"(^|[},]\s*)(html|body)(?=[\s,{.:\[])", r"\1.wb-shell", css, flags=re.M)
    host = (":host { display: block; }\n"
            ".wb-shell { background: var(--background); color: var(--foreground); font-family: var(--font-sans);"
            " font-size: 14px; line-height: 1.5; border-radius: var(--radius-card, 6px); overflow: hidden; }\n"
            ".wb-shell .app { min-height: 0; }\n"
            ".wb-shell .app-header { position: static; }\n")
    return host + css


def bundle(theme: str = "brass") -> str:
    glue = (STATIC / "card" / "card.js").read_text()
    panel = ":host { display: block; }\n.bp-host { position: relative; height: 600px; }\n" + (STATIC / "panel.css").read_text()
    glue = glue.replace("__CSS__", json.dumps(scoped_css(theme))).replace("__KEEP__", json.dumps(list(KEEP)))
    glue = glue.replace("__PANEL_CSS__", json.dumps(panel))
    return (f"/* workbench-card {__version__} */\n" + (STATIC / "ui.js").read_text() + "\n"
            + (STATIC / "panel.js").read_text() + "\n" + glue)


def card_config(cfg: dict, kiosk: bool = True, view: str = "panel") -> dict:
    """view "panel" is the fixed bench screen; "grid" is every section as tiles."""
    out = {"type": "custom:workbench-card", "kiosk": kiosk, "entities": config.entities(cfg), "layout": cfg}
    if view == "panel":
        out["view"] = "panel"
    return out


def write(out: Path, layout: Path | None, kiosk: bool = True, view: str = "panel") -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    js = out / "workbench-card.js"
    js.write_text(bundle())
    written = [js]
    if layout:
        cfg = config.parse(layout.read_text())
        yml = out / "workbench-card.yaml"
        # JSON is YAML, and keeps the layout exactly as the service reads it.
        yml.write_text(json.dumps(card_config(cfg, kiosk, view), indent=2) + "\n")
        written.append(yml)
    return written
