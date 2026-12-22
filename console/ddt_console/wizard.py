"""Add Device: a Raspberry Pi, a server or an ESP32 board, step by step, and Add Module.

A Pi or a server lets the console in with one command pasted into its terminal
(ddtlib.login), then is checked before anything is installed. An ESP32 board gets
an ESPHome configuration to start from, or is added as it is when it runs ESPHome.
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ddtlib import flight, login, manifest

from . import db, jobs, keys, modules, store
from .config import get_settings

Text = Annotated[str, Form()]
MOST = 64 * 1024 * 1024
# Under this much memory only these are picked beforehand. Every tool can still be ticked.
SMALL_KB = 1_900_000
SMALL_PICK = {"launcher", "bus-monitor", "network", "programmer", "reference", "header"}
BOARDS = {"esp32dev": "ESP32 (DevKit, WROOM, WROVER)", "esp32-s3-devkitc-1": "ESP32-S3", "esp32-c3-devkitm-1": "ESP32-C3",
          "esp32-c6-devkitc-1": "ESP32-C6", "esp32-s2-saola-1": "ESP32-S2"}


def short_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower().split(".")[0]).strip("-")[:41]


def starter(slug: str, name: str, board: str, key: str) -> str:
    """An ESPHome configuration that joins the Wi-Fi and takes updates over the air. Sensors are the owner's to add."""
    return f"""# {slug}: made by DDT's Add Device. Add your sensors and outputs at the end: https://esphome.io/components/
# Wi-Fi comes from secrets.yaml beside this file:
#   wifi_ssid: "your network"
#   wifi_password: "its password"

esphome:
  name: {slug}
  friendly_name: {json.dumps(name)}

esp32:
  board: {board}
  framework:
    type: esp-idf

logger:

# The board's own key, for Home Assistant and for updates. Keep it private. The DDT console has it already.
api:
  encryption:
    key: "{key}"

ota:
  - platform: esphome
    encryption:
      key: "{key}"

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  # Without its Wi-Fi the board opens a network of its own, to set it from a phone.
  ap:

captive_portal:
"""


def firmware_manifest(slug: str, name: str, board: str) -> str:
    return (f"name = {json.dumps(slug)}\nversion = \"0.1.0\"\ntitle = {json.dumps(name + ' firmware', ensure_ascii=False)}\n"
            f"description = \"ESPHome firmware for this board\"\nkind = \"esp32\"\n\n"
            f"[firmware]\nrepo = \"esphome\"\nconfig = \"{slug}.yaml\"\nnode = \"{slug}\"\nboard = \"{board}\"\n")


def pickable(facts: dict, kind: str) -> list[dict]:
    """Every published tool, and whether it is ticked beforehand on this device."""
    has = {"screen"} if facts.get("screen") else set()
    has |= {"gpio"} if kind == "pi" else set()
    small = facts.get("mem", "").isdigit() and int(facts["mem"]) < SMALL_KB
    out = []
    with db.session() as conn:
        for t in store.tools(conn):
            if t["kind"] != "pi" or store.latest_build(conn, t["name"]) is None:
                continue
            lacks = [n for n in t["needs"] if n not in has]
            out.append({"tool": t, "lacks": lacks, "picked": not lacks and (not small or t["name"] in SMALL_PICK)})
    return sorted(out, key=lambda x: (not x["tool"].get("home"), x["tool"]["title"].lower()))


def router(page, who) -> APIRouter:
    r = APIRouter()

    def yaml_path(slug: str):
        return get_settings().data_dir / "esphome" / f"{slug}.yaml"

    @r.get("/ddt/setup", response_class=HTMLResponse)
    def choose(request: Request):
        return page(request, "setup.html")

    # A Raspberry Pi or a server -------------------------------------------------------

    def computer(request: Request, status: int = 200, **more):
        key = keys.public_key()
        return page(request, "setup_computer.html", status, **{
            "kind": "pi", "address": "", "user": login.USER, "port": "22", "facts": None, "error": "", "changed": False, "form": {},
            "paste": login.paste(key) if key else "", "undo": login.undo(), "tools": [], "roles": store.ROLES, **more})

    @r.get("/ddt/setup/computer", response_class=HTMLResponse)
    def computer_page(request: Request, kind: str = "pi"):
        return computer(request, kind=kind if kind in store.TOOL_HOSTS else "pi")

    def checked(form: dict) -> dict:
        """The address and login from the form, in the shape a device has."""
        return store.check_device({"slug": "new", "kind": "server", **{k: form.get(k, "") for k in ("address", "ssh_user", "ssh_port")}})

    @r.post("/ddt/setup/computer/check", response_class=HTMLResponse)
    def computer_check(request: Request, address: Text = "", ssh_user: Text = login.USER, ssh_port: Text = "22", kind: Text = "pi", forget: Text = ""):
        shown = {"address": address, "user": ssh_user, "port": ssh_port, "kind": kind if kind in store.TOOL_HOSTS else "pi"}
        try:
            d = checked({"address": address, "ssh_user": ssh_user, "ssh_port": ssh_port})
            if not d["ssh_user"]:
                raise store.Invalid("Login is required")
        except store.Invalid as err:
            return computer(request, 400, error=str(err), **shown)
        if forget == "1":
            keys.forget_host(d["address"], d["ssh_port"])
        try:
            facts = flight.precheck(jobs.host_for({**d, "name": d["address"]}))
        except flight.FlightError as err:
            text = flight.why_no_way_in(err)
            return computer(request, 200, error=text, changed="Forget Host Key" in text, **shown)
        shown["kind"] = "pi" if facts.get("model", "").startswith("Raspberry Pi") else "server"
        slug = short_name(facts.get("hostname", "")) or "device"
        return computer(request, facts=facts, ready=all(c["ok"] for c in facts["checks"]), tools=pickable(facts, shown["kind"]),
                        small=facts.get("mem", "").isdigit() and int(facts["mem"]) < SMALL_KB,
                        form={"slug": slug, "name": facts.get("hostname", "") or slug}, **shown)

    @r.post("/ddt/setup/computer")
    def computer_add(request: Request, address: Text = "", ssh_user: Text = "", ssh_port: Text = "22", kind: Text = "pi", slug: Text = "",
                     name: Text = "", location: Text = "", tool: Annotated[list[str], Form()] = []):  # noqa: B006
        form = {"address": address, "ssh_user": ssh_user, "ssh_port": ssh_port, "kind": kind, "slug": slug, "name": name, "location": location}
        try:
            values = store.check_device(form)
            if values["kind"] not in store.TOOL_HOSTS or not values["ssh_user"]:
                raise store.Invalid("Go back to the first step and check the connection")
            with db.session() as conn:
                store.save_device(conn, values)
                d = store.device(conn, values["slug"])
                wanted = [t for t in store.tools(conn) if t["name"] in set(tool) and t["kind"] == "pi" and store.latest_build(conn, t["name"])]
        except store.Invalid as err:
            return page(request, "error.html", 400, title="Not added", message=str(err))
        jobs.submit("setup", d, None, None, who(request))
        # The home screen first: the others then open inside it.
        for t in sorted(wanted, key=lambda t: (not t.get("home"), t["name"])):
            jobs.submit("install", d, t, None, who(request))
        return RedirectResponse(f"/ddt/devices/{values['slug']}?tab=history", status_code=303)

    # An ESP32 board -----------------------------------------------------------------------

    def esp(request: Request, status: int = 200, error: str = "", form: dict | None = None):
        return page(request, "setup_esp.html", status, boards=BOARDS, error=error, form=form or {"state": "new", "board": "esp32dev"})

    @r.get("/ddt/setup/esp", response_class=HTMLResponse)
    def esp_page(request: Request):
        return esp(request)

    @r.post("/ddt/setup/esp", response_class=HTMLResponse)
    def esp_add(request: Request, name: Text = "", slug: Text = "", board: Text = "esp32dev", state: Text = "new", address: Text = "", ota: Text = "", key: Text = ""):
        form = {"name": name, "slug": slug, "board": board, "state": state, "address": address}
        new = state != "running"
        try:
            slug = slug.strip().lower() or short_name(name)
            if not manifest.NAME.match(slug) or len(slug) > 31:
                raise store.Invalid("Short name is 2 to 31 lower case letters, digits and dashes, and starts with a letter")
            if board not in BOARDS:
                raise store.Invalid("Pick the board from the list")
            if not new and not address.strip():
                raise store.Invalid("Address is required for a board that runs already")
            if len(ota) > 200 or not ota.isprintable():
                raise store.Invalid("OTA password is one line of at most 200 characters")
            key = base64.b64encode(secrets.token_bytes(32)).decode() if new else key.strip()
            if key and not re.fullmatch(r"[A-Za-z0-9+/]{43}=", key):
                raise store.Invalid("Encryption key is the 44 characters under encryption: in the board's configuration")
            kept = {f"ota-{slug}": "" if new else ota.strip(), f"noise-{slug}": key}
            values = store.check_device({"slug": slug, "name": name.strip() or slug, "kind": "esp32", "board": BOARDS[board],
                                         "address": address.strip() or f"{slug}.local", "ota_secret": f"ota-{slug}" if kept[f"ota-{slug}"] else "",
                                         "ota_noise_secret": f"noise-{slug}" if key else ""})
            with db.session() as conn:
                if store.tool(conn, slug):
                    raise store.Invalid(f"There is a module called {slug} already. Pick another short name")
                text = firmware_manifest(slug, values["name"], board)
                manifest.parse(text)
                store.save_device(conn, values)
                store.save_manifest(conn, text, modules.UPLOADED)
            for secret, value in kept.items():
                if value:
                    keys.save(secret, value)
            if new:
                path = yaml_path(slug)
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                    f.write(starter(slug, values["name"], board, key))
        except (store.Invalid, manifest.ManifestError) as err:
            return esp(request, 400, str(err), form)
        return RedirectResponse(f"/ddt/setup/esp/{slug}" if new else f"/ddt/devices/{slug}", status_code=303)

    @r.get("/ddt/setup/esp/{slug}.yaml")
    def esp_yaml(slug: str):
        path = yaml_path(slug) if store.SLUG.match(slug) else None
        if path is None or not path.is_file():
            return Response("There is no configuration by that name.", status_code=404, media_type="text/plain")
        return Response(path.read_text(), media_type="application/yaml", headers={
            "content-disposition": f'attachment; filename="{slug}.yaml"', "cache-control": "no-store"})

    @r.get("/ddt/setup/esp/{slug}", response_class=HTMLResponse)
    def esp_steps(request: Request, slug: str):
        with db.session() as conn:
            d = store.device(conn, slug)
            build = store.latest_build(conn, slug) if d and store.tool(conn, slug) else None
            stations = [x for x in store.devices(conn) if store.runs_tools(x) and not x["production"]]
        if d is None or d["kind"] != "esp32" or not yaml_path(slug).is_file():
            return page(request, "error.html", 404, title="Not found", message="There is no new board by that name.")
        return page(request, "setup_esp_steps.html", d=d, build=build, stations=stations)

    # A module ---------------------------------------------------------------------------------

    @r.get("/ddt/modules/new", response_class=HTMLResponse)
    def module_page(request: Request):
        return page(request, "module_new.html", error="")

    @r.post("/ddt/modules/new", response_class=HTMLResponse)
    def module_add(request: Request, file: Annotated[UploadFile, File()], trust: Text = ""):
        try:
            if trust != "yes":
                raise store.Invalid("Say that you trust where the module came from")
            data = file.file.read(MOST + 1)
            if len(data) > MOST:
                raise store.Invalid("The module is too large")
            tool = modules.add(data, who(request))
        except store.Invalid as err:
            return page(request, "module_new.html", 400, error=str(err))
        return RedirectResponse(f"/ddt/tools/{tool['name']}", status_code=303)

    @r.post("/ddt/tools/{name}/delete")
    def module_delete(request: Request, name: str):
        try:
            modules.remove(name)
        except store.Invalid as err:
            return page(request, "error.html", 400, title="Not deleted", message=str(err))
        return RedirectResponse("/ddt/tools", status_code=303)

    return r
