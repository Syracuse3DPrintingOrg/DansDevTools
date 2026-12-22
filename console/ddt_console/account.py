"""Signing in, the notice, Settings, and About."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from . import about, auth, db, keys, store
from .config import get_settings

Text = Annotated[str, Form()]


def local_path(value: str) -> str:
    """Where to go after signing in: a page of this console, never another site."""
    ok = value.startswith("/") and not value.startswith(("//", "/\\")) and value.isprintable() and "\\" not in value
    return value if ok and not value.startswith("/ddt/login") else "/ddt/"


def router(page, who) -> APIRouter:
    r = APIRouter()

    def peer(request: Request) -> str:
        return request.client.host if request.client else ""

    def with_session(request: Request, response: Response) -> Response:
        https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        response.set_cookie(auth.COOKIE, auth.start_session(), max_age=auth.DAYS * 86400, httponly=True, samesite="lax", secure=https, path="/")
        return response

    @r.get("/ddt/login", response_class=HTMLResponse)
    def login(request: Request, next: str = "/ddt/"):
        if auth.signed_in(request.cookies):
            return RedirectResponse(local_path(next), status_code=302)
        return page(request, "login.html", bare=True, ready=auth.password_set(), next=local_path(next), error="")

    @r.post("/ddt/login", response_class=HTMLResponse)
    def login_do(request: Request, password: Text = "", next: Text = "/ddt/"):
        if not auth.by_password():
            return RedirectResponse("/ddt/", status_code=303)
        try:
            auth.check_password(password, peer(request))
        except auth.Refused as err:
            return page(request, "login.html", 401, bare=True, ready=auth.password_set(), next=local_path(next), error=str(err))
        return with_session(request, RedirectResponse(local_path(next), status_code=303))

    @r.post("/ddt/logout")
    def logout(request: Request):
        auth.end_session(request.cookies.get(auth.COOKIE, ""))
        response = RedirectResponse("/ddt/login", status_code=303)
        response.delete_cookie(auth.COOKIE, path="/")
        return response

    @r.get("/ddt/notice", response_class=HTMLResponse)
    def notice(request: Request):
        return page(request, "notice.html", bare=True, notice=about.notice(), asked=not about.notice_read())

    @r.post("/ddt/notice")
    def notice_accept():
        about.accept_notice()
        with db.session() as conn:
            first = not store.devices(conn)
        return RedirectResponse("/ddt/setup" if first else "/ddt/", status_code=303)

    @r.get("/ddt/about", response_class=HTMLResponse)
    def about_page(request: Request):
        with db.session() as conn:
            modules = [{"tool": t, "build": store.latest_build(conn, t["name"])} for t in store.tools(conn)]
        return page(request, "about.html", notice=about.notice(), credits=about.credits(), modules=modules, commit=get_settings().commit)

    def settings_page(request: Request, status: int = 200, **more):
        return page(request, "settings.html", status, **{
            "by_password": auth.by_password(), "public_key": keys.public_key(),
            "publish_key": get_settings().publish_key_hash_file.is_file(), "new_key": "", "error": "", "saved": "", **more})

    @r.get("/ddt/settings", response_class=HTMLResponse)
    def settings(request: Request):
        return settings_page(request)

    @r.post("/ddt/settings/password", response_class=HTMLResponse)
    def password(request: Request, old: Text = "", new: Text = "", again: Text = ""):
        if not auth.by_password():
            return RedirectResponse("/ddt/settings", status_code=303)
        try:
            if new != again:
                raise auth.Refused("The two new passwords are not the same")
            auth.check_password(old, peer(request))
            auth.set_password(new)
        except auth.Refused as err:
            return settings_page(request, 400, error=str(err))
        return with_session(request, settings_page(request, saved="Password changed. Every other browser has to sign in again."))

    @r.post("/ddt/settings/publish-key", response_class=HTMLResponse)
    def publish_key(request: Request):
        if (get_settings().secrets_dir / "publish-key.sha256").is_file():
            return settings_page(request, 400, error="The publish key is set by a file in the console's secrets folder. Change it there.")
        response = settings_page(request, new_key=keys.new_publish_key())
        response.headers["cache-control"] = "no-store"
        return response

    return r
