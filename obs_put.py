#!/usr/bin/env python3
"""Huawei OBS uploader used by dm-cron archive.py when boto3 is the only client.

Runs under an interpreter that has boto3 (normally /usr/bin/python3). Reads a JSON job file:

  {"objects": [{"local": "/path/file", "key": "prefix/rel", "sha256": "...", "content_type": "..."}]}

Uploads each object, then downloads it and compares SHA-256. Prints one JSON line:

  {"uploaded": [...], "missing": ["key: reason", ...]}

OBS needs AWS signature V2 and virtual-host addressing; V4 fails PutObject with
XAmzContentSHA256Mismatch. The endpoint is the regional one, without a bucket prefix.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path

REGION = "ap-southeast-1"
ENDPOINT = f"https://obs.{REGION}.myhuaweicloud.com"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", required=True)
    ap.add_argument("--bucket", required=True)
    ap.add_argument("--region", default=REGION)
    ap.add_argument("--endpoint", default="")
    ap.add_argument("--ak", default="")
    ap.add_argument("--sk", default="")
    ap.add_argument("--no-verify", action="store_true")
    args = ap.parse_args()

    args.ak = args.ak or os.environ.get("OBS_AK", "")
    args.sk = args.sk or os.environ.get("OBS_SK", "")
    if not (args.ak and args.sk):
        print(json.dumps({"uploaded": [], "missing": ["没有找到凭证：OBS_AK/OBS_SK"]}))
        return 1

    import boto3
    from botocore.config import Config

    endpoint = args.endpoint or f"https://obs.{args.region}.myhuaweicloud.com"
    client = boto3.client(
        "s3", endpoint_url=endpoint,
        aws_access_key_id=args.ak, aws_secret_access_key=args.sk,
        region_name=args.region,
        config=Config(signature_version="s3", s3={"addressing_style": "virtual"}))

    jobs = json.loads(Path(args.jobs).read_text())["objects"]
    uploaded, missing = [], []
    for job in jobs:
        local, key = Path(job["local"]), job["key"]
        try:
            extra = {"ContentType": job.get("content_type") or "application/octet-stream"}
            client.put_object(Bucket=args.bucket, Key=key, Body=local.read_bytes(), **extra)
            if not args.no_verify:
                with tempfile.TemporaryDirectory() as tmp:
                    got = Path(tmp) / "check"
                    client.download_file(args.bucket, key, str(got))
                    expected = job.get("sha256") or sha256(local)
                    if sha256(got) != expected:
                        raise RuntimeError("sha256 mismatch after download")
            uploaded.append(key)
        except Exception as error:
            missing.append(f"{key}: {type(error).__name__}: {str(error)[:160]}")
    print(json.dumps({"uploaded": uploaded, "missing": missing}, ensure_ascii=False))
    return 0 if not missing else 1


if __name__ == "__main__":
    raise SystemExit(main())
