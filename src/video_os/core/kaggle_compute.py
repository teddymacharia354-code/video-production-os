"""Private, versioned Kaggle notebook execution for approved CUDA scene stages."""
from dataclasses import dataclass
from hashlib import sha256
import json
from math import ceil, isfinite
import os
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic, sleep

from video_os.core.archive import ArchiveError, digest, probe_media


class KaggleWorkerError(RuntimeError):
    pass


class KaggleCancelled(Exception):
    pass


@dataclass(frozen=True)
class KaggleGpu:
    token: str
    ready: bool = False
    machine: str = "NvidiaTeslaT4"
    wait_seconds: int = 540

    def __repr__(self):
        return f"KaggleGpu(ready={self.ready}, machine={self.machine!r})"

    def run(self, task, directory, assignment, report):
        if not self.ready:
            raise KaggleWorkerError("Kaggle GPU is disabled pending qualification.")
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
        payload = {
            "resolution": task["resolution"], "duration": task["duration"], "fps": task["fps"],
            "accent": task["graphic"]["accent"], "assignment": sha256(assignment.encode()).hexdigest(),
        }
        (directory / "payload.json").write_text(json.dumps(payload), encoding="utf-8")
        request = {"slug": "video-os-gpu-" + payload["assignment"][:20], "machine": self.machine}
        (directory / "request.json").write_text(json.dumps(request), encoding="utf-8")
        try:
            run = self._sdk(directory, "submit")
        except KaggleWorkerError:
            # A timeout can follow server acceptance. Reconcile the unique assignment slug before deciding.
            run = self._sdk(directory, "lookup", retry=True)
        ref = run.get("reference")
        if not isinstance(ref, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+/video-os-gpu-[a-f0-9]{20}/[1-9][0-9]*", ref):
            raise KaggleWorkerError("Kaggle did not confirm the private notebook version.")
        (directory / "reference").write_text(ref, encoding="utf-8")
        deadline = monotonic() + self.wait_seconds
        last = ""
        errors = 0
        try:
            while monotonic() < deadline:
                phase = self._sdk(directory, "status", retry=True)["phase"]
                if not report("Kaggle GPU: " + phase, None, {"provider": "Kaggle", "version": ref.rsplit("/", 1)[1]}, event=phase != last):
                    raise KaggleCancelled
                last = phase
                if phase in {"complete", "completed"}:
                    self._sdk(directory, "output", retry=True)
                    return self._verify(directory, payload, ref)
                if phase in {"cancelled", "canceled", "cancel_acknowledged", "error", "failed"}:
                    raise KaggleWorkerError("Kaggle terminated the approved GPU stage with status " + phase + ".")
                if phase not in {"queued", "running", "pending", "starting", "allocated", "cancelling",
                                 "cancel_requested", "new_script"}:
                    errors += 1
                    if errors > 2:
                        raise KaggleWorkerError("Kaggle returned an unknown worker state.")
                sleep(10)
            raise KaggleWorkerError("Kaggle reached its approved queue or execution time limit.")
        finally:
            try:
                self._sdk(directory, "cancel")
            except KaggleWorkerError:
                report("Kaggle notebook cleanup was unconfirmed; the remote run has a hard timeout.", None, {}, event=True)

    def _sdk(self, directory, command, *, retry=False):
        env = {"PATH": os.defpath, "KAGGLE_API_TOKEN": self.token, "KAGGLE_CONFIG_DIR": str(directory),
               "XDG_CACHE_HOME": str(directory), "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(directory)}
        env.update({name: os.environ[name] for name in ("HTTPS_PROXY", "NO_PROXY", "REQUESTS_CA_BUNDLE") if name in os.environ})
        attempts = 3 if retry else 1
        for attempt in range(attempts):
            try:
                output = subprocess.run([sys.executable, "-m", "video_os.core.kaggle_compute", command, str(directory)],
                                        capture_output=True, text=True, env={**env, "PYTHONPATH": os.environ.get("PYTHONPATH", "")},
                                        timeout=42, check=False)
                if output.returncode == 0:
                    return json.loads(output.stdout.splitlines()[-1])
            except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
                pass
            if attempt + 1 < attempts:
                sleep(3 * (attempt + 1))
        raise KaggleWorkerError("The Kaggle " + command + " request could not be verified.")

    @staticmethod
    def _verify(directory, payload, ref):
        output = directory / "output"
        asset, receipt_path = output / "scene.mp4", output / "receipt.json"
        if not asset.is_file() or asset.stat().st_size > 16 * 1024 * 1024 or not receipt_path.is_file():
            raise KaggleWorkerError("Kaggle did not return a bounded scene and receipt.")
        try:
            if receipt_path.stat().st_size > 8192:
                raise ValueError
            receipt = json.loads(receipt_path.read_text())
            media = probe_media(asset)
            expected_dims = tuple(map(int, payload["resolution"].split("x")))
            video = next(s for s in media["streams"] if s["codec_type"] == "video")
            elapsed = float(receipt["seconds"])
            if (receipt["assignment"] != payload["assignment"] or receipt["sha256"] != digest(asset)
                    or receipt["gpu"] is not True or receipt["format"] != "mp4"
                    or not isfinite(elapsed) or not 0 < elapsed <= 420
                    or receipt["frames"] != ceil(payload["duration"] * payload["fps"])
                    or not isinstance(receipt["device"], str) or not receipt["device"].strip()
                    or (video["width"], video["height"]) != expected_dims or video["codec_name"] != "h264"
                    or abs(media["format"]["duration"] - payload["duration"]) > .15):
                raise ValueError
        except (OSError, ValueError, TypeError, KeyError, StopIteration, RuntimeError, ArchiveError):
            raise KaggleWorkerError("Kaggle output failed provenance or media validation.") from None
        return asset, {"sha256": receipt["sha256"], "device": receipt["device"][:80],
                       "target": "kaggle_gpu", "version": ref.rsplit("/", 1)[-1], "seconds": elapsed}


def sdk_command(action, work):
    # Auth only happens in this short-lived client process. Notebook text never receives credentials.
    from kaggle.api.kaggle_api_extended import KaggleApi

    api = KaggleApi()
    api.authenticate()
    request = json.loads((work / "request.json").read_text())
    owner = api.config_values["username"]
    slug = owner + "/" + request["slug"]
    if action == "lookup":
        api.kernels_status(slug + "/1")
        return {"reference": slug + "/1"}
    if action == "submit":
        from video_os.core import cuda_scene

        data = json.loads((work / "payload.json").read_text())
        source = Path(cuda_scene.__file__).read_text() + "\nrun_notebook(" + repr(data) + ")\n"
        (work / "orbit.py").write_text(source)
        metadata = {"id": slug, "title": request["slug"].replace("-", " "), "code_file": "orbit.py",
                    "language": "python", "kernel_type": "script", "is_private": True,
                    "enable_gpu": True, "enable_internet": False, "dataset_sources": [], "model_sources": [],
                    "kernel_sources": [], "competition_sources": []}
        (work / "kernel-metadata.json").write_text(json.dumps(metadata))
        saved = api.kernels_push(str(work), timeout="420", acc=request["machine"])
        if saved.error or not saved.version_number:
            raise KaggleWorkerError("Notebook submission was rejected")
        canonical = (saved.ref or slug).strip().removeprefix("https://www.kaggle.com/code/").rstrip("/")
        if canonical.lower() != slug.lower():
            raise KaggleWorkerError("Unexpected notebook identity")
        return {"reference": f"{canonical}/{saved.version_number}"}
    ref = (work / "reference").read_text().strip()
    if action == "status":
        return {"phase": api.kernels_status(ref).status.name.lower()}
    if action == "output":
        api.kernels_output(ref, str(work / "output"), file_pattern=r"^(scene\.mp4|receipt\.json)$", quiet=True)
        return {}
    if action == "cancel":
        api.kernels_delete(ref.rsplit("/", 1)[0], no_confirm=True)
        return {}
    raise ValueError("Unknown Kaggle operation")


if __name__ == "__main__":
    try:
        print(json.dumps(sdk_command(sys.argv[1], Path(sys.argv[2]))))
    except (Exception, SystemExit):
        # The parent exposes operation status, never credentials, request bodies or SDK traces.
        raise SystemExit(1) from None
