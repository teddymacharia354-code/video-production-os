"""One-job EC2 compute provider for the packaged composition recipe."""

import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
from time import monotonic, sleep
from typing import Callable, Protocol

from botocore.exceptions import ClientError

from video_os.core.archive import Archive, ArchiveError, MEDIA, digest
from video_os.core.hybrid import GENERATED, execute_approved_recipe, intermediate_specs
from video_os.core.ir import SceneIR
from video_os.core.scene_engines import MIME
from video_os.core.preview_render import render_scenes


class ComputeCancelled(Exception):
    pass


class ComputeProvider(Protocol):
    def render(self, plan: dict, output: Path, work: Path, job_id: str, channel_id: str,
               token: str, report: Callable) -> dict: ...


def object_json(s3, bucket, key, data):
    body = json.dumps(data, separators=(",", ":")).encode()
    checksum = base64.b64encode(sha256(body).digest()).decode()
    s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType="application/json", ChecksumSHA256=checksum)


def read_json(s3, bucket, key):
    response = s3.get_object(Bucket=bucket, Key=key)
    with response["Body"] as body:
        if response["ContentLength"] > 1024 * 1024:
            raise ArchiveError("Worker report exceeded its size limit")
        return json.loads(body.read())


class Ec2Compute:
    max_seconds = 900

    def __init__(self, archive: Archive, region: str, ami: str, subnet: str, security_group: str,
                 profile: str, coordinator_id: str, runtime_key: str):
        import boto3
        from botocore.config import Config

        if not archive.bucket or not all((ami, subnet, security_group, profile, coordinator_id, runtime_key)):
            raise ValueError("EC2 rendering requires S3, AMI, subnet, security group, worker profile, coordinator ID and package")
        self.s3 = archive.client
        self.archive = archive
        self.bucket = archive.bucket
        self.ec2 = boto3.client("ec2", region_name=region, config=Config(
            connect_timeout=5, read_timeout=15, retries={"max_attempts": 2}
        ))
        self.region, self.ami, self.subnet, self.sg = region, ami, subnet, security_group
        self.profile, self.coordinator_id, self.runtime_key = profile, coordinator_id, runtime_key
        self.hourly_rate = 0.0272
        self.kaggle = None

    def _owned(self, prefix, token):
        filters = [{"Name": "tag:Project", "Values": ["video-production-os"]},
                   {"Name": "tag:Component", "Values": ["ephemeral-render-worker"]},
                   {"Name": "tag:Assignment", "Values": [token]},
                   {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped"]}]
        reservations = self.ec2.describe_instances(Filters=filters)["Reservations"]
        return [instance for reservation in reservations for instance in reservation["Instances"]
                if instance["InstanceId"] != self.coordinator_id
                and {tag["Key"]: tag["Value"] for tag in instance["Tags"]}.get("Dispatch") == prefix]

    def stop(self, prefix, token):
        ids = [instance["InstanceId"] for instance in self._owned(prefix, token)]
        if ids:
            self.ec2.terminate_instances(InstanceIds=ids)

    def _user_data(self, prefix, runtime_key=None):
        runtime_key = runtime_key or self.runtime_key
        if not re.fullmatch(r"runtime/[a-f0-9]{64}\.tar\.gz", runtime_key):
            raise ValueError("The worker bundle key must contain its SHA-256 digest")
        package_url = self.s3.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": runtime_key}, ExpiresIn=900
        )
        checksum = runtime_key.split("/")[1].split(".")[0]
        commands = [
            "#!/bin/bash", "set -euo pipefail", "exec > >(tee -a /dev/console) 2>&1",
            "shutdown -h +17", "trap 'shutdown -h now' EXIT",
            "install -d -m 0700 -o ec2-user -g ec2-user /opt/video-os-worker",
            "cd /opt/video-os-worker",
            shlex.join(["sudo", "-u", "ec2-user", "curl", "-fsS", "--retry", "3", "--max-time", "180",
                        "-o", "runtime.tar.gz", package_url]),
            f"printf '%s  runtime.tar.gz\n' '{checksum}' | sha256sum --check --status",
            "sudo -u ec2-user tar -xzf runtime.tar.gz",
            "sudo -u ec2-user python/bin/python3.11 -m venv venv",
            "extras=aws; if [ -d scene-assets ]; then extras=aws,scene-render; fi",
            'sudo -u ec2-user venv/bin/pip --disable-pip-version-check --quiet --no-cache-dir install '
            '--no-index --find-links wheels "video-os[$extras]"',
            shlex.join(["sudo", "-u", "ec2-user", "env", "OPENBLAS_NUM_THREADS=1",
                        "TMPDIR=/opt/video-os-worker", "timeout", "780", "venv/bin/python",
                        "-m", "video_os.core.compute", self.bucket, prefix, self.region]),
        ]
        return "\n".join(commands)

    def render(self, plan, output, work, job_id, channel_id, token, report):
        prefix = f"dispatch/{job_id}-{token}"
        engine_files = {}
        if any(task.get("engine_id") == "blender-runtime" for task in (plan.get("hybrid") or {}).get("tasks", {}).values()):
            from video_os.core.blender_scene import WHEEL_KEY, WHEEL_NAME, WHEEL_SHA256

            artifact_key = f"{prefix}/inputs/{WHEEL_NAME}"
            self.s3.copy_object(Bucket=self.bucket, Key=artifact_key,
                                CopySource={"Bucket": self.bucket, "Key": WHEEL_KEY}, ChecksumAlgorithm="SHA256")
            engine_files["blender-runtime"] = {"key": artifact_key, "sha256": WHEEL_SHA256}
        remote_scenes, fallbacks = {}, []
        route = plan.get("remote_route") or {}
        if route.get("stages"):
            from video_os.core.kaggle_compute import KaggleWorkerError, KaggleCancelled
            from video_os.core.scene_engines import ORBIT

            for stage in route["stages"]:
                task = (plan.get("hybrid") or {}).get("tasks", {}).get(stage)
                if not task or task.get("engine_id") != ORBIT:
                    raise ArchiveError("The approved remote route references an unsupported scene.")
                try:
                    if not self.kaggle or not self.kaggle.ready:
                        raise KaggleWorkerError("The approved Kaggle provider is unavailable.")
                    if not report("Submitting a private Kaggle GPU scene", None, {}, event=True):
                        raise ComputeCancelled
                    video, receipt = self.kaggle.run(task, work / f"kaggle-{stage}", f"{prefix}:{stage}", report)
                    key = f"{prefix}/inputs/remote-{stage}.mp4"
                    with video.open("rb") as stream:
                        self.s3.put_object(Bucket=self.bucket, Key=key, Body=stream, ContentType="video/mp4",
                                           ChecksumSHA256=base64.b64encode(bytes.fromhex(receipt["sha256"])).decode())
                    remote_scenes[stage] = {"key": key, "receipt": receipt}
                except KaggleCancelled:
                    raise ComputeCancelled from None
                except KaggleWorkerError as error:
                    if not route.get("cpu_fallback"):
                        raise ArchiveError(str(error)) from None
                    fallbacks.append({"stage": stage, "reason": str(error), "target": "ec2_cpu"})
                    if not report("Kaggle unavailable; continuing with the approved CPU scene fallback.", None, {}, event=True):
                        raise ComputeCancelled
        restored_scenes, restored_narration = {}, None
        previous = plan.get("prior_dispatch_token", "")
        if re.fullmatch(r"[a-f0-9]{32}", previous):
            def restore(filename):
                source = f"dispatch/{job_id}-{previous}/output/{filename}"
                try:
                    attr = self.s3.head_object(Bucket=self.bucket, Key=source, ChecksumMode="ENABLED")
                except ClientError as error:
                    if error.response["Error"]["Code"] in {"NoSuchKey", "404"}:
                        return None
                    raise
                checksum = attr.get("ChecksumSHA256")
                if (attr.get("Metadata", {}).get("plan") != plan["plan_id"] or
                        not checksum or not 0 < attr["ContentLength"] <= 16 * 1024**2):
                    return None
                key = f"{prefix}/inputs/checkpoint-{filename}"
                self.s3.copy_object(Bucket=self.bucket, Key=key, CopySource={"Bucket": self.bucket, "Key": source},
                                    ChecksumAlgorithm="SHA256")
                return {"key": key, "sha256": base64.b64decode(checksum).hex()}

            for stage, task in (plan.get("hybrid") or {}).get("tasks", {}).items():
                if stage in route.get("stages", []):
                    continue
                if cached := restore(f"{stage}.{task['expected_output']}"):
                    restored_scenes[stage] = cached
            if plan.get("kokoro"):
                restored_narration = restore("kokoro-narration.wav")
        assets = {layer["asset"]["uri"] for scene in plan["scene_ir"] for layer in scene["layers"]
                  if not layer["asset"]["uri"].startswith(GENERATED)}
        if plan["narration"]:
            assets.add(plan["narration"])
        assets.update(track["asset_id"] for track in plan.get("soundtracks", []))
        assets.update(task["source_image"] for task in (plan.get("hybrid") or {}).get("tasks", {}).values()
                      if task.get("source_image"))
        items = {}
        for asset_id in sorted(assets):
            asset = self.archive.get(channel_id, asset_id)
            key = f"{prefix}/inputs/{asset.asset_id}{MEDIA[asset.mime]}"
            self.s3.copy_object(Bucket=self.bucket, Key=key, CopySource={"Bucket": self.bucket, "Key": asset.key},
                                ChecksumAlgorithm="SHA256")
            items[asset_id] = {"key": key, "sha256": asset.sha256, "mime": asset.mime}
        object_json(self.s3, self.bucket, f"{prefix}/inputs/assignment.json",
                    {"scene_ir": plan["scene_ir"], "narration": plan["narration"],
                     "soundtracks": plan.get("soundtracks", []), "captions": plan.get("captions") or [],
                     "hybrid": plan.get("hybrid"), "assets": items, "remote_scenes": remote_scenes,
                     "engine_files": engine_files, "kokoro": plan.get("kokoro"), "plan_id": plan["plan_id"],
                     "restored_scenes": restored_scenes, "restored_narration": restored_narration})
        if not report("EC2 inputs staged", None, {}):
            raise ComputeCancelled
        start = monotonic()
        instance_id = None
        try:
            launch = self.ec2.run_instances(
                ImageId=self.ami, MinCount=1, MaxCount=1, InstanceType="t3.small", ClientToken=token,
                IamInstanceProfile={"Name": self.profile},
                NetworkInterfaces=[{"DeviceIndex": 0, "SubnetId": self.subnet, "Groups": [self.sg],
                                    "AssociatePublicIpAddress": True, "DeleteOnTermination": True}],
                MetadataOptions={"HttpEndpoint": "enabled", "HttpTokens": "required", "HttpPutResponseHopLimit": 1},
                CreditSpecification={"CpuCredits": "standard"}, InstanceInitiatedShutdownBehavior="terminate",
                BlockDeviceMappings=[{"DeviceName": "/dev/xvda", "Ebs": {"VolumeSize": 12, "VolumeType": "gp3",
                                                                       "Encrypted": True, "DeleteOnTermination": True}}],
                UserData=self._user_data(prefix, plan.get("runtime_key")),
                TagSpecifications=[{"ResourceType": kind, "Tags": [
                    {"Key": "Project", "Value": "video-production-os"},
                    {"Key": "Component", "Value": "ephemeral-render-worker"},
                    {"Key": "Assignment", "Value": token}, {"Key": "Dispatch", "Value": prefix},
                ]} for kind in ("instance", "volume")],
            )
            instance_id = launch["Instances"][0]["InstanceId"]
            if not report("Temporary worker launched", instance_id, {}):
                raise ComputeCancelled
            last_phase = None
            while monotonic() - start < self.max_seconds:
                try:
                    result = read_json(self.s3, self.bucket, f"{prefix}/output/state.json")
                except ClientError as error:
                    if error.response["Error"]["Code"] not in {"NoSuchKey", "404"}:
                        raise
                    result = {"phase": "booting"}
                state = result.get("phase", "booting")
                stage = result.get("stage")
                phase_key = (state, stage)
                info = result.get("resources", {})
                if "completed_stages" in result:
                    info = {**info, "completed_stages": result["completed_stages"], "total_stages": result["total_stages"]}
                if not report("EC2 worker: " + state + (" · " + stage if stage else ""), instance_id, info,
                              event=phase_key != last_phase):
                    raise ComputeCancelled
                last_phase = phase_key
                if state == "finished":
                    attrs = self.s3.head_object(Bucket=self.bucket, Key=f"{prefix}/output/video.mp4", ChecksumMode="ENABLED")
                    if attrs["ContentLength"] > 64 * 1024 * 1024:
                        raise ArchiveError("Worker output exceeds configured size limit")
                    self.s3.download_file(self.bucket, f"{prefix}/output/video.mp4", str(output))
                    checksum = base64.b64encode(bytes.fromhex(digest(output))).decode()
                    if checksum != attrs.get("ChecksumSHA256") or digest(output) != result["sha256"]:
                        raise ArchiveError("Worker output checksum mismatch")
                    data = result["report"]
                    verified = []
                    allowed = intermediate_specs(plan.get("hybrid"))
                    received = result.get("intermediates", [])
                    if plan.get("kokoro"):
                        allowed["kokoro-narration.wav"] = "audio/wav"
                    if {item["name"] for item in received} != set(allowed) or len(received) != len(allowed):
                        raise ArchiveError("Worker intermediates do not match the approved recipe.")
                    for item in received:
                        name = item["name"]
                        key = f"{prefix}/output/{name}"
                        meta = self.s3.head_object(Bucket=self.bucket, Key=key, ChecksumMode="ENABLED")
                        if meta["ContentLength"] > 16 * 1024 * 1024 or meta["ContentType"] != allowed[name]:
                            raise ArchiveError("A worker intermediate exceeds its size limit.")
                        path = work / name
                        self.s3.download_file(self.bucket, key, str(path))
                        sha = digest(path)
                        if sha != item["sha256"] or base64.b64encode(bytes.fromhex(sha)).decode() != meta.get("ChecksumSHA256"):
                            raise ArchiveError("Worker intermediate checksum mismatch.")
                        verified.append({"name": name, "path": path, "mime": allowed[name]})
                    data["downloaded_intermediates"] = verified
                    data["cloud_instance_id"] = instance_id
                    data["worker_wall_seconds"] = monotonic() - start
                    data["compute_fallbacks"] = fallbacks
                    return data
                if state == "failed":
                    diagnostic = result.get("diagnostic", "")
                    if not re.fullmatch(r"[a-zA-Z0-9_.: /-]{1,220}", diagnostic):
                        diagnostic = ""
                    raise ArchiveError("Worker reported a render failure" + (f" ({diagnostic})" if diagnostic else ""))
                if monotonic() - start > 35:
                    visible = self.ec2.describe_instances(InstanceIds=[instance_id])["Reservations"]
                    instances = [item for reservation in visible for item in reservation["Instances"]]
                    if instances and instances[0]["State"]["Name"] in {"stopped", "terminated", "shutting-down"}:
                        try:
                            final_report = read_json(self.s3, self.bucket, f"{prefix}/output/state.json")
                        except ClientError as error:
                            if error.response["Error"]["Code"] not in {"NoSuchKey", "404"}:
                                raise
                            final_report = {}
                        if final_report.get("phase") == "finished":
                            continue
                        raise ArchiveError("Worker stopped before publishing its output")
                sleep(5)
            raise TimeoutError("Temporary worker exceeded its 15-minute lease")
        finally:
            self.stop(prefix, token)

    def reap(self):
        """Clean up stale tagged workers if the queue process restarted after dispatch."""
        filters = [{"Name": "tag:Project", "Values": ["video-production-os"]},
                   {"Name": "tag:Component", "Values": ["ephemeral-render-worker"]},
                   {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped"]}]
        pages = self.ec2.get_paginator("describe_instances").paginate(Filters=filters)
        now = datetime.now(timezone.utc)
        for page in pages:
            for reservation in page["Reservations"]:
                for worker in reservation["Instances"]:
                    tags = {tag["Key"]: tag["Value"] for tag in worker["Tags"]}
                    dispatch, assignment = tags.get("Dispatch", ""), tags.get("Assignment", "")
                    if worker["InstanceId"] != self.coordinator_id and dispatch.startswith("dispatch/") and assignment and (
                        now - worker["LaunchTime"]
                    ).total_seconds() > self.max_seconds + 90:
                        self.stop(dispatch, assignment)


def run_assignment(bucket: str, prefix: str, region: str):
    from shutil import disk_usage
    from tempfile import TemporaryDirectory
    from threading import Event, Lock, Thread
    from traceback import extract_tb

    import boto3
    from botocore.config import Config

    s3 = boto3.client("s3", region_name=region, config=Config(
        connect_timeout=5, read_timeout=15, retries={"max_attempts": 2},
    ))
    state_lock = Lock()
    done = Event()
    state = {"phase": "staging"}

    def publish():
        mem = {key: int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines()
               if (key := line.partition(":")[0]) in {"MemTotal", "MemAvailable"}}
        object_json(s3, bucket, f"{prefix}/output/state.json", {
            **state, "resources": {"cpu_load": os.getloadavg(), "memory_kib": mem,
                                   "disk_free_bytes": disk_usage(os.environ.get("TMPDIR", "/tmp")).free},
        })

    def signal(phase, **extra):
        with state_lock:
            state.clear()
            state.update(phase=phase, **extra)
            publish()

    def heartbeat():
        while not done.wait(20):
            with state_lock:
                if state["phase"] not in {"finished", "failed"}:
                    try:
                        publish()
                    except (OSError, ClientError):
                        continue

    Thread(target=heartbeat, daemon=True).start()

    try:
        signal("staging")
        assignment = read_json(s3, bucket, f"{prefix}/inputs/assignment.json")
        with TemporaryDirectory() as temp:
            work = Path(temp)
            paths = {}
            for asset_id, asset in assignment["assets"].items():
                name = Path(asset["key"]).name
                dest = work / name
                s3.download_file(bucket, asset["key"], str(dest))
                if digest(dest) != asset["sha256"]:
                    raise ArchiveError("Worker input checksum mismatch")
                paths[asset_id] = dest
            for stage, item in assignment.get("remote_scenes", {}).items():
                expected = f"{prefix}/inputs/remote-{stage}.mp4"
                if item["key"] != expected or stage not in assignment["hybrid"]["tasks"]:
                    raise ArchiveError("Remote scene does not belong to the approved job.")
                dest = work / f"remote-{stage}.mp4"
                s3.download_file(bucket, expected, str(dest))
                if digest(dest) != item["receipt"]["sha256"]:
                    raise ArchiveError("The staged remote scene checksum did not match.")
                item["path"] = dest
            for task in (assignment.get("hybrid") or {}).get("tasks", {}).values():
                if task.get("source_image"):
                    task["source_image_path"] = str(paths[task["source_image"]])
            for stage, item in assignment.get("restored_scenes", {}).items():
                task = assignment["hybrid"]["tasks"][stage]
                name = f"checkpoint-{stage}.{task['expected_output']}"
                if item["key"] != f"{prefix}/inputs/{name}":
                    raise ArchiveError("Cached scene does not belong to the approved job.")
                cached = work / name
                s3.download_file(bucket, item["key"], str(cached))
                if digest(cached) != item["sha256"]:
                    raise ArchiveError("Cached scene failed checksum verification.")
                item["path"] = cached
            if blender := assignment.get("engine_files", {}).get("blender-runtime"):
                from video_os.core.blender_scene import WHEEL_NAME, WHEEL_SHA256

                expected = f"{prefix}/inputs/{WHEEL_NAME}"
                if blender["key"] != expected or blender["sha256"] != WHEEL_SHA256:
                    raise ArchiveError("Blender runtime identity did not match the approved binding.")
                dest = work / WHEEL_NAME
                s3.download_file(bucket, expected, str(dest))
                for task in assignment["hybrid"]["tasks"].values():
                    if task.get("engine_id") == "blender-runtime":
                        task["runtime_wheel"] = str(dest)
            scenes = [SceneIR.model_validate(doc) for doc in assignment["scene_ir"]]
            for scene in scenes:
                for layer in scene.layers:
                    if not layer.asset.uri.startswith(GENERATED):
                        layer.asset.uri = str(paths[layer.asset.uri])
            signal("rendering")
            output = work / "render.mp4"
            tracks = [(track, paths[track["asset_id"]]) for track in assignment.get("soundtracks", [])]
            stage_lock = Lock()
            completed_stages = set()
            total = len(((assignment.get("hybrid") or {}).get("recipe") or {}).get("stages", []))

            def on_progress(stage, status):
                with stage_lock:
                    if status in {"completed", "skipped"}:
                        completed_stages.add(stage)
                    signal("rendering", stage=f"{stage} {status}", completed_stages=len(completed_stages), total_stages=total)

            checkpoints = set()

            def save_checkpoint(filename, path, mime):
                if not assignment.get("plan_id") or path.stat().st_size > 16 * 1024**2:
                    return
                checksum = base64.b64encode(bytes.fromhex(digest(path))).decode()
                with path.open("rb") as body:
                    s3.put_object(Bucket=bucket, Key=f"{prefix}/output/{filename}", Body=body,
                                  ContentType=mime, Metadata={"plan": assignment["plan_id"]},
                                  ChecksumSHA256=checksum)
                checkpoints.add(filename)

            narration = paths.get(assignment["narration"])
            cached_voice = assignment.get("restored_narration")
            if voice := assignment.get("kokoro"):
                from video_os.core.kokoro_voice import render_on_worker

                filename = "kokoro-narration.wav"
                if cached_voice:
                    key = f"{prefix}/inputs/checkpoint-{filename}"
                    if cached_voice["key"] != key:
                        raise ArchiveError("Cached narration does not belong to the approved job.")
                    narration = work / filename
                    s3.download_file(bucket, key, str(narration))
                    if digest(narration) != cached_voice["sha256"]:
                        raise ArchiveError("Cached narration failed checksum verification.")
                else:
                    signal("synthesizing", stage="Kokoro CPU narration")
                    narration = render_on_worker(voice, work)
                save_checkpoint(filename, narration, "audio/wav")

            report, generated = execute_approved_recipe(assignment, scenes, output, work, narration, tracks,
                                                         on_progress, lambda stage, path, fmt: save_checkpoint(
                                                             f"{stage}.{fmt}", path, MIME[fmt]))
            if voice:
                generated.append({"path": narration, "sha256": digest(narration), "mime": "audio/wav", "name": "kokoro-narration.wav"})
                report["voice_provenance"] = {key: voice[key] for key in ("model_sha256", "voice_bank_sha256", "speed")}
                report["voice_provenance"]["voices"] = sorted({line["voice"] for line in voice["lines"]})
                report["voice_provenance"]["reused_checkpoint"] = bool(cached_voice)
            report.pop("output", None)
            signal("uploading")
            intermediates = []
            for artifact in generated:
                if artifact["name"] not in checkpoints:
                    with artifact["path"].open("rb") as body:
                        s3.put_object(Bucket=bucket, Key=f"{prefix}/output/{artifact['name']}", Body=body,
                                      ContentType=artifact["mime"],
                                      ChecksumSHA256=base64.b64encode(bytes.fromhex(artifact["sha256"])).decode())
                intermediates.append({"name": artifact["name"], "sha256": artifact["sha256"]})
            checksum = digest(output)
            with output.open("rb") as body:
                s3.put_object(Bucket=bucket, Key=f"{prefix}/output/video.mp4", Body=body, ContentType="video/mp4",
                              ChecksumSHA256=base64.b64encode(bytes.fromhex(checksum)).decode())
            signal("finished", report=report, sha256=checksum, intermediates=intermediates)
    except Exception as error:
        frames = [f"{Path(frame.filename).stem}.{frame.name}:{frame.lineno}"
                  for frame in extract_tb(error.__traceback__) if "/video_os/" in frame.filename]
        signal("failed", diagnostic=f"{type(error).__name__}: " + " / ".join(frames[-3:]))
        raise
    finally:
        done.set()


if __name__ == "__main__":
    import sys
    run_assignment(*sys.argv[1:])
