#!/usr/bin/env python3
"""
Checks every apps/<id>.app and builds catalog.json from them.

  python3 scripts/build_catalog.py                 write catalog.json
  python3 scripts/build_catalog.py --check         only check (exit 1 on any problem)
  python3 scripts/build_catalog.py --check --against old-catalog.json
                                                   also require a higher version when an app's file changed

The rules mirror what WebOS itself enforces when it installs a package, so a package that passes
here will install there. No third-party packages are needed.
"""
import argparse
import base64
import hashlib
import json
import posixpath
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APPS = ROOT / "apps"

CATEGORIES = ["Utilities", "Productivity", "Creativity", "Games", "Developer", "Other"]
RESERVED = {"system", "storage", "notepad", "editor", "files", "terminal", "settings", "photos", "builder", "browser", "store", "webos", "os"}
ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}$")
VERSION = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")
ICON_KEY = re.compile(r"^[a-z][a-z0-9_]{0,30}$")
IMAGE_FILE = re.compile(r"\.(svg|png|jpe?g|webp|gif)$", re.I)
FLAGS = {"network", "apps.list", "apps.launch", "notifications"}
FS_PERMISSIONS = {"fs.read", "fs.write"}
MIME = {"svg": "image/svg+xml", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}

MAX_APP_FILE = 25 * 1024 * 1024
MAX_FILES = 500
MAX_ONE_FILE = 20 * 1024 * 1024
MAX_TOTAL = 50 * 1024 * 1024
MAX_ICON_DATA_URL = 96 * 1024


def vkey(v):
    return tuple(int(x) for x in v.split("."))


def safe_path(p):
    """A relative path inside the package: no leading slash, no '..', no backslashes."""
    if not isinstance(p, str) or p == "" or p.startswith("/") or "\\" in p or "\0" in p:
        return None
    norm = posixpath.normpath(p)
    if norm.startswith("..") or norm == ".":
        return None
    return norm


def permission(raw):
    """The canonical form of a permission, or raise ValueError."""
    if not isinstance(raw, str):
        raise ValueError("a permission must be a string")
    text = raw.strip()
    if text in FLAGS:
        return text
    name, sep, path = text.partition(":")
    if name in FS_PERMISSIONS and sep:
        norm = posixpath.normpath(path)
        if not norm.startswith("/") or ".." in norm.split("/"):
            raise ValueError(f'"{raw}": the folder must be an absolute path without ".."')
        if not (norm == "/home/user" or norm.startswith("/home/user/") or norm == "/tmp" or norm.startswith("/tmp/")):
            raise ValueError(f'"{raw}": apps can only ask for folders under /home/user or /tmp')
        return f"{name}:{norm}"
    raise ValueError(f'"{raw}" is not a permission WebOS knows')


def read_package(path, problems):
    """Return (manifest, files{name: ZipInfo}, zipfile) or None, appending to problems."""
    if path.stat().st_size > MAX_APP_FILE:
        problems.append("the file is larger than 25 MB")
        return None
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        problems.append("it is not a valid .app (zip) file")
        return None
    infos = [i for i in zf.infolist() if not i.is_dir()]
    if len(infos) > MAX_FILES:
        problems.append(f"it holds {len(infos)} files; the limit is {MAX_FILES}")
        return None
    if sum(i.file_size for i in infos) > MAX_TOTAL or any(i.file_size > MAX_ONE_FILE for i in infos):
        problems.append("it is too large once unpacked (50 MB in all, 20 MB per file)")
        return None
    files = {}
    for i in infos:
        p = safe_path(i.filename)
        if p is None:
            problems.append(f'"{i.filename}" is not a safe path inside the package')
            return None
        files[p] = i
    if "manifest.json" not in files:
        problems.append("manifest.json is missing at the top of the package")
        return None
    try:
        manifest = json.loads(zf.read(files["manifest.json"]).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        problems.append("manifest.json is not valid JSON")
        return None
    if not isinstance(manifest, dict):
        problems.append("manifest.json must be a JSON object")
        return None
    return manifest, files, zf


def text_field(m, key, maxlen, required, problems):
    v = m.get(key)
    if v is None:
        if required:
            problems.append(f'"{key}" is required')
        return None
    if not isinstance(v, str) or not v.strip() or len(v) > maxlen:
        problems.append(f'"{key}" must be a non-empty string of at most {maxlen} characters')
        return None
    return v.strip()


def check_app(path):
    """Return (entry, problems)."""
    problems = []
    got = read_package(path, problems)
    if got is None:
        return None, problems
    m, files, zf = got
    stem = path.stem

    app_id = text_field(m, "id", 32, True, problems)
    if app_id is not None:
        if not ID.match(app_id):
            problems.append('"id" must be 2-32 characters: lowercase letters, digits and "-"')
        elif app_id in RESERVED:
            problems.append(f'"{app_id}" is a reserved id')
        elif app_id != stem:
            problems.append(f'the file must be called "{app_id}.app" to match its id (it is "{path.name}")')
    name = text_field(m, "name", 40, True, problems)
    version = text_field(m, "version", 20, True, problems)
    if version is not None and not VERSION.match(version):
        problems.append('"version" must look like 1.0.0')
    description = text_field(m, "description", 200, False, problems) or ""
    author = text_field(m, "author", 80, False, problems) or ""

    category = m.get("category", "Other")
    if category not in CATEGORIES:
        problems.append('"category" must be one of: ' + ", ".join(CATEGORIES))
        category = "Other"

    entry = m.get("entry", "index.html")
    entry_path = safe_path(entry)
    if entry_path is None:
        problems.append('"entry" must be a relative file path inside the package')
    elif entry_path not in files:
        problems.append(f'the entry file "{entry_path}" is not in the package')

    perms = []
    raw_perms = m.get("permissions", [])
    if not isinstance(raw_perms, list) or len(raw_perms) > 20:
        problems.append('"permissions" must be a list of at most 20 strings')
    else:
        for p in raw_perms:
            try:
                c = permission(p)
                if c not in perms:
                    perms.append(c)
            except ValueError as e:
                problems.append(str(e))

    icon = "app"
    raw_icon = m.get("icon")
    if raw_icon is not None:
        if isinstance(raw_icon, str) and ICON_KEY.match(raw_icon) and not IMAGE_FILE.search(raw_icon):
            icon = raw_icon
        else:
            ip = safe_path(raw_icon)
            if ip is None or not IMAGE_FILE.search(raw_icon):
                problems.append('"icon" must be a built-in icon name or an svg/png/jpg/webp/gif file in the package')
            elif ip not in files:
                problems.append(f'the icon file "{ip}" is not in the package')
            else:
                data = zf.read(files[ip])
                url = f"data:{MIME[ip.rsplit('.', 1)[1].lower()]};base64," + base64.b64encode(data).decode()
                icon = url if len(url) <= MAX_ICON_DATA_URL else "app"  # too big for the listing; the installed app still has it

    if problems:
        return None, problems
    raw = path.read_bytes()
    return {
        "id": app_id,
        "name": name,
        "version": version,
        "description": description,
        "author": author,
        "category": category,
        "permissions": perms,
        "icon": icon,
        "url": f"apps/{path.name}",
        "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }, []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="only check, don't write catalog.json")
    ap.add_argument("--against", help="an earlier catalog.json: a changed app must have a higher version")
    args = ap.parse_args()

    old = {}
    if args.against:
        try:
            old = {a["id"]: a for a in json.load(open(args.against))["apps"]}
        except (OSError, ValueError, KeyError):
            old = {}

    entries, failed = [], False
    for path in sorted(APPS.glob("*")):
        if path.name.startswith("."):
            continue
        if path.suffix != ".app" or not path.is_file():
            print(f"::error file=apps/{path.name}::Only .app files belong in apps/")
            failed = True
            continue
        entry, problems = check_app(path)
        if problems:
            failed = True
            for p in problems:
                print(f"::error file=apps/{path.name}::{p}")
            continue
        before = old.get(entry["id"])
        if before and before.get("sha256") != entry["sha256"] and vkey(entry["version"]) <= vkey(before["version"]):
            print(f"::error file=apps/{path.name}::the package changed, so its version must be higher than {before['version']} (it is {entry['version']})")
            failed = True
            continue
        entries.append(entry)
        print(f"ok  {path.name}  {entry['name']} {entry['version']}")

    if failed:
        print("\nSome packages have problems (see above).")
        sys.exit(1)
    if args.check:
        print(f"\n{len(entries)} apps checked.")
        return
    catalog = {"name": "WebOS Apps", "apps": entries}
    (ROOT / "catalog.json").write_text(json.dumps(catalog, indent=2) + "\n")
    print(f"\ncatalog.json written with {len(entries)} apps.")


if __name__ == "__main__":
    main()
