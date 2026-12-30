#!/usr/bin/env python3
"""Auto-generate AltStore/Feather-compatible source.json from apps.json."""

from __future__ import annotations

import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APPS_CONFIG = ROOT / "apps.json"
SOURCE_OUT = ROOT / "source.json"
README_PATH = ROOT / "README.md"
USER_AGENT = "MoonMao-Feather-Repo/1.0"


def get_github_token() -> str | None:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token.strip()
    try:
        out = subprocess.check_output(
            ["gh", "auth", "token"], stderr=subprocess.DEVNULL, text=True
        ).strip()
        return out or None
    except Exception:
        return None


def http_get_json(url: str, token: str | None = None) -> object:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
    }
    if token and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def inspect_ipa(download_url: str, token: str | None = None) -> dict[str, str]:
    headers = {"User-Agent": USER_AGENT}
    if token and "github.com" in download_url:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(download_url, headers=headers)
    with tempfile.NamedTemporaryFile(suffix=".ipa") as tmp:
        with urllib.request.urlopen(req, timeout=120) as resp:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                tmp.write(chunk)
        tmp.flush()
        with zipfile.ZipFile(tmp.name) as zf:
            plists = [
                n
                for n in zf.namelist()
                if n.startswith("Payload/")
                and n.endswith(".app/Info.plist")
                and n.count("/") == 2
            ]
            if not plists:
                raise RuntimeError(f"No Payload/*.app/Info.plist found in {download_url}")
            info = plistlib.loads(zf.read(plists[0]))
            return {
                "bundleIdentifier": str(info.get("CFBundleIdentifier", "")).strip(),
                "version": str(info.get("CFBundleShortVersionString", "")).strip(),
                "buildVersion": str(info.get("CFBundleVersion", "")).strip(),
                "minOSVersion": str(info.get("MinimumOSVersion", "")).strip(),
                "displayName": str(
                    info.get("CFBundleDisplayName") or info.get("CFBundleName") or ""
                ).strip(),
            }


def load_existing_cache() -> dict[str, dict[str, str]]:
    """Map downloadURL -> previously inspected IPA metadata to avoid redundant downloads."""
    cache: dict[str, dict[str, str]] = {}
    if not SOURCE_OUT.exists():
        return cache
    try:
        existing = json.loads(SOURCE_OUT.read_text(encoding="utf-8"))
    except Exception:
        return cache
    for app in existing.get("apps", []):
        bid = app.get("bundleIdentifier", "")
        for ver in app.get("versions", []):
            url = ver.get("downloadURL")
            if url:
                cache[url] = {
                    "bundleIdentifier": bid,
                    "version": str(ver.get("version", "")),
                    "buildVersion": str(ver.get("buildVersion", "")),
                    "minOSVersion": str(ver.get("minOSVersion") or app.get("minOSVersion") or ""),
                }
    return cache


def parse_version_from_tag(tag: str) -> str:
    m = re.search(r"v?(\d+\.\d+(?:\.\d+)*)", tag)
    return m.group(1) if m else tag.lstrip("v")


def clean_release_notes(body: str | None, max_len: int = 1200) -> str:
    if not body:
        return ""
    text = body.strip()
    if len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text


def build_github_app(
    cfg: dict, token: str | None, cache: dict[str, dict[str, str]]
) -> dict:
    repo = cfg["repo"]
    pattern = re.compile(cfg.get("asset_pattern", r"\.ipa$"), re.IGNORECASE)
    max_versions = int(cfg.get("max_versions", 5))
    include_prerelease = bool(cfg.get("include_prerelease", False))
    skip_prefixes = tuple(cfg.get("skip_title_prefixes", []))

    releases = http_get_json(
        f"https://api.github.com/repos/{repo}/releases?per_page=30", token=token
    )
    assert isinstance(releases, list)

    versions: list[dict] = []
    bundle_id = cfg.get("bundleIdentifier", "")
    min_os = cfg.get("minOSVersion", "")

    for rel in releases:
        if rel.get("draft"):
            continue
        if rel.get("prerelease") and not include_prerelease:
            continue
        rel_name = (rel.get("name") or "").strip()
        if skip_prefixes and rel_name.startswith(skip_prefixes):
            continue

        matched_asset = None
        for asset in rel.get("assets", []):
            if pattern.search(asset.get("name", "")):
                matched_asset = asset
                break
        if not matched_asset:
            continue

        download_url = matched_asset["browser_download_url"]
        size = int(matched_asset.get("size", 0))
        date = rel.get("published_at") or rel.get("created_at") or ""
        notes = clean_release_notes(rel.get("body"))

        meta = cache.get(download_url)
        should_inspect = (not meta or not meta.get("bundleIdentifier") or not meta.get("version")) and (
            len(versions) == 0 or not cfg.get("inspect_latest_only", True)
        )
        if should_inspect:
            print(f"[inspect] {repo} -> {download_url}", file=sys.stderr)
            meta = inspect_ipa(download_url, token=token)
        elif not meta:
            meta = {}

        ver_str = meta.get("version") or parse_version_from_tag(rel.get("tag_name", ""))
        build_ver = meta.get("buildVersion") or ""
        ver_min_os = meta.get("minOSVersion") or min_os

        if not bundle_id and meta.get("bundleIdentifier"):
            bundle_id = meta["bundleIdentifier"]
        if not min_os and ver_min_os:
            min_os = ver_min_os

        v_entry: dict = {
            "version": ver_str,
            "date": date,
            "localizedDescription": notes or f"Release {rel.get('tag_name', ver_str)}",
            "downloadURL": download_url,
            "size": size,
        }
        if build_ver:
            v_entry["buildVersion"] = build_ver
        if ver_min_os:
            v_entry["minOSVersion"] = ver_min_os

        versions.append(v_entry)
        if len(versions) >= max_versions:
            break

    if not versions:
        raise RuntimeError(f"No matching IPA release found for {repo}")

    latest = versions[0]
    app_entry: dict = {
        "name": cfg["name"],
        "bundleIdentifier": bundle_id,
        "developerName": cfg.get("developerName") or repo.split("/")[0],
        "subtitle": cfg.get("subtitle", ""),
        "localizedDescription": cfg.get("localizedDescription", ""),
        "iconURL": cfg.get("iconURL", ""),
        "tintColor": cfg.get("tintColor", "#4F7CFF"),
        "screenshotURLs": cfg.get("screenshotURLs", []),
        "appPermissions": cfg.get("appPermissions", {}),
        "version": latest["version"],
        "versionDate": latest["date"],
        "versionDescription": latest["localizedDescription"],
        "downloadURL": latest["downloadURL"],
        "size": latest["size"],
        "versions": versions,
    }
    if min_os:
        app_entry["minOSVersion"] = min_os
    if latest.get("buildVersion"):
        app_entry["buildVersion"] = latest["buildVersion"]
    return app_entry


def build_upstream_source_app(cfg: dict) -> dict:
    feed = http_get_json(cfg["feed_url"])
    assert isinstance(feed, dict)
    match_name = cfg.get("match_name")
    match_bundle = cfg.get("match_bundle")
    matched = None
    for app in feed.get("apps", []):
        if match_name and app.get("name") == match_name:
            matched = dict(app)
            break
        if match_bundle and app.get("bundleIdentifier") == match_bundle:
            matched = dict(app)
            break
    if not matched:
        raise RuntimeError(
            f"App not found in upstream feed {cfg['feed_url']} (name={match_name}, bundle={match_bundle})"
        )
    max_versions = int(cfg.get("max_versions", 5))
    if "versions" in matched and isinstance(matched["versions"], list):
        matched["versions"] = matched["versions"][:max_versions]
        if matched["versions"]:
            latest = matched["versions"][0]
            matched.setdefault("version", latest.get("version", ""))
            matched["versionDate"] = latest.get("date") or matched.get("versionDate", "")
            matched["downloadURL"] = latest.get("downloadURL") or matched.get("downloadURL", "")
            matched["size"] = latest.get("size") or matched.get("size", 0)
    for override_key in ("name", "subtitle", "localizedDescription", "iconURL", "tintColor"):
        if cfg.get(override_key):
            matched[override_key] = cfg[override_key]
    return matched


def build_static_app(cfg: dict) -> dict:
    versions = cfg["versions"]
    latest = versions[0]
    return {
        "name": cfg["name"],
        "bundleIdentifier": cfg["bundleIdentifier"],
        "developerName": cfg.get("developerName", ""),
        "subtitle": cfg.get("subtitle", ""),
        "localizedDescription": cfg.get("localizedDescription", ""),
        "iconURL": cfg.get("iconURL", ""),
        "tintColor": cfg.get("tintColor", "#4F7CFF"),
        "screenshotURLs": cfg.get("screenshotURLs", []),
        "appPermissions": cfg.get("appPermissions", {}),
        "version": latest["version"],
        "versionDate": latest["date"],
        "versionDescription": latest.get("localizedDescription", ""),
        "downloadURL": latest["downloadURL"],
        "size": latest["size"],
        "minOSVersion": latest.get("minOSVersion", cfg.get("minOSVersion", "15.0")),
        "versions": versions,
    }


def format_size(size: int) -> str:
    return f"{size / (1024 * 1024):.1f} MB"


def update_readme(apps: list[dict], repo_meta: dict) -> None:
    if not README_PATH.exists():
        return
    text = README_PATH.read_text(encoding="utf-8")
    start_marker = "<!-- APPS_TABLE_START -->"
    end_marker = "<!-- APPS_TABLE_END -->"
    if start_marker not in text or end_marker not in text:
        return

    lines = [
        "| 应用 | 版本 | Bundle ID | 大小 | 更新时间 (UTC) |",
        "| --- | --- | --- | --- | --- |",
    ]
    for app in apps:
        ver = app["version"]
        if app.get("buildVersion"):
            ver = f"{ver} (`{app['buildVersion']}`)"
        date_short = app.get("versionDate", "")[:10]
        lines.append(
            f"| **{app['name']}** | {ver} | `{app['bundleIdentifier']}` | {format_size(app['size'])} | {date_short} |"
        )

    replacement = f"{start_marker}\n" + "\n".join(lines) + f"\n{end_marker}"
    new_text = re.sub(
        f"{re.escape(start_marker)}.*?{re.escape(end_marker)}",
        replacement,
        text,
        flags=re.DOTALL,
    )
    README_PATH.write_text(new_text, encoding="utf-8")


def main() -> None:
    cfg = json.loads(APPS_CONFIG.read_text(encoding="utf-8"))
    token = get_github_token()
    cache = load_existing_cache()

    apps_out: list[dict] = []
    for app_cfg in cfg["apps"]:
        src_type = app_cfg.get("source", "github_release")
        if src_type == "github_release":
            apps_out.append(build_github_app(app_cfg, token=token, cache=cache))
        elif src_type == "upstream_source":
            apps_out.append(build_upstream_source_app(app_cfg))
        elif src_type == "static":
            apps_out.append(build_static_app(app_cfg))
        else:
            raise ValueError(f"Unsupported source type: {src_type}")

    repo_meta = cfg["repo"]
    source_doc = {
        "name": repo_meta["name"],
        "subtitle": repo_meta.get("subtitle", ""),
        "identifier": repo_meta["identifier"],
        "iconURL": repo_meta.get("iconURL", ""),
        "website": repo_meta.get("website", ""),
        "tintColor": repo_meta.get("tintColor", "#4F7CFF"),
        "apps": apps_out,
        "news": [],
    }

    SOURCE_OUT.write_text(
        json.dumps(source_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    update_readme(apps_out, repo_meta)
    print(f"Updated {SOURCE_OUT.name} with {len(apps_out)} app(s) at {datetime.now(timezone.utc).isoformat()}")


if __name__ == "__main__":
    main()
