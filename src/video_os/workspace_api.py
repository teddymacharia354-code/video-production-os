"""Authenticated dashboard routes for research and production."""

import base64
import binascii
import hmac
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import BoundedSemaphore
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from starlette.background import BackgroundTask

from video_os.core.archive import ArchiveError, MAX_ASSET_BYTES, MEDIA
from video_os.core.channels import ChannelError, ChannelNotFound
from video_os.core.graph import GraphNotConfiguredError
from video_os.core.vidiq import VidIQError, VidIQRequest
from video_os.core.production import ProductionError, ProjectInput, ProjectMissing
from video_os.core.reasoning import DraftError, DraftRequest
from video_os.core.speech import SpeechError
from video_os.core.creative_review import CreativeReview
from video_os.core.research import CRITERIA, NicheAssessment, ObservationImport, ResearchError, SearchRequest, analyze_observations
from video_os.core.schemas import ChannelProfile
from video_os.db import CostRow, CreativeReviewRow, WorkerRow


def authenticated(request, token):
    supplied = request.headers.get("x-admin-token")
    if supplied:
        return hmac.compare_digest(supplied.encode(), token.encode())
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Basic "):
        return False
    try:
        user, sep, password = base64.b64decode(auth[6:], validate=True).partition(b":")
        return sep == b":" and user == b"operator" and hmac.compare_digest(password, token.encode())
    except (ValueError, binascii.Error):
        return False


def protect(app, settings):
    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        if settings.admin_token and not authenticated(request, settings.admin_token):
            return JSONResponse({"detail": "Authentication required"}, 401, headers={
                "WWW-Authenticate": 'Basic realm="Video Production OS", charset="UTF-8"',
                "Cache-Control": "no-store",
            })
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"detail": "Cross-site writes are prohibited"}, 403)
            origin = request.headers.get("origin")
            if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
                return JSONResponse({"detail": "Origin does not match the application"}, 403)
            length = request.headers.get("content-length", "")
            uploading = request.method == "POST" and request.url.path.endswith("/assets")
            limit = MAX_ASSET_BYTES if uploading else 512 * 1024
            if not length.isdecimal():
                return JSONResponse({"detail": "Content-Length is required"}, 411)
            if int(length) > limit:
                return JSONResponse({"detail": "Request exceeds the size limit"}, 413)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        return response


class Control(BaseModel):
    action: Literal["approve", "cancel", "retry"]
    plan_id: str | None = None


class Feedback(BaseModel):
    rating: int = Field(ge=1, le=5)
    note: str = Field(default="", max_length=2000)


def router(container):
    api = APIRouter()
    audio_slot = BoundedSemaphore(1)

    def channel(channel_id):
        return container.channels.get(channel_id)

    @api.get("/api/workspace/status")
    def status():
        from video_os.core.resources import snapshot

        settings = container.settings
        with container.session_factory() as session:
            session.execute(text("SELECT 1"))
            database = session.bind.dialect.name
        return {
            "database": database, "archive": "S3" if settings.s3_mode == "aws" else "local",
            "secure_deployment": settings.secure_deployment, **snapshot(settings.home),
            "youtube_configured": container.research.provider is not None,
            "reasoning_configured": container.script_director.provider is not None,
            "neo4j": container.graph.status()["connected_to_neo4j"],
            "vidiq_configured": container.research.vidiq is not None,
            "compute": {"bounded_cpu_enabled": settings.allow_local_execution, "ec2_dispatch": container.production.compute is not None,
                        "kaggle_configured": bool(getattr(container.production.compute, "kaggle", None)),
                        "kaggle_gpu_verified": bool(getattr(getattr(container.production.compute, "kaggle", None), "ready", False))},
            "video_export": "Packaged FFmpeg composition, H.264 MP4",
        }

    @api.get("/api/research/vidiq/status")
    def vidiq_status(refresh: bool = False):
        provider = container.research.vidiq
        return provider.status(refresh=refresh) if provider else {
            "configured": False, "connected": False, "operations": [],
        }

    @api.post("/api/research/vidiq")
    def vidiq_query(payload: VidIQRequest, tasks: BackgroundTasks):
        if not container.research.vidiq:
            raise HTTPException(503, "The vidIQ API-key secret is not configured.")
        result = container.research.provider_observation(payload)
        if "id" in result:
            tasks.add_task(container.graph.project_research, result, payload.topic or payload.channel_id or "")
        return result

    @api.get("/api/research/observations")
    def saved_observations():
        return container.research.observations()

    @api.get("/api/research/observations/{observation_id}")
    def saved_observation(observation_id: str):
        return container.research.observation(observation_id)

    @api.post("/api/research/search")
    def search(payload: SearchRequest):
        if not container.research.provider:
            raise HTTPException(503, "Configure a YouTube Data API v3 key to run a live search.")
        return container.research.provider.search(payload)

    @api.get("/api/research/competitors/{channel_id}")
    def competitor(channel_id: str):
        if not channel_id.startswith("UC") or len(channel_id) != 24 or not all(
            char.isascii() and (char.isalnum() or char in "-_") for char in channel_id
        ):
            raise HTTPException(422, "Enter a YouTube channel ID beginning with UC.")
        if not container.research.provider:
            raise HTTPException(503, "Configure a YouTube Data API v3 key to look up competitors.")
        return container.research.provider.competitor(channel_id)

    @api.post("/api/research/observations/analyze")
    def observations(payload: ObservationImport):
        return analyze_observations(payload)

    @api.get("/api/research/niches")
    def niches():
        return {"niches": container.research.list(), "weights": CRITERIA}

    @api.post("/api/research/niches", status_code=201)
    def save_niche(payload: NicheAssessment):
        return container.research.save(payload)

    @api.post("/api/channels", status_code=201)
    def add_channel(payload: ChannelProfile):
        result = container.channels.create(payload)
        container.refresh_graph()
        return result

    @api.get("/api/channels/{channel_id}")
    def get_channel(channel_id: str):
        return channel(channel_id)

    @api.put("/api/channels/{channel_id}")
    def update_channel(channel_id: str, payload: ChannelProfile):
        channel(channel_id)
        if payload.channel_id != channel_id or payload.is_template:
            raise HTTPException(422, "Channel ID must match the existing profile.")
        result = container.channels.upsert(payload)
        container.refresh_graph()
        return result

    @api.get("/api/channels/{channel_id}/assets")
    def assets(channel_id: str):
        channel(channel_id)
        return container.archive.list(channel_id)

    @api.post("/api/channels/{channel_id}/assets", status_code=201)
    async def upload(channel_id: str, request: Request, name: str):
        from starlette.concurrency import run_in_threadpool

        await run_in_threadpool(channel, channel_id)
        mime = request.headers.get("content-type", "")
        if mime not in MEDIA or mime == "application/json":
            raise HTTPException(415, "Upload PNG, JPEG, WAV, MP3 or MP4.")
        total = 0
        with NamedTemporaryFile(dir=container.settings.work_dir, suffix=MEDIA[mime]) as tmp:
            async for chunk in request.stream():
                total += len(chunk)
                if total > MAX_ASSET_BYTES:
                    raise HTTPException(413, "Maximum asset size is 64 MiB.")
                tmp.write(chunk)
            tmp.flush()
            return await run_in_threadpool(
                container.archive.publish, channel_id, Path(name).name, mime, Path(tmp.name), verified_upload=True
            )

    @api.get("/api/channels/{channel_id}/assets/{asset_id}")
    def download(channel_id: str, asset_id: str):
        asset = container.archive.get(channel_id, asset_id)
        if container.archive.client:
            url = container.archive.client.generate_presigned_url(
                "get_object", Params={"Bucket": container.archive.bucket, "Key": asset.key}, ExpiresIn=300
            )
            return RedirectResponse(url)
        with NamedTemporaryFile(dir=container.settings.work_dir, delete=False) as handle:
            path = Path(handle.name)
        try:
            container.archive.download(channel_id, asset_id, path)
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return FileResponse(path, media_type=asset.mime, background=BackgroundTask(path.unlink, missing_ok=True))

    @api.post("/api/channels/{channel_id}/assets/{asset_id}/rhythm")
    def rhythm(channel_id: str, asset_id: str):
        from video_os.core.music_analysis import analyze_music

        channel(channel_id)
        asset = container.archive.get(channel_id, asset_id)
        if not asset.mime.startswith("audio/"):
            raise HTTPException(422, "Select an archived music or audio file.")
        if not audio_slot.acquire(blocking=False):
            raise HTTPException(503, "Another audio analysis is active.")
        try:
            with NamedTemporaryFile(dir=container.settings.work_dir) as source:
                container.archive.download(channel_id, asset_id, Path(source.name))
                return {"source_asset": asset_id, "source_sha256": asset.sha256, **analyze_music(Path(source.name))}
        finally:
            audio_slot.release()

    def executable_scene_engines(profile, target):
        from video_os.core.inventory import creative_guidance
        from video_os.core.scene_engines import SCENE_BINDINGS

        planner = container.production.hybrid
        manifests = {engine.engine_id: engine for engine in container.registry.list()}
        guidance = creative_guidance(container.settings)
        return [
            {"id": engine, "name": manifests[engine].name,
             "methods": sorted(binding.methods), "max_scene_seconds": binding.max_seconds,
             "capabilities": manifests[engine].capabilities, "scope": manifests[engine].integration.limitations,
             "creative_guidance": guidance.get(engine)}
            for engine, binding in SCENE_BINDINGS.items()
            if planner and engine in manifests and not planner._exclusion(manifests[engine], profile, target)
        ]

    @api.get("/api/channels/{channel_id}/production-options")
    def production_options(channel_id: str):
        profile = channel(channel_id)
        compute = container.production.compute
        ready_gpu = bool(getattr(getattr(compute, "kaggle", None), "ready", False))
        return {"engines": executable_scene_engines(profile, "ec2_cpu" if compute else "bounded_cpu"),
                "cpu_workers": compute is not None, "gpu_workers": ready_gpu,
                "drafting": container.script_director.provider is not None}

    def creative_draft(profile, payload):
        target = "ec2_cpu" if container.production.compute and payload.compute != "bounded_cpu" else "bounded_cpu"
        engines = executable_scene_engines(profile, target)
        methods = sorted({method for engine in engines for method in engine["methods"]})
        research = None
        if payload.research_id:
            for item in container.research.list():
                if item.get("id", item.get("niche_id")) == payload.research_id:
                    research = {key: item.get(key) for key in ("query", "ideas", "score", "notes")}
                    break
            if research is None:
                raise HTTPException(404, "The saved niche was not found.")
        return container.script_director.draft(profile, payload, methods, engines, research)

    @api.post("/api/channels/{channel_id}/script-draft")
    def draft(channel_id: str, payload: DraftRequest):
        return creative_draft(channel(channel_id), payload)

    @api.post("/api/channels/{channel_id}/projects/from-brief", status_code=201)
    def create_from_brief(channel_id: str, payload: DraftRequest):
        profile = channel(channel_id)
        kokoro = profile.narration_voice_profile.provider == "kokoro"
        if payload.include_narration and not (container.production.kokoro_verified if kokoro else container.production.speech):
            raise HTTPException(503, "The channel has no enabled speech provider.")
        generated = creative_draft(profile, payload.model_copy(update={"require_renderable": True}))
        scenes, voice_lines = [], []
        elapsed = 0.
        preferred = profile.narration_voice_profile.voice_id
        voice = None
        if payload.include_narration:
            if kokoro:
                from video_os.core.kokoro_voice import VOICES

                voice = preferred if preferred in VOICES else "af_heart"
            else:
                voices = container.production.speech.voices()
                voice = preferred if preferred in {item["id"] for item in voices} else next(
                    (item["id"] for item in voices if item["id"] == "Joanna"), None
                )
        for beat in generated.scenes:
            scene = beat.model_dump(exclude={"narration_text"})
            scenes.append(scene)
            if payload.include_narration and beat.narration_text:
                if len(voice_lines) >= 24:
                    raise DraftError("This draft exceeds the supported number of scheduled voice lines.")
                voice_lines.append({"text": beat.narration_text, "voice": voice, "start_seconds": round(elapsed, 4),
                                    "end_seconds": round(elapsed + beat.seconds - .08, 4)})
            elapsed += beat.seconds
        request = ProjectInput(title=generated.title, brief=payload.brief, script=generated.script,
                               scenes=scenes, voice_lines=voice_lines, research_id=payload.research_id, compute=payload.compute)
        return container.production.submit(profile, request, "operator")

    @api.get("/api/channels/{channel_id}/projects")
    def projects(channel_id: str):
        channel(channel_id)
        return container.production.list(channel_id)

    @api.post("/api/channels/{channel_id}/projects", status_code=201)
    def create_project(channel_id: str, payload: ProjectInput):
        return container.production.submit(channel(channel_id), payload, "operator")

    @api.get("/api/channels/{channel_id}/projects/{job_id}")
    def get_project(channel_id: str, job_id: str):
        return container.production.get(channel_id, job_id)

    @api.post("/api/channels/{channel_id}/projects/{job_id}/control")
    def control_project(channel_id: str, job_id: str, payload: Control):
        if payload.action in {"retry", "approve"} and not (container.settings.allow_local_execution or container.production.compute):
            raise HTTPException(503, "This deployment has no enabled worker for the proposed plan.")
        return container.production.control(channel_id, job_id, payload.action, "operator", payload.plan_id)

    @api.get("/api/audio/capabilities")
    def audio_capabilities():
        from video_os.core.kokoro_voice import VOICES

        speech = container.production.speech
        polly = {"provider": "Amazon Polly", "engine": "standard", "enabled": speech is not None,
                 "available": False, "voices": []}
        if speech is not None:
            try:
                polly["voices"] = speech.voices()
                polly["available"] = True
            except SpeechError as error:
                polly["error"] = str(error)
        return {"voiceover": "upload", "music": "upload", "sound_effects": "upload",
                "mixing": ["timed audio", "ducking", "level control"], "silence_supported": True,
                "tts": polly,
                "kokoro": {"enabled": container.production.kokoro_verified,
                           "voices": [{"id": voice, "language": language} for voice, language in VOICES.items()]
                           if container.production.kokoro_verified else [], "target": "ec2_cpu"}}

    @api.post("/api/channels/{channel_id}/projects/{job_id}/feedback")
    def feedback(channel_id: str, job_id: str, payload: Feedback):
        return container.production.feedback(channel_id, job_id, payload.rating, payload.note)

    @api.get("/api/channels/{channel_id}/projects/{job_id}/creative-review")
    def creative_reviews(channel_id: str, job_id: str):
        job = container.production.get(channel_id, job_id)
        with container.session_factory() as session:
            rows = session.scalars(select(CreativeReviewRow).where(CreativeReviewRow.job_id == job_id)
                                   .order_by(CreativeReviewRow.id.desc()).limit(50))
            return {"automated_observations": (job["result"] or {}).get("creative_observations"),
                    "reviews": [{"id": row.id, "at": row.created_at, **row.payload} for row in rows]}

    @api.post("/api/channels/{channel_id}/projects/{job_id}/creative-review", status_code=201)
    def save_creative_review(channel_id: str, job_id: str, review: CreativeReview):
        job = container.production.get(channel_id, job_id)
        artifact = (job["result"] or {}).get("artifact") or {}
        if job["status"] != "COMPLETED" or artifact.get("sha256") != review.artifact_sha256:
            raise HTTPException(422, "Review the completed export with its recorded checksum.")
        duration = job["result"]["qa"]["duration_seconds"]
        if any(row.second is not None and row.second > duration for row in review.findings):
            raise HTTPException(422, "Review timestamps must be within the rendered video.")
        with container.session_factory.begin() as session:
            row = CreativeReviewRow(job_id=job_id, payload=review.model_dump(mode="json"))
            session.add(row)
            session.flush()
            return {"id": row.id, **row.payload}

    @api.get("/api/workspace/usage")
    def usage():
        with container.session_factory() as session:
            workers = session.scalars(select(WorkerRow).order_by(WorkerRow.launched_at.desc()).limit(75))
            costs = session.scalars(select(CostRow).order_by(CostRow.created_at.desc()).limit(100))
            return {
                "workers": [{key: getattr(row, key) for key in (
                    "worker_id", "target", "job_id", "state", "instance_id", "launched_at", "last_heartbeat_at", "terminated_at", "meta",
                )} for row in workers],
                "costs": [{key: getattr(row, key) for key in (
                    "job_id", "channel_id", "category", "provider", "description", "quantity", "unit",
                    "amount_usd", "basis",
                )} for row in costs],
            }

    return api


def errors(app):
    @app.exception_handler(ArchiveError)
    @app.exception_handler(ProductionError)
    @app.exception_handler(ChannelError)
    @app.exception_handler(ResearchError)
    @app.exception_handler(DraftError)
    @app.exception_handler(GraphNotConfiguredError)
    @app.exception_handler(VidIQError)
    @app.exception_handler(SpeechError)
    def operational_error(_request, exc):
        status = 404 if isinstance(exc, (ChannelNotFound, ProjectMissing)) else 422
        if isinstance(exc, VidIQError):
            status = exc.status
        if isinstance(exc, GraphNotConfiguredError):
            status = 503
        return JSONResponse({"detail": str(exc)}, status)
