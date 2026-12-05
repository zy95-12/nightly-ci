#!/usr/bin/env python3
"""Publish one archived run as a public, one-click download.

OBS is private here (the account blocks public ACLs and public bucket policies), so the
dashboard cannot link to the bucket. Instead this packs the evidence into a slim zip
(without `repro/inputs.tar.gz`, the public GAIA attachments) and attaches it to a GitHub
release in the dashboard repo, whose asset URL is public and does not expire.

    bundle.py --run-dir state/release/archive-20261128-040001 \
              --tag bench-evidence-20261128 --title "GAIA evidence 2026-11-28"
    bundle.py ... --dry-run            # build the zip, skip GitHub

Prints one JSON object: bundle path/url/size/sha256, release and asset ids.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import shutil
import tempfile
import urllib.error
import urllib.parse

import paths
import urllib.request
import zipfile
from pathlib import Path

REPO = os.environ.get("BUNDLE_REPO", "agent-ci-infra/dashboard")
# Full bundle by default: the release asset is what people download from the board, and the
# trajectories live inside repro/inputs.tar.gz. `--slim` drops that one object when a smaller
# download is wanted.
SLIM_EXCLUDE = {"repro/inputs.tar.gz"}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def api(url: str, token: str, data: bytes | None = None, method: str = "GET",
        content_type: str = "application/json") -> dict:
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    if data is not None:
        req.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise SystemExit(f"GitHub API {e.code} {url}: {detail}")


def build_zip(evidence: Path, out: Path, exclude: set[str] | None = None) -> tuple[int, int]:
    """Everything (or slim) in one deterministic zip."""
    files = [p for p in sorted(evidence.rglob("*")) if p.is_file()]
    kept = [p for p in files if p.relative_to(evidence).as_posix() not in (exclude or set())]
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in kept:
            info = zipfile.ZipInfo(path.relative_to(evidence).as_posix(),
                                   date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            with path.open("rb") as fh:
                zf.writestr(info, fh.read())
    return len(kept), len(files) - len(kept)


def upload_asset(release: dict, asset: Path, token: str) -> dict:
    """Stream the file: a full bundle is hundreds of MB and must not sit in memory."""
    conn = http.client.HTTPSConnection("uploads.github.com", timeout=3600)
    size = asset.stat().st_size
    path = f"/repos/{REPO}/releases/{release['id']}/assets?name={urllib.parse.quote(asset.name)}"
    with asset.open("rb") as fh:
        conn.request("POST", path, body=fh, headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/zip",
            "Accept": "application/vnd.github+json", "Content-Length": str(size),
            "User-Agent": "dm-cron-bundle"})
        resp = conn.getresponse()
        body = resp.read()
    conn.close()
    if resp.status >= 400:
        raise SystemExit(f"asset upload {resp.status}: {body[:300]!r}")
    return json.loads(body or b"{}")


def main() -> int:
    global REPO
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", required=True, help="archive dir holding evidence/")
    ap.add_argument("--tag", required=True, help="release tag, e.g. bench-evidence-20261128")
    ap.add_argument("--title", default="", help="release title")
    ap.add_argument("--notes", default="", help="release body (markdown)")
    ap.add_argument("--target", default="main", help="commit-ish the tag points at")
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--token-file", default=str(paths.TOKEN_FILE))
    ap.add_argument("--slim", action="store_true",
                    help="drop repro/inputs.tar.gz (task attachments + trajectories)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    REPO = a.repo

    run_dir = Path(a.run_dir)
    evidence = run_dir / "evidence"
    if not (evidence / "manifest.json").is_file():
        raise SystemExit(f"no manifest under {evidence}")
    run_id = (run_dir / "archive-run-id.txt").read_text().strip()

    out = Path(tempfile.gettempdir()) / f"{a.tag}.zip"
    exclude = SLIM_EXCLUDE if a.slim else set()
    kept, dropped = build_zip(evidence, out, exclude)
    digest = sha256(out)
    result = {"tag": a.tag, "repo": REPO, "bundle": str(out), "slim": a.slim, "objects": kept,
              "excluded": dropped, "size_bytes": out.stat().st_size, "sha256": digest,
              "archive_run_id": run_id}
    if a.dry_run:
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0

    token = Path(a.token_file).read_text().strip()
    body = a.notes or (f"Bench evidence for archive run `{run_id}`.\n\n"
                       f"- slim bundle: no `repro/inputs.tar.gz` (public GAIA attachments)\n"
                       f"- sha256: `{digest}`\n")
    try:
        release = api(f"https://api.github.com/repos/{REPO}/releases", token,
                      json.dumps({"tag_name": a.tag, "target_commitish": a.target,
                                  "name": a.title or a.tag, "body": body,
                                  "draft": False, "prerelease": True}).encode(), "POST")
    except SystemExit as error:
        # A rerun must not create a second release: reuse the existing tag.
        if "422" not in str(error):
            raise
        release = api(f"https://api.github.com/repos/{REPO}/releases/tags/{a.tag}", token)
    # A rerun must replace the asset, not duplicate it: assets are unique by name.
    try:
        assets = api(f"https://api.github.com/repos/{REPO}/releases/{release['id']}/assets", token)
        for old in assets if isinstance(assets, list) else []:
            if old.get("name") == out.name:
                api(f"https://api.github.com/repos/{REPO}/releases/assets/{old['id']}", token,
                    method="DELETE")
                result["replaced_asset"] = old["id"]
    except SystemExit:
        pass
    asset = upload_asset(release, out, token)
    result.update(release_id=release["id"], release_url=release["html_url"],
                  asset_id=asset["id"], bundle_url=asset["browser_download_url"],
                  asset_size=asset["size"])
    # the public URL must serve exactly the bytes we hashed
    h = hashlib.sha256()
    with urllib.request.urlopen(asset["browser_download_url"], timeout=3600) as r:
        for chunk in iter(lambda: r.read(1 << 20), b""):
            h.update(chunk)
    got = h.hexdigest()
    result["verified"] = got == digest
    if not result["verified"]:
        result["error"] = "public download does not match the local sha256"
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result["verified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
