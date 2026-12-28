#!/usr/bin/env python3
"""Private Video OS API client for a clean Claude Code or Codex session."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "http://127.0.0.1:8765"
TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}


def credential():
    if token := os.environ.get("VIDEO_OS_OPERATOR_TOKEN"):
        return token
    try:
        result = subprocess.run(
            ["aws", "secretsmanager", "get-secret-value", "--region", "us-east-1",
             "--secret-id", "video-production-os/operator", "--query", "SecretString", "--output", "text"],
            check=True, capture_output=True, text=True, timeout=12,
        ).stdout.strip()
        if result.startswith("{"):
            data = json.loads(result)
            result = data.get("password") or data.get("token") or ""
        if result:
            return result
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    raise SystemExit("Set VIDEO_OS_OPERATOR_TOKEN securely or enable AWS access to the existing operator secret.")


def request(path, token, method="GET", data=None, mime="application/json", *, length=None):
    if not path.startswith(("/api/", "/openapi.json")) or path.startswith("//"):
        raise SystemExit("Use an application-relative API path.")
    req = Request(BASE + path, data=data, method=method, headers={"Content-Type": mime})
    if length is not None:
        req.add_header("Content-Length", str(length))
    req.add_unredirected_header("Authorization", "Basic " + base64.b64encode(("operator:" + token).encode()).decode())
    try:
        return urlopen(req, timeout=120)
    except HTTPError as exc:
        try:
            detail = json.loads(exc.read(8192)).get("detail", "Request rejected")
        except ValueError:
            detail = "Request rejected"
        raise SystemExit(f"HTTP {exc.code} {path}: {detail}") from None
    except (URLError, TimeoutError):
        raise SystemExit("Could not reach Video OS. Open the private SSM tunnel to port 8765.") from None


def job_status(doc):
    plan = doc.get("plan") or {}
    result = doc.get("result") or {}
    hybrid = plan.get("hybrid") or {}
    qa = result.get("qa") or {}
    return {key: doc.get(key) for key in ("id", "title", "status", "plan_id", "progress", "error")} | {
        "engines": [s.get("engine_id") for s in hybrid.get("recipe", {}).get("stages", [])],
        "stages": [{key: stage[key] for key in ("stage_id", "engine_id", "inputs", "outputs", "wait_for")}
                   for stage in hybrid.get("recipe", {}).get("stages", [])],
        "alternatives": hybrid.get("alternatives"), "creative_references": hybrid.get("creative_references"),
        "cost": plan.get("cost"), "latest_event": (doc.get("events") or [{}])[-1].get("message"),
        "qa": {key: qa.get(key) for key in ("passed", "checks", "executed_engines", "duration_seconds", "compute_fallbacks")}
              if qa else None,
        "artifact": result.get("artifact"), "supporting": result.get("supporting"),
    }


def download_artifact(path, token, destination, expected):
    if destination.is_symlink():
        raise SystemExit("Choose a regular download filename.")
    if destination.exists():
        checksum = hashlib.sha256()
        with destination.open("rb") as source:
            for chunk in iter(lambda: source.read(1024**2), b""):
                checksum.update(chunk)
        if checksum.hexdigest() == expected:
            return {"file": str(destination), "sha256": expected}
        raise SystemExit("The destination already contains a different file. Choose a new filename.")

    checksum = hashlib.sha256()
    temporary = None
    try:
        with NamedTemporaryFile(dir=destination.parent, prefix=f".{destination.name}.",
                                suffix=".partial", delete=False) as out:
            temporary = Path(out.name)
            with request(path, token) as response:
                for chunk in iter(lambda: response.read(1024**2), b""):
                    checksum.update(chunk)
                    out.write(chunk)
        if checksum.hexdigest() != expected:
            raise SystemExit("Download checksum discrepancy")
        # Install the verified file without replacing a destination created while downloading.
        os.link(temporary, destination)
    except OSError as exc:
        raise SystemExit(f"Could not save the archive download: {exc.strerror}") from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return {"file": str(destination), "sha256": expected}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["discover", "get", "post", "upload", "status", "wait", "download", "contract"])
    parser.add_argument("path", nargs="?")
    parser.add_argument("file", nargs="?", type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--mime")
    parser.add_argument("--timeout", type=int, default=1200)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    token = credential()
    def fetch(path, data=None):
        with request(path, token, method="POST" if data is not None else "GET", data=data) as response:
            return json.load(response)

    if args.action == "discover":
        data = {"workspace": fetch("/api/workspace/status"),
                "channels": [{"id": p["channel_id"], "name": p["name"]}
                             for p in fetch("/api/channels")["channels"]],
                "openapi": "/openapi.json", "inventory": "/api/catalogue/inventory"}
    elif args.action == "contract":
        schemas = fetch("/openapi.json")["components"]["schemas"]
        wanted = (args.path or "ProjectInput,SceneInput,SceneGraphic,CharacterDirection").split(",")
        data = {name: {"required": schemas[name].get("required", []), "properties": schemas[name]["properties"]}
                for name in wanted if name in schemas}
    elif not args.path:
        parser.error("This action requires an API path")
    elif args.action == "get":
        data = fetch(args.path)
    elif args.action == "post":
        if args.file is None:
            parser.error("Give a JSON input file or use - for stdin")
        body = sys.stdin.buffer.read() if str(args.file) == "-" else args.file.read_bytes()
        data = fetch(args.path, body)
        if not args.full and isinstance(data, dict) and {"plan_id", "status", "plan"} <= data.keys():
            data = job_status(data)
    elif args.action == "upload":
        if not args.file or not args.mime:
            parser.error("Give the local media file and --mime")
        with args.file.open("rb") as body:
            size = os.fstat(body.fileno()).st_size
            if not 0 < size <= 64 * 1024**2:
                parser.error("The archive accepts nonempty assets of up to 64 MiB")
            with request(args.path + "?" + urlencode({"name": args.file.name}), token,
                         "POST", body, args.mime, length=size) as response:
                data = json.load(response)
    elif args.action in {"status", "wait"}:
        deadline = monotonic() + args.timeout
        while True:
            data = job_status(fetch(args.path))
            if args.action == "status" or data["status"] in TERMINAL or monotonic() >= deadline:
                break
            if data["status"] == "AWAITING_APPROVAL":
                break
            sleep(8)
    else:
        if not args.file or not args.sha256:
            parser.error("Give a new local filename and the artifact's --sha256")
        data = download_artifact(args.path, token, args.file, args.sha256)
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
