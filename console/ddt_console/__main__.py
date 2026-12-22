"""python -m ddt_console                 run the console
python -m ddt_console password        set the password, asked for or read from stdin
python -m ddt_console public-key      print the console's public SSH key
python -m ddt_console add-this-device NAME [--tools all|none]
                                      add the machine the console runs on (install.sh does this)
"""

import argparse
import getpass
import os
import sys

import uvicorn


def serve() -> None:
    from .config import get_settings
    proxied = get_settings().auth == "proxy"
    uvicorn.run("ddt_console.app:app", host=os.environ.get("DDT_LISTEN", "127.0.0.1"),
                port=int(os.environ.get("DDT_PORT", "8000")), proxy_headers=proxied, forwarded_allow_ips="*" if proxied else None,
                server_header=False, ws="websockets-sansio")


def password() -> None:
    from . import auth, db
    db.migrate()
    if sys.stdin.isatty():
        new = getpass.getpass("New password for the console: ")
        if getpass.getpass("The same again: ") != new:
            sys.exit("The two are not the same. Nothing was changed.")
    else:
        new = sys.stdin.readline(1000).rstrip("\r\n")
    try:
        auth.set_password(new)
    except auth.Refused as err:
        sys.exit(f"{err}. Nothing was changed.")
    print("Password set")


def add_this_device(name: str, which: str) -> None:
    from ddtlib import flight, login

    from . import db, jobs, keys, modules, store, wizard
    db.migrate()
    keys.ensure_ssh_key()
    values = store.check_device({"slug": wizard.short_name(name) or "this-device", "name": name, "kind": "server", "address": "127.0.0.1",
                                 "ssh_user": login.USER})
    try:
        facts = flight.precheck(jobs.host_for(values))
    except flight.FlightError as err:
        sys.exit(flight.why_no_way_in(err))
    missing = [c for c in facts["checks"] if not c["ok"]]
    for c in facts["checks"]:
        print(f"  {c['name']}: {c['says']}")
    if missing:
        sys.exit("\n".join(f"{c['name']}: {c['fix']}" for c in missing))
    kind = "pi" if facts.get("model", "").startswith("Raspberry Pi") else "server"
    with db.session() as conn:
        if any(d["address"] == "127.0.0.1" for d in store.devices(conn)):
            print("This device is in the console already")
            return
    modules.load_built_in()
    picked = [x["tool"] for x in wizard.pickable(facts, kind) if x["picked"]] if which == "all" else []
    if which == "all" and not picked:
        sys.exit("None of DDT's tools could be loaded, so this device was not added")
    with db.session() as conn:
        store.save_device(conn, {**values, "kind": kind})
        d = store.device(conn, values["slug"])
    jobs.submit("setup", d, None, None, "install.sh", start=False)
    for t in picked:
        jobs.submit("install", d, t, None, "install.sh", start=False)
    print(f"Added {name}, with {len(picked)} tools to install when the console starts")


def main() -> None:
    parser = argparse.ArgumentParser(prog="ddt_console", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="do")
    sub.add_parser("password")
    sub.add_parser("public-key")
    p = sub.add_parser("add-this-device")
    p.add_argument("name")
    p.add_argument("--tools", choices=("all", "none"), default="all")
    args = parser.parse_args()
    if args.do == "password":
        password()
    elif args.do == "public-key":
        from . import keys
        keys.ensure_ssh_key()
        print(keys.public_key())
    elif args.do == "add-this-device":
        add_this_device(args.name, args.tools)
    else:
        serve()


if __name__ == "__main__":
    main()
