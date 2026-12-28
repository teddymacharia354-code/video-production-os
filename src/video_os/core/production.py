"""Production Director and durable worker for the packaged FFmpeg recipe."""

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import monotonic
from statistics import median
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from video_os.core.archive import Archive, ArchiveError, MEDIA
from video_os.core.audio import timeline_length
from video_os.core.hybrid import GENERATED, execute_approved_recipe
from video_os.core.scene_art import SceneGraphic
from video_os.core.speech import SpeechError, STANDARD_USD_PER_CHARACTER, VoiceLine
from video_os.core.recipes import RecipeError
from video_os.core.ir import AssetRef, CameraInstruction, EffectKeyframe, Layer, LayerPosition, SceneIR, Transition, camera_for_purpose
from video_os.core.preview_render import PreviewRenderError, render_scenes
from video_os.core.quality import sample_export
from video_os.core.creative_review import sampled_observations
from video_os.db import ApprovalRow, ChannelRow, CostRow, CreativeReviewRow, ProductionFeedbackRow, JobEventRow, JobRow, PlanRow, QARow, ResultRow, WorkerRow


class ProductionError(Exception):
    pass


class ProjectMissing(ProductionError):
    pass


class VisualInput(BaseModel):
    asset_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    position: LayerPosition = Field(default_factory=LayerPosition)
    keyframes: list[EffectKeyframe] = Field(default_factory=list, max_length=16)
    start_seconds: float = Field(default=0, ge=0, le=30)
    duration_seconds: float | None = Field(default=None, ge=0.1, le=30)


class SceneInput(BaseModel):
    beat: str = Field(min_length=1, max_length=1200)
    seconds: float = Field(ge=0.5, le=30)
    purpose: Literal["establishing", "character_reaction", "object_focus", "explanation", "emotional", "tension"] = "explanation"
    assets: list[VisualInput] = Field(default_factory=list, max_length=5)
    graphic: SceneGraphic | None = None
    capability_hints: list[Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_]{1,63}$")]] = Field(
        default_factory=list, max_length=10)
    locked_engine: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{1,63}$")
    suggested_engines: list[Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,63}$")]] = Field(default_factory=list, max_length=3)
    direction: str = Field(default="", max_length=400)
    character_id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    camera: CameraInstruction | None = None
    transition: Transition = Field(default_factory=Transition)


class SoundtrackInput(BaseModel):
    asset_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    role: Literal["music", "instrumental", "vocals", "sfx"]
    volume: float = Field(default=0.3, ge=0, le=1)
    offset_seconds: float = Field(default=0, ge=0, lt=300)
    ducking: bool = True


class CaptionCue(BaseModel):
    start_seconds: float = Field(ge=0, lt=300)
    end_seconds: float = Field(gt=0, le=300)
    text: str = Field(min_length=1, max_length=250)


class MusicTiming(BaseModel):
    asset_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    accents: list[Annotated[float, Field(ge=0, le=300)]] = Field(min_length=1, max_length=300)


class ProjectInput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    brief: str = Field(min_length=3, max_length=8000)
    script: str = Field(default="", max_length=15000)
    research_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    idempotency_key: str = Field(default_factory=lambda: uuid4().hex, pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    scenes: list[SceneInput] = Field(min_length=1, max_length=30)
    strategy_index: int = Field(default=0, ge=0, le=2)
    voice_lines: list[VoiceLine] = Field(default_factory=list, max_length=24)
    narration: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    captions: list[CaptionCue] = Field(default_factory=list, max_length=80)
    soundtracks: list[SoundtrackInput] = Field(default_factory=list, max_length=6)
    music_timing: MusicTiming | None = None
    compute: Literal["auto", "bounded_cpu", "ec2_cpu", "kaggle_gpu"] = "auto"
    gpu_cpu_fallback: bool = True
    orientation: Literal["channel", "landscape", "portrait"] = "channel"


ACTIVE = ("RUNNING", "UPLOADING", "VERIFYING", "QA")
TERMINAL = ("COMPLETED", "CANCELLED")
RECIPE = "packaged-ffmpeg-edit"
MAX_ATTEMPTS = 3


class ProductionDirector:
    def __init__(self, sessions, archive: Archive, work_dir: Path, compute=None):
        self.sessions = sessions
        self.archive = archive
        self.work_dir = work_dir
        self.compute = compute
        self.next_reap = 0.0
        self.hybrid = None
        self.speech = None
        self.kokoro_verified = False
        self.secure = False

    def submit(self, channel, request: ProjectInput, actor: str) -> dict:
        from video_os.db import NicheRow

        key = f"{channel.channel_id}:{request.idempotency_key}"
        job_id, plan_id = uuid4().hex, uuid4().hex
        payload = request.model_dump(mode="json")
        with self.sessions() as session:
            old = session.scalar(select(JobRow).where(JobRow.idempotency_key == key))
            if old:
                if ProjectInput.model_validate(old.payload["request"]).model_dump(mode="json") != payload:
                    raise ProductionError("This request key is already used for a different project.")
                return self._view(session, old, detail=True)
            if request.research_id and session.get(NicheRow, request.research_id) is None:
                raise ProductionError("The selected niche assessment could not be found.")

        if "packaged-ffmpeg" in channel.disallowed_engines or (
            channel.approved_engines is not None and "packaged-ffmpeg" not in channel.approved_engines
        ):
            raise ProductionError("This channel does not approve the packaged FFmpeg recipe.")
        gpu_requested = request.compute == "kaggle_gpu"
        kaggle = getattr(self.compute, "kaggle", None)
        if gpu_requested and not (kaggle and kaggle.ready):
            raise ProductionError("Kaggle GPU is unavailable or has not passed production qualification.")
        if request.compute == "auto":
            target = "ec2_cpu" if self.compute else "bounded_cpu"
        else:
            target = "ec2_cpu" if gpu_requested else request.compute
        if target == "ec2_cpu" and not self.compute:
            raise ProductionError("EC2 workers are not configured.")
        compute_cap = round(self.compute.hourly_rate * (self.compute.max_seconds + 120) / 3600, 4) if target == "ec2_cpu" else 0
        profile = channel.narration_voice_profile
        kokoro = bool(request.voice_lines and profile.provider == "kokoro")
        if kokoro and (target != "ec2_cpu" or not self.kokoro_verified or not .7 <= profile.speed <= 1.3 or profile.pitch):
            raise ProductionError("Kokoro requires a qualified temporary CPU worker, speed 0.7–1.3 and default pitch.")
        voice_cost = 0 if kokoro else round(sum(len(line.text) for line in request.voice_lines) * STANDARD_USD_PER_CHARACTER, 6)
        if channel.budget_per_video_usd < compute_cap + voice_cost:
            raise ProductionError("The estimated render and speech cost exceeds the channel video budget.")
        scene_ir = self._plan(channel, request, job_id, target)
        if self.secure and target == "bounded_cpu" and (timeline_length(scene_ir) > 8 or scene_ir[0].fps > 12 or
                len(scene_ir) > 3 or any(len(s.layers) != 1 or s.layers[0].kind != "image" for s in scene_ir)):
            raise ProductionError("This production needs a temporary CPU worker under coordinator resource limits.")
        if any(scene.graphic or scene.locked_engine or scene.capability_hints for scene in request.scenes) and not self.hybrid:
            raise ProductionError("The scene artwork engine is not enabled in this deployment.")
        for scene in request.scenes:
            if scene.character_id and scene.character_id not in channel.character_profiles:
                raise ProductionError("The requested character profile is unavailable in this channel.")
            if scene.graphic and scene.graphic.source_image:
                if target != "ec2_cpu" or not self.archive.get(channel.channel_id, scene.graphic.source_image).mime.startswith("image/"):
                    raise ProductionError("Scene illustrations require an archived image and temporary CPU compute.")
        with self.sessions() as session:
            feedback_by_job = {}
            for row in session.scalars(select(ProductionFeedbackRow)
                       .where(ProductionFeedbackRow.channel_id == channel.channel_id)
                       .order_by(ProductionFeedbackRow.id.desc()).limit(50)):
                feedback_by_job.setdefault(row.job_id, row.payload)
            reviews = session.execute(select(CreativeReviewRow, PlanRow).join(JobRow, JobRow.id == CreativeReviewRow.job_id)
                                      .join(PlanRow, PlanRow.plan_id == JobRow.plan_id)
                                      .where(JobRow.channel_id == channel.channel_id, JobRow.status == "COMPLETED")
                                      .order_by(CreativeReviewRow.id.desc()).limit(30))
            for review, previous_plan in reviews:
                observation = review.payload
                recommendation = observation.get("recommendation")
                if observation.get("reviewer") != "human" or observation.get("observed") == "contact_sheet" or recommendation not in {"ready_for_operator", "revise"}:
                    continue
                selected = (previous_plan.payload.get("hybrid") or {}).get("strategy", {}).get("scenes", [])
                feedback_by_job.setdefault(review.job_id, {"methods": [scene["method"] for scene in selected],
                                                           "rating": 4 if recommendation == "ready_for_operator" else 2})
            feedback = list(feedback_by_job.values())
            prior = list(session.execute(select(ResultRow, JobRow.execution_target).join(JobRow, JobRow.id == ResultRow.job_id)
                         .where(ResultRow.channel_id == channel.channel_id, JobRow.execution_target == target)
                         .order_by(ResultRow.id.desc()).limit(30)))
        try:
            hybrid = self.hybrid.design(channel, request, scene_ir, feedback, target=target) if self.hybrid else None
        except RecipeError as error:
            raise ProductionError(str(error)) from None
        plan = {
            "plan_id": plan_id, "recipe": RECIPE, "engine": "FFmpeg with H.264 and AAC",
            "selection_reason": "Packaged renderer for channel-owned image layers and optional external narration.",
            "channel_identity": channel.model_dump(mode="json"), "brief": request.brief, "script": request.script,
            "research_id": request.research_id, "scene_ir": [scene.model_dump(mode="json") for scene in scene_ir],
            "narration": request.narration,
            "soundtracks": [{**track.model_dump(), "arrangement_role": track.role,
                             "role": "music" if track.role == "instrumental" else track.role}
                            for track in request.soundtracks],
            "captions": [cue.model_dump() for cue in request.captions],
            "voice_lines": [{**line.model_dump(), "voice": line.voice or channel.narration_voice_profile.voice_id}
                            for line in request.voice_lines],
            "resources": {"cpu_threads": 1, "resolution": scene_ir[0].resolution, "target": target,
                          "fps": scene_ir[0].fps, "timeout_per_process_seconds": 180, "gpu": False},
            "cost": {"incremental_compute_usd": compute_cap, "basis": "EC2 timeout at configured rate" if compute_cap else "existing host",
                     "storage_and_transfer_usd": None, "polly_estimated_usd": voice_cost},
            "stages": [
                {"id": "stage-inputs", "needs": []},
                {"id": "stage-compose", "needs": ["stage-inputs"]},
                {"id": "stage-qa", "needs": ["stage-compose"]},
                {"id": "stage-archive", "needs": ["stage-qa"]},
            ],
        }
        if request.music_timing:
            cue_track = next((track for track in request.soundtracks if track.asset_id == request.music_timing.asset_id
                              and track.role in {"music", "instrumental"}), None)
            if not cue_track or request.music_timing.accents != sorted(set(request.music_timing.accents)):
                raise ProductionError("Music timing needs an approved soundtrack and ascending distinct cues.")
            music = self.archive.get(channel.channel_id, cue_track.asset_id)
            ends, elapsed = [], 0.
            for i, scene in enumerate(scene_ir):
                if i:
                    overlap = scene.transition.duration_seconds if scene.transition and scene.transition.type != "cut" else 0
                    elapsed -= max(1, round(overlap * scene.fps)) / scene.fps if overlap else 0
                    ends.append(elapsed)
                elapsed += round(scene.duration_seconds * scene.fps) / scene.fps
            cues = [t + cue_track.offset_seconds for t in request.music_timing.accents]
            plan["music_sync"] = {"source_sha256": music.sha256, "cue_provenance": "operator-supplied or analysis-derived accents",
                                  "cuts": [{"at": round(t, 3), "nearest_accent_delta": round(min(abs(t-cue) for cue in cues), 3)} for t in ends]}
        if kokoro:
            from video_os.core.kokoro_voice import MODEL_SHA256, BANK_SHA256

            plan["kokoro"] = {"model_sha256": MODEL_SHA256, "voice_bank_sha256": BANK_SHA256, "speed": profile.speed,
                              "pronunciations": channel.pronunciation_rules, "lines": plan["voice_lines"]}
        if request.voice_lines:
            plan["stages"].insert(1, {"id": "stage-speech", "needs": ["stage-inputs"],
                                      "engine": "kokoro-onnx-cpu" if kokoro else "amazon-polly-standard", "output": "wav"})
            plan["stages"][2]["needs"] = ["stage-speech"]

        if hybrid:
            from video_os.core.scene_engines import ORBIT

            gpu_stages = [stage for stage, task in hybrid["tasks"].items() if task["engine_id"] == ORBIT]
            if gpu_requested and not gpu_stages:
                raise ProductionError("The approved plan has no compatible CUDA scene. CPU scenes use EC2 CPU.")
            if gpu_requested:
                plan["remote_route"] = {"provider": "kaggle_gpu", "stages": gpu_stages[:1],
                                        "cpu_fallback": request.gpu_cpu_fallback}
                plan["resources"]["gpu"] = True
            branches = [{"id": stage["stage_id"], "needs": ["stage-inputs", *stage["wait_for"]],
                         "engine": stage["engine_id"], "scene_id": task["scene_id"], "output": task["expected_output"],
                         "target": "kaggle_gpu" if stage["stage_id"] in plan.get("remote_route", {}).get("stages", []) else target}
                        for stage in hybrid["recipe"]["stages"]
                        if (task := hybrid["tasks"].get(stage["stage_id"]))]
            composition = next(stage for stage in plan["stages"] if stage["id"] == "stage-compose")
            composition["needs"] += [branch["id"] for branch in branches]
            plan["stages"][1:1] = branches
            matching = [row for row, _ in prior if row.recipe == hybrid["recipe"]["recipe_id"]]
            size = timeline_length(scene_ir)
            times = [row.payload["worker_seconds"] for row in matching if row.success and row.payload.get("worker_seconds")
                     and size * .5 <= (row.payload.get("qa") or {}).get("duration_seconds", 0) <= size * 2]
            plan["evidence"] = {"successful_attempts": sum(row.success for row in matching),
                                "failed_attempts": sum(not row.success for row in matching),
                                "comparable_runtime_samples": len(times),
                                "median_observed_worker_seconds": round(median(times), 2) if times else None,
                                "scope": "Same channel, packaged recipe and compute target; comparable runtimes use half to twice the requested duration."}
            plan.update(hybrid=hybrid, recipe=hybrid["recipe"]["recipe_id"],
                        runtime_key=self.compute.runtime_key if target == "ec2_cpu" else None,
                        engine=", ".join(hybrid["engine_manifests"]),
                        selection_reason="Compared scene methods using the approved catalogue, story purposes and channel feedback.")
        job = JobRow(id=job_id, channel_id=channel.channel_id, title=request.title, plan_id=plan_id,
                     status="AWAITING_APPROVAL", execution_target=target, idempotency_key=key,
                     payload={"request": payload})
        try:
            with self.sessions.begin() as session:
                session.add_all((job, PlanRow(plan_id=plan_id, job_id=job_id, channel_id=channel.channel_id, payload=plan)))
                session.flush()
                self._event(session, job, None, "Plan prepared", {"actor": actor, "plan_id": plan_id})
        except IntegrityError:
            with self.sessions() as session:
                old = session.scalar(select(JobRow).where(JobRow.idempotency_key == key))
                if old is None or ProjectInput.model_validate(old.payload["request"]).model_dump(mode="json") != payload:
                    raise ProductionError("A different request already uses this project key.") from None
                job_id = old.id
        return self.get(channel.channel_id, job_id)

    def _plan(self, channel, request: ProjectInput, job_id: str, target: str) -> list[SceneIR]:
        cap = 300 if target == "ec2_cpu" else 60
        if sum(scene.seconds for scene in request.scenes) > cap:
            raise ProductionError(f"This compute target supports up to {cap} seconds per project.")
        if channel.qa_requirements.require_audio and not (request.narration or request.soundtracks or request.voice_lines):
            raise ProductionError("This channel requires an audio track. Select a narration asset.")
        if request.narration and not self.archive.get(channel.channel_id, request.narration).mime.startswith("audio/"):
            raise ProductionError("Narration must be WAV or MP3.")
        for track in request.soundtracks:
            if not self.archive.get(channel.channel_id, track.asset_id).mime.startswith("audio/"):
                raise ProductionError("Soundtrack assets must be WAV or MP3.")
        portrait = request.orientation == "portrait" or (
            request.orientation == "channel" and channel.default_output.aspect_ratio == "9:16"
        )
        aspect = "9:16" if portrait else "16:9"
        if target == "bounded_cpu":
            res = "360x640" if portrait else "640x360"
        else:
            requested = channel.default_output.resolution
            if not re.fullmatch(r"[0-9]{2,4}x[0-9]{2,4}", requested):
                raise ProductionError("Channel output resolution must use width x height, such as 1280x720.")
            large, small = sorted(map(int, requested.split("x")), reverse=True)
            if not 640 <= large <= 1920 or not 360 <= small <= 1080 or large % 2 or small % 2:
                raise ProductionError("Temporary CPU output must use even dimensions between 640×360 and 1920×1080.")
            if large * 9 != small * 16:
                raise ProductionError("This recipe exports 16:9 or 9:16 video.")
            res = f"{small}x{large}" if portrait else f"{large}x{small}"
        if channel.qa_requirements.aspect_ratio and channel.qa_requirements.aspect_ratio != aspect:
            raise ProductionError("The output orientation conflicts with channel QA requirements.")
        if channel.qa_requirements.video_codec not in (None, "h264", "libx264"):
            raise ProductionError("The channel requests a codec this recipe cannot export.")
        fps = min(30, max(12, channel.default_output.fps))
        if channel.qa_requirements.expected_fps not in (None, fps):
            raise ProductionError("The output frame rate conflicts with channel QA requirements.")
        scenes = []
        for index, scene in enumerate(request.scenes):
            layers = []
            scene_id = f"scene-{index + 1}"
            if not scene.assets and not scene.graphic:
                raise ProductionError("Each scene needs uploaded media or instructions for a generated graphic.")
            if scene.graphic:
                layers.append(Layer(layer_id="generated-art", kind="image", duration_seconds=scene.seconds,
                                    asset=AssetRef(uri=GENERATED + scene_id, source_engine_id="packaged-pillow-art",
                                                   mime_type="image/png")))
            for order, image in enumerate(scene.assets, start=len(layers)):
                asset = self.archive.get(channel.channel_id, image.asset_id)
                if not (asset.mime.startswith("image/") or asset.mime == "video/mp4"):
                    raise ProductionError("Visual layers must be images or MP4 clips.")
                if target == "bounded_cpu" and (asset.mime == "video/mp4" or image.keyframes):
                    raise ProductionError("Use temporary EC2 compute for animated or video layers.")
                duration = image.duration_seconds or scene.seconds - image.start_seconds
                if duration <= 0 or image.start_seconds + duration > scene.seconds + 0.01 or image.position.scale > 3:
                    raise ProductionError("The layer must fit the scene timeline and use a scale up to 3×.")
                for key in image.keyframes:
                    minimum, maximum = (0.01, 3) if key.property == "scale" else (0, 1)
                    if key.time_seconds > duration or not minimum <= key.value <= maximum:
                        raise ProductionError("A layer keyframe is outside the layer or its supported value range.")
                layers.append(Layer(
                    layer_id=f"layer-{order}", kind="video" if asset.mime == "video/mp4" else "image", order=order,
                    duration_seconds=duration, start_seconds=image.start_seconds, keyframes=image.keyframes,
                    asset=AssetRef(uri=image.asset_id, checksum_sha256=asset.sha256, mime_type=asset.mime),
                    position=image.position,
                ))
            purpose = {"object_focus": "detail_hold", "emotional": "emotional_beat", "tension": "suspense"}.get(
                scene.purpose, scene.purpose
            )
            camera = scene.camera or camera_for_purpose(purpose, scene.seconds)
            if len(camera.keyframes) > 16 or camera.keyframes[-1].time_seconds > scene.seconds:
                raise ProductionError("Camera needs at most 16 keyframes within the scene duration.")
            if index and scene.transition.type != "cut" and not 0.05 <= scene.transition.duration_seconds <= min(
                scene.seconds * 0.45, request.scenes[index - 1].seconds * 0.45
            ):
                raise ProductionError("Transition duration exceeds the supported overlap.")
            scenes.append(SceneIR(
                video_id=job_id, scene_id=f"scene-{index + 1}", title=scene.beat,
                fps=fps, resolution=res, aspect_ratio=aspect, duration_seconds=scene.seconds,
                layers=layers, camera=camera, transition=scene.transition,
                provenance={"engine_id": "packaged-ffmpeg", "stage_id": "stage-compose", "notes": [scene.purpose]},
                output_requirements={"resolution": res, "aspect_ratio": aspect, "fps": fps, "video_codec": "h264"},
            ))
        duration = timeline_length(scenes)
        if any(track.offset_seconds >= duration for track in request.soundtracks):
            raise ProductionError("Audio offsets must be within the edited timeline.")
        if request.voice_lines:
            if request.narration:
                raise ProductionError("Choose either the supplied narration or timed synthesis for this plan.")
            if channel.narration_voice_profile.provider == "kokoro":
                from video_os.core.kokoro_voice import VOICES

                voices = set(VOICES)
            elif self.speech is None:
                raise ProductionError("Timed synthesis requires an enabled speech provider.")
            else:
                voices = {voice["id"] for voice in self.speech.voices()}
            end = 0.0
            for line in request.voice_lines:
                if not end <= line.start_seconds < line.end_seconds <= duration:
                    raise ProductionError("Voice lines must be ordered, non-overlapping and within the edited timeline.")
                if (line.voice or channel.narration_voice_profile.voice_id) not in voices:
                    raise ProductionError("Choose a supported standard voice for each line or set the channel voice.")
                end = line.end_seconds
        previous_end = 0.0
        for cue in request.captions:
            if not previous_end <= cue.start_seconds < cue.end_seconds <= duration:
                raise ProductionError("Caption cues must be ordered, non-overlapping and within the edited timeline.")
            previous_end = cue.end_seconds
        return scenes

    @staticmethod
    def _event(session, job, previous, message, data=None):
        session.add(JobEventRow(job_id=job.id, from_status=previous, to_status=job.status,
                                message=message, data=data or {}))

    def _view(self, session, job, detail=False):
        value = {field: getattr(job, field) for field in (
            "id", "channel_id", "title", "status", "plan_id", "progress", "error", "attempt", "created_at",
        )}
        if detail:
            plan = session.get(PlanRow, job.plan_id)
            value["plan"] = plan.payload if plan else None
            value["request"] = job.payload.get("request")
            value["approved"] = bool(plan and plan.approved)
            value["events"] = [{"status": e.to_status, "message": e.message, "at": e.ts, "data": e.data}
                               for e in session.scalars(select(JobEventRow).where(JobEventRow.job_id == job.id)
                                                       .order_by(JobEventRow.id))]
            value["result"] = job.payload.get("result")
        return value

    def list(self, channel_id: str):
        with self.sessions() as session:
            return [self._view(session, job) for job in session.scalars(
                select(JobRow).where(JobRow.channel_id == channel_id).order_by(JobRow.created_at.desc()).limit(200)
            )]

    def get(self, channel_id: str, job_id: str):
        with self.sessions() as session:
            job = session.get(JobRow, job_id)
            if job is None or job.channel_id != channel_id:
                raise ProjectMissing("Project was not found in this channel.")
            return self._view(session, job, detail=True)

    def control(self, channel_id: str, job_id: str, action: str, actor: str, plan_id: str | None = None):
        with self.sessions.begin() as session:
            job = session.get(JobRow, job_id, with_for_update=True)
            if job is None or job.channel_id != channel_id:
                raise ProjectMissing("Project was not found in this channel.")
            old = job.status
            plan = session.get(PlanRow, job.plan_id)
            if action == "approve" and old == "AWAITING_APPROVAL" and plan and plan.plan_id == plan_id:
                self._check_monthly_budget(session, job, plan)
                plan.approved = True
                plan.approved_by = actor
                plan.approved_at = datetime.now(timezone.utc)
                job.status = "QUEUED"
            elif action == "cancel" and old not in TERMINAL:
                job.status = "CANCELLED"
            elif action == "retry" and old == "FAILED" and plan and plan.approved and job.attempt < MAX_ATTEMPTS:
                self._check_monthly_budget(session, job, plan)
                job.status, job.error, job.progress = "QUEUED", None, 0
            else:
                raise ProductionError("This action does not apply to the current project status or plan.")
            self._event(session, job, old, action, {"actor": actor})
            session.add(ApprovalRow(subject_type="plan", subject_id=job.plan_id or job.id, actor=actor, action=action))
        return self.get(channel_id, job_id)

    @staticmethod
    def _check_monthly_budget(session, job, plan):
        def estimate_cost(payload):
            costs = payload["cost"]
            return costs["incremental_compute_usd"] + costs.get("polly_estimated_usd", 0)

        estimate = estimate_cost(plan.payload)
        if not estimate:
            return
        channel = session.get(ChannelRow, job.channel_id, with_for_update=True)
        if channel is None:
            raise ProductionError("Project channel is unavailable.")
        period = datetime.now(timezone.utc).strftime("%Y-%m")
        committed = session.scalar(select(func.coalesce(func.sum(CostRow.amount_usd), 0)).where(
            CostRow.channel_id == job.channel_id, CostRow.period == period,
        ))
        workers_in_flight = select(WorkerRow.job_id).where(WorkerRow.state == "running")
        pending = session.scalars(select(PlanRow).join(JobRow, PlanRow.plan_id == JobRow.plan_id).where(
            JobRow.channel_id == job.channel_id,
            (JobRow.status == "QUEUED") | JobRow.id.in_(workers_in_flight),
        ))
        reserved = sum(estimate_cost(p.payload) for p in pending)
        if committed + reserved + estimate > channel.payload.get("monthly_budget_usd", 50):
            raise ProductionError("The approved queue would exceed the channel's monthly compute budget.")

    def _claim(self, token, worker_id):
        now = datetime.now(timezone.utc)
        with self.sessions.begin() as session:
            expired = session.scalars(select(JobRow).where(
                JobRow.status.in_((*ACTIVE, "CANCELLED")), JobRow.lease_expires_at < now,
            ).with_for_update(skip_locked=True)).all()
            for stale in expired:
                old = stale.status
                if old != "CANCELLED":
                    stale.status = "FAILED"
                    stale.error = "Worker lease expired. Review the attempt and retry."
                stale.lease_token = None
                stale.lease_expires_at = None
                self._event(session, stale, old, stale.error or "Cancelled worker lease expired")
                abandoned = session.get(WorkerRow, stale.worker_id)
                if abandoned and abandoned.terminated_at is None:
                    elapsed = (now - abandoned.launched_at.replace(tzinfo=timezone.utc)).total_seconds()
                    self._settle_worker(session, stale, abandoned, now, elapsed, "lost")

            job = session.scalar(
                select(JobRow).join(PlanRow, PlanRow.plan_id == JobRow.plan_id)
                .where(JobRow.status == "QUEUED", PlanRow.approved.is_(True), PlanRow.job_id == JobRow.id,
                       PlanRow.channel_id == JobRow.channel_id, JobRow.execution_target.in_(("bounded_cpu", "ec2_cpu") if self.compute else ("bounded_cpu",)),
                       JobRow.attempt < MAX_ATTEMPTS)
                .order_by(JobRow.priority.desc(), JobRow.created_at).limit(1).with_for_update(skip_locked=True)
            )
            if not job:
                return None
            prior_token = job.payload.get("last_dispatch_token")
            claimed = session.execute(update(JobRow).where(JobRow.id == job.id, JobRow.status == "QUEUED").values(
                status="RUNNING", attempt=JobRow.attempt + 1, lease_token=token, worker_id=worker_id,
                error=None, progress=0.05, lease_expires_at=now + timedelta(minutes=20),
                payload={**job.payload, "last_dispatch_token": token},
            ))
            if claimed.rowcount != 1:
                return None
            self._event(session, job, "QUEUED", "Worker started staging verified inputs")
            session.add(WorkerRow(worker_id=worker_id, job_id=job.id, target=job.execution_target, state="running",
                                  last_heartbeat_at=now))
            plan = session.get(PlanRow, job.plan_id).payload
            if prior_token and job.execution_target == "ec2_cpu":
                plan = {**plan, "prior_dispatch_token": prior_token}
            return job.id, job.channel_id, plan, job.execution_target

    def _advance(self, job_id, token, status, progress, message, report=None, artifact=None, elapsed=0, supporting=None,
                 observations=None):
        now = datetime.now(timezone.utc)
        with self.sessions.begin() as session:
            job = session.get(JobRow, job_id, with_for_update=True)
            if job.lease_token != token or job.status not in ACTIVE:
                return False
            old, job.status, job.progress = job.status, status, progress
            job.lease_expires_at = now + timedelta(minutes=20)
            worker = session.get(WorkerRow, job.worker_id)
            worker.last_heartbeat_at = now
            if status == "FAILED":
                job.error = message
            if report is not None:
                session.add(QARow(job_id=job.id, passed=report["passed"], payload=report))
            if status in {"COMPLETED", "FAILED"}:
                job.lease_token = None
                job.lease_expires_at = None
                result = {"artifact": artifact, "qa": report, "worker_seconds": elapsed, "supporting": supporting or []}
                if observations is not None:
                    result["creative_observations"] = observations
                job.payload = {**job.payload, "result": result}
                plan = session.get(PlanRow, job.plan_id)
                engines = report.get("executed_engines", ["packaged-ffmpeg"]) if report else []
                session.add(ResultRow(job_id=job.id, channel_id=job.channel_id,
                                      recipe=plan.payload.get("recipe", RECIPE) if plan else RECIPE,
                                      engines=engines, success=status == "COMPLETED", payload=result))
            self._event(session, job, old, message)
            return True

    def _settle_worker(self, session, job, worker, now, elapsed, state):
        if worker.terminated_at is not None:
            return
        worker.state, worker.terminated_at = state, now
        if not job:
            return
        cloud = worker.target == "ec2_cpu"
        if cloud and not worker.instance_id:
            return
        rate = self.compute.hourly_rate / 3600 if cloud and self.compute else 0
        usage = max(60, elapsed) if cloud else elapsed
        session.add(CostRow(
            job_id=job.id, channel_id=job.channel_id, category="compute", provider="ec2" if cloud else "local",
            description="Estimated EC2, public IPv4 and gp3 usage" if cloud else "Measured elapsed time on existing host",
            quantity=usage, unit="second", basis="estimated" if cloud else "measured",
            unit_price_usd=rate, amount_usd=usage * rate, period=now.strftime("%Y-%m"),
        ))

    def work_once(self) -> bool:
        if self.compute and monotonic() >= self.next_reap:
            try:
                self.compute.reap()
            except Exception as error:
                logging.getLogger(__name__).warning("Worker cleanup scan failed (%s)", type(error).__name__)
            self.next_reap = monotonic() + 60
        if self.secure:
            from video_os.core.resources import snapshot

            if not snapshot(self.work_dir)["dispatch_ready"]:
                return False
        token, worker_id = uuid4().hex, uuid4().hex
        assignment = self._claim(token, worker_id)
        if assignment is None:
            return False
        started = monotonic()
        job_id, channel_id, plan, target = assignment
        try:
            with TemporaryDirectory(prefix="production-", dir=self.work_dir) as temp:
                work = Path(temp)
                scenes = [SceneIR.model_validate(data) for data in plan["scene_ir"]]
                output = work / "production.mp4"
                generated = []
                if plan.get("runtime_key") and not self.compute:
                    raise ProductionError("The pinned worker runtime is currently unavailable.")
                if plan.get("voice_lines") and not plan.get("kokoro"):
                    plan = self._stage_speech(job_id, token, channel_id, plan, work)
                    if plan is None:
                        return True
                if plan.get("hybrid"):
                    if not self.hybrid:
                        raise ProductionError("The approved hybrid runtime is unavailable.")
                    with self.sessions() as session:
                        from video_os.core.schemas import ChannelProfile
                        current = session.get(ChannelRow, channel_id)
                        if not current:
                            raise ProductionError("The production channel is unavailable.")
                        profile = ChannelProfile.model_validate(current.payload)
                    for engine_id in plan["hybrid"]["engine_manifests"]:
                        self.hybrid._require(self.hybrid.registry.get(engine_id), profile, target)
                if target == "ec2_cpu":
                    def report_cloud(message, instance_id, resources, event=True):
                        with self.sessions.begin() as session:
                            job = session.get(JobRow, job_id, with_for_update=True)
                            worker = session.get(WorkerRow, worker_id)
                            if instance_id:
                                worker.instance_id = instance_id
                            worker.last_heartbeat_at = datetime.now(timezone.utc)
                            worker.meta = resources
                            if job.status != "RUNNING" or job.lease_token != token:
                                return False
                            job.lease_expires_at = datetime.now(timezone.utc) + timedelta(minutes=20)
                            staged_progress = resources.get("completed_stages", 0) / max(1, resources.get("total_stages", 0))
                            job.progress = max(job.progress, 0.25 + 0.45 * min(1, staged_progress))
                            if event:
                                self._event(session, job, job.status, message)
                            return True

                    report = self.compute.render(plan, output, work, job_id, channel_id, token, report_cloud)
                    plan.pop("prior_dispatch_token", None)
                    generated = report.pop("downloaded_intermediates", [])
                    from video_os.core.archive import probe_media
                    media = probe_media(output)
                    video = next(stream for stream in media["streams"] if stream["codec_type"] == "video")
                    report.update(width=video["width"], height=video["height"], video_codec=video["codec_name"],
                                  duration_seconds=media["format"]["duration"],
                                  has_audio=any(stream["codec_type"] == "audio" for stream in media["streams"]),
                                  has_captions=any(stream["codec_type"] == "subtitle" for stream in media["streams"]))
                else:
                    local_assets = {}
                    for scene in scenes:
                        for layer in scene.layers:
                            asset_id = layer.asset.uri
                            if asset_id.startswith(GENERATED):
                                continue
                            if asset_id not in local_assets:
                                local_assets[asset_id] = work / (asset_id + MEDIA[layer.asset.mime_type])
                                self.archive.download(channel_id, asset_id, local_assets[asset_id])
                            layer.asset.uri = str(local_assets[asset_id])
                    narration = None
                    if plan["narration"]:
                        row = self.archive.get(channel_id, plan["narration"])
                        narration = work / ("narration" + MEDIA[row.mime])
                        self.archive.download(channel_id, row.asset_id, narration)
                    if not self._advance(job_id, token, "RUNNING", 0.25, "Inputs verified; composing video"):
                        return True
                    tracks = []
                    for index, track in enumerate(plan.get("soundtracks", [])):
                        row = self.archive.get(channel_id, track["asset_id"])
                        path = work / (f"audio-{index}" + MEDIA[row.mime])
                        self.archive.download(channel_id, row.asset_id, path)
                        tracks.append((track, path))
                    report, generated = execute_approved_recipe(plan, scenes, output, work, narration, tracks)
                report.pop("output", None)
                report["renderer"] = plan.get("recipe", RECIPE)
                if not self._advance(job_id, token, "QA", 0.75, "Checking export"):
                    return True
                self._quality_checks(report, scenes, plan)
                contact_sheet = work / "contact-sheet.png"
                samples = sample_export(output, report["duration_seconds"], contact_sheet)
                observations = sampled_observations(contact_sheet, samples["sampled_frames"], report["duration_seconds"])
                if plan.get("music_sync"):
                    observations["music_sync"] = plan["music_sync"]
                qa = plan["channel_identity"]["qa_requirements"]
                report.update(samples)
                report["checks"]["sampled_black_frames"] = (
                    qa["allow_black_frames"] or samples["sampled_black_frame_ratio"] <= qa["black_frame_ratio_limit"]
                )
                report["passed"] = all(report["checks"].values())
                if not report["passed"]:
                    self._advance(job_id, token, "FAILED", 0.75, "Export did not pass technical QA",
                                  report=report, elapsed=monotonic() - started)
                    return True
                if not self._advance(job_id, token, "UPLOADING", 0.9, "Storing and verifying artifact"):
                    return True
                name = f"{job_id}.mp4"
                artifact = self.archive.publish(channel_id, name, "video/mp4", output)
                supporting = [self.archive.publish(channel_id, f"{job_id}-{item['name']}", item["mime"], item["path"])
                              for item in generated]
                if qa["require_contact_sheet"]:
                    supporting.append(self.archive.publish(
                        channel_id, f"{job_id}-contact-sheet.png", "image/png", contact_sheet
                    ))
                if qa["require_project_files"]:
                    project_file = work / "project.json"
                    project_file.write_text(json.dumps({"plan": plan, "qa": report}, indent=2), encoding="utf-8")
                    supporting.append(self.archive.publish(
                        channel_id, f"{job_id}-project.json", "application/json", project_file
                    ))
                self._advance(job_id, token, "COMPLETED", 1.0, "Export archived and verified",
                              report=report, artifact=artifact, elapsed=monotonic() - started, supporting=supporting,
                              observations=observations)
        except (ArchiveError, ProductionError, RecipeError, SpeechError) as error:
            self._advance(job_id, token, "FAILED", 0, str(error), elapsed=monotonic() - started)
        except (PreviewRenderError, OSError, ValueError) as error:
            self._advance(job_id, token, "FAILED", 0, "Production failed: " + type(error).__name__,
                          elapsed=monotonic() - started)
        except Exception:
            self._advance(job_id, token, "FAILED", 0, "Production worker failed",
                          elapsed=monotonic() - started)
        finally:
            with self.sessions.begin() as session:
                worker = session.get(WorkerRow, worker_id, with_for_update=True)
                job = session.get(JobRow, job_id)
                self._settle_worker(session, job, worker, datetime.now(timezone.utc), monotonic() - started, "stopped")
        return True

    def _stage_speech(self, job_id, token, channel_id, plan, work):
        if self.speech is None:
            raise ProductionError("Amazon Polly is unavailable for the approved plan.")
        with self.sessions() as session:
            job = session.get(JobRow, job_id)
            cached = job.payload.get("synthesized_narration")
            if cached and cached["plan_id"] == job.plan_id:
                return {**plan, "narration": cached["asset_id"]}
        def active():
            with self.sessions() as session:
                job = session.get(JobRow, job_id)
                return job.lease_token == token and job.status == "RUNNING"

        def billed(characters):
            with self.sessions.begin() as session:
                session.add(CostRow(
                    job_id=job_id, channel_id=channel_id, category="speech", provider="Amazon Polly",
                    description="Provider-reported synthesis characters at the standard rate",
                    quantity=characters, unit="character", basis="estimated",
                    unit_price_usd=STANDARD_USD_PER_CHARACTER, amount_usd=characters * STANDARD_USD_PER_CHARACTER,
                    period=datetime.now(timezone.utc).strftime("%Y-%m"),
                ))

        narration = self.speech.synthesize(plan["voice_lines"], work / "synthesized.wav", billed, active)
        if not active():
            return None
        asset = self.archive.publish(channel_id, f"{job_id}-narration.wav", "audio/wav", narration)
        with self.sessions.begin() as session:
            job = session.get(JobRow, job_id, with_for_update=True)
            if job.lease_token != token or job.status != "RUNNING":
                return None
            job.payload = {**job.payload, "synthesized_narration": {"plan_id": job.plan_id, "asset_id": asset["asset_id"]}}
        return {**plan, "narration": asset["asset_id"]}

    def feedback(self, channel_id, job_id, rating, note):
        with self.sessions.begin() as session:
            job = session.get(JobRow, job_id)
            if job is None or job.channel_id != channel_id:
                raise ProjectMissing("Project was not found in this channel.")
            plan = session.get(PlanRow, job.plan_id)
            if job.status != "COMPLETED" or plan is None:
                raise ProductionError("Feedback requires a completed production.")
            strategy = (plan.payload.get("hybrid") or {}).get("strategy", {})
            payload = {"rating": rating, "note": note,
                       "methods": list({s["method"] for s in strategy.get("scenes", [])})}
            row = ProductionFeedbackRow(job_id=job_id, channel_id=channel_id, plan_id=job.plan_id, payload=payload)
            session.add(row)
            session.flush()
            return {"id": row.id, **payload}

    @staticmethod
    def _quality_checks(report, scenes, plan):
        first = scenes[0]
        width, height = map(int, first.resolution.split("x"))
        qa = plan["channel_identity"]["qa_requirements"]
        expected = timeline_length(scenes)
        min_width, min_height = sorted(map(int, qa["min_resolution"].split("x")))
        actual_dimensions = sorted((report["width"] or 0, report["height"] or 0))
        duration = report["duration_seconds"]
        checks = {
            "codec": report["video_codec"] == "h264",
            "target_resolution": (report["width"], report["height"]) == (width, height),
            "minimum_resolution": actual_dimensions[0] >= min_width and actual_dimensions[1] >= min_height,
            "timeline_duration": abs(duration - expected) <= len(scenes) / first.fps + 0.08,
            "channel_duration": duration >= qa["min_duration_seconds"] and
            (qa["max_duration_seconds"] is None or duration <= qa["max_duration_seconds"]),
            "audio": report["has_audio"] == bool(plan["narration"] or plan.get("soundtracks") or plan.get("kokoro")),
            "captions": report.get("has_captions", False) == bool(plan.get("captions")),
        }
        report.update(checks=checks, expected_duration_seconds=expected, passed=all(checks.values()),
                      review_required=["storytelling", "originality", "audio mix", "visual pacing"])
