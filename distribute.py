"""Export the independent toolkit's product page for an existing static website."""
import argparse
import hashlib
from html import escape
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from urllib.parse import quote, unquote, urlsplit, urlunsplit
from zipfile import BadZipFile, ZipFile

from build import build_archive


HERE = Path(__file__).resolve().parent
ARCHIVE = "BeamWeft-Agent.pyz"
HOSTS = (
    ("antigravity", "Antigravity", "antigravity", "auto"),
    ("codex", "Codex", "codex", "auto"),
    ("claude", "Claude Code", "claude", "auto"),
    ("workbuddy", "WorkBuddy", "workbuddy", "auto"),
    ("trae", "TRAE", "trae", "manual"),
    ("deepseek", "DeepSeek Harness", "deepseek", "manual"),
    ("generic", "MCP", "other", "manual"),
)


def release_url(value, *, preview=False, checkout=False):
    if any(ord(char) < 32 or char == "\\" for char in value):
        raise ValueError("Use an absolute HTTPS URL without control characters or backslashes.")
    url = urlsplit(value)
    host = url.hostname
    if not host or url.username is not None or url.password is not None:
        raise ValueError("Use a website URL without embedded credentials.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    loopback = host == "localhost" or ip is not None and ip.is_loopback
    if url.scheme != "https" and not (preview and loopback and url.scheme == "http"):
        raise ValueError("Use HTTPS for the published website and checkout URLs.")
    if not preview and loopback:
        raise ValueError("The published website needs a shareable hostname.")
    host = host.encode("idna").decode("ascii")
    if not ip and not all(re.fullmatch(r"[a-z\d](?:[a-z\d-]{0,61}[a-z\d])?", label, flags=re.I)
                          for label in host.split(".")):
        raise ValueError("Invalid website hostname.")
    if "%" in host or url.port == 0:
        raise ValueError("Invalid website address or port.")
    if checkout:
        return value
    if url.query or url.fragment:
        raise ValueError("The product page base URL must be a directory without query or fragment.")
    parts = [unquote(part) for part in url.path.strip("/").split("/") if part]
    if any(part in (".", "..") or "/" in part or "\\" in part for part in parts):
        raise ValueError("Use the canonical product directory without dot segments or encoded separators.")
    path = "/" + "".join(quote(part, safe="") + "/" for part in parts)
    authority = f"[{host}]" if ip and ip.version == 6 else host
    if url.port is not None:
        authority += f":{url.port}"
    return urlunsplit((url.scheme, authority, path, "", ""))


def copy_site(destination, public_url=None):
    source = HERE / "site"
    for name in ("site.css", "site.js"):
        shutil.copyfile(source / name, destination / name)
    page = (source / "index.html").read_text(encoding="utf-8")
    image_url = (public_url or "./") + "assets/optics.webp"
    metadata = [f'<meta property="og:image" content="{escape(image_url, quote=True)}">']
    if public_url:
        href = escape(public_url, quote=True)
        metadata += [f'<link rel="canonical" href="{href}">', f'<meta property="og:url" content="{href}">']
    (destination / "index.html").write_text(page.replace("</head>", "  " + "\n  ".join(metadata) + "\n</head>", 1),
                                           encoding="utf-8")
    for asset in sorted((source / "assets").rglob("*")):
        relative = asset.relative_to(source)
        if asset.is_symlink() or not asset.resolve().is_relative_to(source.resolve()):
            raise ValueError(f"Site asset is outside of the source directory: {relative}")
        if asset.is_file() and not any(part.startswith(".") for part in relative.parts):
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(asset, target)


def render_release(destination, base_url=None, *, delivery="public", purchase_url=None, price_label=None, installer=None,
                   engine_source=None, installer_url=None, installer_sha256=None):
    """Write a complete static release into an empty staging directory."""
    if delivery not in {"public", "installer", "preview"}:
        raise ValueError("Unknown toolkit distribution mode.")
    if not base_url and delivery != "public":
        raise ValueError("A packaged download needs its absolute website directory. Supply --base-url.")
    base = release_url(base_url, preview=delivery == "preview") if base_url else None
    checkout = release_url(purchase_url, checkout=True) if purchase_url else None
    download = release_url(installer_url, checkout=True) if installer_url else None
    if download and (delivery != "public" or installer is not None):
        raise ValueError("Use either an external installer URL or a packaged installer.")
    if installer_sha256 is not None and (not download or not re.fullmatch(r"[a-fA-F0-9]{64}", installer_sha256)):
        raise ValueError("Supply an external installer URL and its 64-character SHA-256 digest.")
    copy_site(destination, public_url=base if delivery == "public" else None)
    manifest = {
        "version": (HERE / "VERSION").read_text(encoding="utf-8").strip(),
        "delivery": delivery,
        "platform": "Windows",
        "prerequisites": "Windows PowerShell, Python 3.11+ or winget",
        "public_url": None if delivery == "preview" else base,
        "purchase_url": checkout,
        "price_label": price_label or None,
        "download_url": download,
        "hosts": [],
    }
    if installer_sha256:
        manifest["sha256"] = installer_sha256.lower()
    if delivery != "public":
        archive = destination / ARCHIVE
        if installer is None:
            build_archive(archive, engine_source=engine_source)
        else:
            with ZipFile(installer) as existing:
                required = {"__main__.py", "payload/skills/beamweft/SKILL.md", "payload/VERSION"}
                if not required.issubset(existing.namelist()):
                    raise ValueError("Expected a BeamWeft Agent Toolkit installer archive.")
                if existing.read("payload/VERSION").decode("utf-8").strip() != manifest["version"]:
                    raise ValueError("The selected installer's version differs from this toolkit site release.")
            shutil.copyfile(installer, archive)
        with archive.open("rb") as package:
            digest = hashlib.file_digest(package, "sha256").hexdigest()
        manifest.update(download_url="./" + ARCHIVE, sha256=digest, size_bytes=archive.stat().st_size)
        template = (HERE / "install-agent.ps1").read_text(encoding="ascii")
        # Local preview must remain reachable on Windows machines with an outbound proxy.
        flags = "--noproxy '*'" if delivery == "preview" else "--proto '=https' --proto-redir '=https'"
        scripts = destination / "install"
        scripts.mkdir()
    for host_id, name, target, mode in HOSTS:
        command = "py -3 .\\" + ARCHIVE + " --agent " + target
        if download:
            address = download.replace("'", "''")
            verify = (f"if ((Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash -ne '{installer_sha256}') "
                      "{ throw 'Installer SHA-256 mismatch. Download the current official release.' }; "
                      if installer_sha256 else "")
            command = ("$p = Join-Path $env:TEMP ('BeamWeft-' + [guid]::NewGuid() + '.pyz'); "
                       f"curl.exe --proto '=https' --proto-redir '=https' -fsSL -o $p -- '{address}'; "
                       "if ($LASTEXITCODE -ne 0) { throw 'Installer download failed.' }; "
                       f"{verify}py -3 $p --agent {target}")
        if delivery != "public":
            script = (template.replace("__KIT_URL__", base + ARCHIVE).replace("__KIT_SHA__", digest)
                      .replace("__AGENT__", target).replace("__DOWNLOAD_FLAGS__", flags))
            (scripts / f"{target}.ps1").write_text(script, encoding="ascii", newline="\r\n")
            script_url = base + f"install/{target}.ps1"
            command = (f"$p = Join-Path $env:TEMP 'BeamWeft-{target}.ps1'; "
                       f"curl.exe {flags} -fsSL '{script_url}' -o $p; if ($LASTEXITCODE -eq 0) {{ & $p }}")
        manifest["hosts"].append({"id": host_id, "name": name, "mode": mode, "command": command})
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                              encoding="utf-8")
    return manifest


def export_release(destination, base_url=None, *, include_installer=False, purchase_url=None, price_label=None,
                   installer=None, engine_source=None, installer_url=None, installer_sha256=None):
    """Keep exports separate from the live website so previously published binaries cannot leak into a public build."""
    destination = Path(destination).resolve()
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise ValueError("Choose a new or empty release directory; existing websites and previous releases are preserved.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".beamweft-release-") as temp:
        staging = Path(temp) / "site"
        staging.mkdir()
        render_release(staging, base_url, delivery="installer" if include_installer else "public",
                       purchase_url=purchase_url, price_label=price_label, installer=installer, engine_source=engine_source,
                       installer_url=installer_url, installer_sha256=installer_sha256)
        if destination.exists():
            destination.rmdir()  # Only succeeds when still empty.
        for attempt in range(5):
            try:
                os.rename(staging, destination)
                break
            except PermissionError as exc:
                # Windows scanners can briefly hold a just-written executable or script.
                if getattr(exc, "winerror", None) not in {5, 32} or attempt == 4:
                    raise
                time.sleep(0.1 * (2 ** attempt))
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New or empty directory to export")
    parser.add_argument("--base-url", help="Full public HTTPS page directory; required with --include-installer")
    parser.add_argument("--purchase-url", help="Actual public checkout or procurement page")
    parser.add_argument("--price-label", help="Actual published price as plain text, including currency and period")
    parser.add_argument("--installer-url", help="Public HTTPS download for a licensed BeamWeft-Agent.pyz")
    parser.add_argument("--installer-sha256", help="Expected SHA-256 of that hosted installer")
    parser.add_argument("--include-installer", action="store_true",
                        help="Also export downloadable binaries and setup scripts. Anyone with access can download them.")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--installer", type=Path, help="Use an existing standalone toolkit archive")
    source.add_argument("--engine-source", type=Path, help="Source checkout to use when building a new installer")
    args = parser.parse_args()
    try:
        print(export_release(args.destination, args.base_url, include_installer=args.include_installer,
                             purchase_url=args.purchase_url, price_label=args.price_label,
                             installer=args.installer, engine_source=args.engine_source,
                             installer_url=args.installer_url, installer_sha256=args.installer_sha256))
    except (OSError, ValueError, BadZipFile) as exc:
        parser.exit(1, f"Toolkit export: {exc}\n")
