"""Pack a tool into the bundle that is copied to a device.

A Pi bundle is a gzipped tar whose top level becomes /opt/ddt/<name>/ on the
device. ESP32 firmware is not a tar: it is the image ESPHome built.

Where the code comes from:

- A catalog tool: its folder in the catalog's working tree, so uncommitted
  work can be tried on the bench. A symbolic link that points elsewhere in
  the same repository (a shared library, a data file) is copied as the file
  it points to; one that points outside the repository is refused.
- A tool from another repository ([source] or [firmware]):
  - `local`: the folder beside the catalog (or under DDT_CODE_DIR), working
    tree included. For trying changes on the bench.
  - `git`: the commit `ref` names at `git_url`, from a cached clone that is
    fetched every time. Nothing uncommitted can get in, so this is what
    `publish` sends by default.
  - `auto`: the local folder when there is one, else git.

A source with `git = true` is sent as a clean clone, .git included, for
installers that want a checkout. Every bundle records the repository, the
commit and whether the tree was dirty.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path

SKIP = {".venv", "__pycache__", ".pytest_cache", "tests", "state", ".git", ".esphome", ".pio",
        "node_modules", "build"}
MAX_BYTES = 64 * 1024 * 1024
MODES = ("auto", "local", "git")
SHA = re.compile(r"^[0-9a-f]{40}$")


class BundleError(RuntimeError):
    pass


def code_dir(catalog: Path) -> Path:
    """Where the repositories named in [source] live: beside the catalog, or DDT_CODE_DIR."""
    return Path(os.environ.get("DDT_CODE_DIR") or catalog.resolve().parent).resolve()


def cache_dir() -> Path:
    base = os.environ.get("DDT_CACHE_DIR") or Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ddt"
    return Path(base) / "git"


def repo_dir(name: str, catalog: Path, required: bool = True) -> Path | None:
    """A repository named in a manifest, as a folder in the code folder."""
    base = code_dir(catalog)
    path = (base / name).resolve()
    if not path.is_relative_to(base) or path == base:
        raise BundleError(f"{name} is outside the code folder")
    if not path.is_dir():
        if required:
            raise BundleError(f"repository {name} not found at {path}")
        return None
    return path


def _git(repo: Path | None, *args: str, timeout: int = 300) -> str:
    cmd = ["git", *(["-C", str(repo)] if repo else []), *args]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    except (subprocess.TimeoutExpired, FileNotFoundError):   # no git here: an installed console has none, and no checkout either
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _git_or_fail(repo: Path | None, *args: str, what: str, timeout: int = 600) -> str:
    cmd = ["git", *(["-C", str(repo)] if repo else []), *args]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired as err:
        raise BundleError(f"{what}: git took longer than {timeout} s") from err
    except FileNotFoundError as err:
        raise BundleError(f"{what}: git is not installed here") from err
    if result.returncode != 0:
        raise BundleError(f"{what}: {result.stderr.strip()[-400:]}")
    return result.stdout.strip()


def revision(repo: Path) -> dict:
    commit = _git(repo, "rev-parse", "--short=12", "HEAD")
    dirty = bool(_git(repo, "status", "--porcelain", "--untracked-files=no"))
    return {"commit": commit or "unknown", "dirty": dirty}


# Git sources ------------------------------------------------------------------

def _cache_path(url: str) -> Path:
    tail = re.sub(r"[^A-Za-z0-9._-]", "-", url.rstrip("/").rsplit("/", 1)[-1])[:60]
    return cache_dir() / f"{tail}-{hashlib.sha256(url.encode()).hexdigest()[:12]}.git"


def fetch(url: str, ref: str) -> tuple[Path, str]:
    """Bring the cached clone of url up to date. Returns the clone and the full commit ref names."""
    cache = _cache_path(url)
    if not (cache / "HEAD").is_file():
        cache.parent.mkdir(parents=True, exist_ok=True)
        _git_or_fail(None, "clone", "-q", "--mirror", url, str(cache), what=f"could not clone {url}")
    else:
        _git_or_fail(cache, "fetch", "-q", "--prune", "--tags", "origin", what=f"could not fetch {url}")
    commit = ""
    for name in (f"refs/heads/{ref}", f"refs/tags/{ref}"):
        commit = _git(cache, "rev-parse", "--verify", "-q", f"{name}^{{commit}}")
        if commit:
            break
    if not SHA.match(commit):
        raise BundleError(f"{url} has no branch or tag called {ref}")
    return cache, commit


def remote_head(url: str, ref: str) -> str:
    """The commit ref names at url now, without a clone. Empty when it cannot be read."""
    out = _git(None, "ls-remote", url, f"refs/heads/{ref}", f"refs/tags/{ref}", f"refs/tags/{ref}^{{}}", timeout=60)
    found = {}
    for line in out.splitlines():
        sha, _, name = line.partition("\t")
        found[name] = sha
    for name in (f"refs/heads/{ref}", f"refs/tags/{ref}^{{}}", f"refs/tags/{ref}"):
        if SHA.match(found.get(name, "")):
            return found[name]
    return ""


def _export(cache: Path, commit: str, dest: Path) -> None:
    """The tree of one commit, unpacked into dest."""
    data = subprocess.run(["git", "-C", str(cache), "archive", "--format=tar", commit],
                          capture_output=True, timeout=600)
    if data.returncode != 0:
        raise BundleError(f"could not export {commit[:12]}: {data.stderr.decode(errors='replace')[-300:]}")
    with tarfile.open(fileobj=io.BytesIO(data.stdout)) as tar:
        tar.extractall(dest, filter="data")


def _clean_clone(origin: str, url: str | None, ref: str | None, dest: Path) -> None:
    args = ["clone", "-q", "--depth", "1"]
    if ref:
        args += ["--branch", ref]
    _git_or_fail(None, *args, origin, str(dest), what=f"could not clone {url or origin}")
    if url:
        _git(dest, "remote", "set-url", "origin", url)


def source_mode(table: dict, catalog: Path, mode: str) -> str:
    """Which place a source repository is read from: local or git."""
    if mode not in MODES:
        raise BundleError(f"--from is one of {', '.join(MODES)}")
    has_local = bool(table.get("repo")) and repo_dir(table["repo"], catalog, required=False) is not None
    has_git = bool(table.get("git_url"))
    if mode == "local":
        if not has_local:
            raise BundleError(f"{table.get('repo') or 'the repository'} is not checked out beside the catalog")
        return "local"
    if mode == "git":
        if not has_git:
            if has_local:
                return "local"  # no address to fetch from: the folder is all there is
            raise BundleError("the manifest names no git_url to fetch from")
        return "git"
    return "local" if has_local else ("git" if has_git else "local")


# Trees ------------------------------------------------------------------------

def _add_tree(tar: tarfile.TarFile, src: Path, arcname: str, boundary: Path) -> None:
    """Add src (a file or folder) under arcname. Links are followed while they stay inside boundary."""
    boundary = boundary.resolve()

    def inside(path: Path) -> Path:
        real = path.resolve()
        if real != boundary and not real.is_relative_to(boundary):
            raise BundleError(f"{path} points outside {boundary.name}")
        return real

    def add_file(path: Path, name: str) -> None:
        real = inside(path)
        info = tar.gettarinfo(str(real), arcname=name)
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        with real.open("rb") as handle:
            tar.addfile(info, handle)

    if src.is_file():
        add_file(src, arcname or src.name)
        return
    visited: set[Path] = set()

    def walk(folder: Path, prefix: str) -> None:
        real = inside(folder)
        if real in visited:
            raise BundleError(f"{folder} links back into itself")
        visited.add(real)
        for path in sorted(folder.iterdir()):
            if path.name in SKIP or path.suffix == ".pyc":
                continue
            name = f"{prefix}/{path.name}" if prefix else path.name
            if path.is_dir():
                walk(path, name)
            elif path.is_file():
                add_file(path, name)
            elif path.is_symlink():
                raise BundleError(f"{path} is a broken link")
        visited.discard(real)

    walk(src, arcname)


ICON = ".ddt-icon.svg"
ICON_BYTES = 64 * 1024


def _with_icon(data: bytes, icon: Path) -> bytes:
    """The bundle with the catalog's icon.svg for the tool added, for a tool whose code is in another repository."""
    if not icon.is_file():
        return data
    svg = icon.read_bytes()
    if len(svg) > ICON_BYTES or b"<svg" not in svg:
        raise BundleError(f"{icon} is not an SVG of at most {ICON_BYTES // 1024} KB")
    out = io.BytesIO()
    with tarfile.open(fileobj=io.BytesIO(data)) as old, tarfile.open(fileobj=out, mode="w:gz") as new:
        for member in old:
            new.addfile(member, old.extractfile(member) if member.isfile() else None)
        info = tarfile.TarInfo(ICON)
        info.size, info.mode = len(svg), 0o644
        new.addfile(info, io.BytesIO(svg))
    return out.getvalue()


def tree_id(data: bytes) -> str:
    """The same for the same files, whenever and wherever they were packed: names, contents and the x bit."""
    digest = hashlib.sha256()
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        rows = []
        for member in tar:
            if member.isfile():
                inside = hashlib.sha256(tar.extractfile(member).read()).hexdigest()
                rows.append(f"{member.name.removeprefix('./')}\0{bool(member.mode & 0o100)}\0{inside}\n")
    for row in sorted(rows):
        digest.update(row.encode())
    return digest.hexdigest()[:16]


def pi_bundle(tool: dict, catalog: Path, mode: str = "auto") -> tuple[bytes, dict]:
    """catalog: the root of the catalog the tool's manifest is in."""
    buf = io.BytesIO()
    source = tool.get("source")
    extra: dict = {}
    if source is None:
        repo = catalog.resolve()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            _add_tree(tar, repo / "tools" / tool["name"], "", boundary=repo)
        label = repo.name
        rev = revision(repo)
    else:
        from .manifest import repo_label
        label = repo_label(source)
        where = source_mode(source, catalog, mode)
        if where == "git":
            cache, commit = fetch(source["git_url"], source["ref"])
            rev = {"commit": commit[:12], "dirty": False}
            extra = {"remote": source["git_url"], "ref": source["ref"], "from": "git"}
            with tempfile.TemporaryDirectory() as tmp:
                if source["git"]:
                    clone = Path(tmp) / "src"
                    _clean_clone(f"file://{cache}", source["git_url"], source["ref"], clone)
                    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
                        tar.add(clone, arcname=".", recursive=True)
                else:
                    tree = Path(tmp) / "tree"
                    tree.mkdir()
                    _export(cache, commit, tree)
                    _pack_files(buf, source["files"], tree, label)
        else:
            repo = repo_dir(source["repo"], catalog)
            rev = revision(repo)
            extra = {"from": "local"}
            if source.get("git_url"):
                extra.update({"remote": source["git_url"], "ref": source["ref"]})
            if source["git"]:
                with tempfile.TemporaryDirectory() as tmp:
                    clone = Path(tmp) / "src"
                    origin = _git(repo, "remote", "get-url", "origin") or source.get("git_url") or None
                    _clean_clone(f"file://{repo}", origin, None, clone)
                    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
                        tar.add(clone, arcname=".", recursive=True)
                rev["dirty"] = False  # a clean clone of HEAD: local edits are not in it
            else:
                _pack_files(buf, source["files"], repo, label)
    data = buf.getvalue()
    if source is not None:
        data = _with_icon(data, catalog / "tools" / tool["name"] / "icon.svg")
    if len(data) > MAX_BYTES:
        raise BundleError(f"bundle is {len(data) // 1048576} MB, over the {MAX_BYTES // 1048576} MB limit")
    meta = {"repo": label, **rev, "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "format": "tar.gz", "size": len(data), "version": tool.get("version", ""), "tree": tree_id(data), **extra}
    return data, meta


def _pack_files(buf: io.BytesIO, files: list[dict], repo: Path, label: str) -> None:
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for item in files:
            src = (repo / item["from"])
            real = src.resolve()
            if real != repo.resolve() and not real.is_relative_to(repo.resolve()):
                raise BundleError(f"{item['from']} is outside {label}")
            if not src.exists():
                raise BundleError(f"{item['from']} not found in {label}")
            _add_tree(tar, src, item["to"].strip("/"), boundary=repo)


# Site data ----------------------------------------------------------------------

PRIVATE = [
    ("a LAN address", re.compile(rb"(?<![0-9.])(?:10\.(?:[0-9]{1,3}\.){2}[0-9]{1,3}|192\.168\.[0-9]{1,3}\.[0-9]{1,3}"
                                 rb"|172\.(?:1[6-9]|2[0-9]|3[01])\.[0-9]{1,3}\.[0-9]{1,3})(?![0-9])")),
    ("a home folder", re.compile(rb"/home/[a-z_][a-z0-9_-]{1,31}")),
    ("a private key", re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("an email address", re.compile(rb"[A-Za-z0-9._%+-]+@(?!example\.(?:com|org|net)\b)(?!users\.noreply\.github\.com)"
                                    rb"[A-Za-z0-9-]+\.[A-Za-z0-9.-]*[A-Za-z]{2,}(?<!\.local)(?![A-Za-z0-9.-])")),
]
TEXT_LIMIT = 2 * 1024 * 1024


def site_data(data: bytes, limit: int = 200) -> list[str]:
    """Things in a Pi bundle that tie it to one site: LAN addresses, home folders, keys, email addresses.

    A bundle meant to be shared should have none. Each finding is "path:line: what".
    """
    found: list[str] = []
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for member in tar:
            if not member.isfile() or member.size > TEXT_LIMIT or "/.git/" in f"/{member.name}":
                continue
            raw = tar.extractfile(member).read()
            if b"\0" in raw[:4096]:
                continue  # binary
            for number, line in enumerate(raw.splitlines(), start=1):
                for what, pattern in PRIVATE:
                    if pattern.search(line):
                        found.append(f"{member.name.removeprefix('./')}:{number}: {what}")
                        if len(found) >= limit:
                            return found
    return found


# ESP32 firmware -----------------------------------------------------------------

def firmware_repo(tool: dict, catalog: Path) -> Path:
    fw = tool["firmware"]
    if fw["repo"]:
        found = repo_dir(fw["repo"], catalog, required=not fw["git_url"])
        if found:
            return found
    raise BundleError(f"{tool['name']}: the firmware's repository is not checked out beside the catalog. "
                      "ESPHome builds run in a checkout: clone it there first.")


def firmware_path(tool: dict, catalog: Path) -> Path:
    fw = tool["firmware"]
    config = firmware_repo(tool, catalog) / fw["config"]
    env = config.parent / ".esphome" / "build" / fw["node"] / ".pioenvs" / fw["node"]
    for name in ("firmware.ota.bin", "firmware.bin"):
        if (env / name).is_file():
            return env / name
    raise BundleError(f"no built firmware in {env}; run the build first")


def build_firmware(tool: dict, catalog: Path, esphome: str = "esphome") -> tuple[bytes, dict]:
    """Compile with ESPHome and return the image. This is a heavy job: run it on the dev VM."""
    fw = tool["firmware"]
    repo = firmware_repo(tool, catalog)
    config = repo / fw["config"]
    if not config.is_file():
        raise BundleError(f"{fw['config']} not found in {fw['repo']}")
    result = subprocess.run([esphome, "compile", str(config)], cwd=config.parent, capture_output=True, text=True)
    if result.returncode != 0:
        tail = "\n".join((result.stdout + result.stderr).splitlines()[-30:])
        raise BundleError(f"esphome compile failed:\n{tail}")
    return firmware_bytes(tool, catalog)


def firmware_bytes(tool: dict, catalog: Path) -> tuple[bytes, dict]:
    path = firmware_path(tool, catalog)
    data = path.read_bytes()
    repo = firmware_repo(tool, catalog)
    fw = tool["firmware"]
    meta = {"repo": fw["repo"], **revision(repo),
            "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(path.stat().st_mtime)),
            "format": "bin", "size": len(data), "file": path.name, "from": "local"}
    if fw.get("git_url"):
        meta.update({"remote": fw["git_url"], "ref": fw["ref"]})
    return data, meta
