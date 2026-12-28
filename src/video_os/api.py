"""FastAPI application exposing the engine catalogue, compatibility, recipes and graph APIs."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import asyncio
from contextlib import asynccontextmanager
import logging

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from video_os.config import Settings
from video_os.container import Container
from video_os.workspace_api import authenticated, errors, protect, router
from video_os.core.compatibility import CompatibilityContext
from video_os.core.graph import GraphNotConfiguredError
from video_os.core.manifest import (
    AdapterStatus,
    CommercialUse,
    EngineManifest,
    EngineType,
    EvidenceLevel,
    LifecycleStatus,
)
from video_os.core.recipes import Recipe, RecipeError, resolve_audio_plan
from video_os.core.registry import ManifestValidationError, RegistryError
from video_os.core.taxonomy import UnknownCapabilitiesError

LEGEND = {
    "direct": "output format is accepted by the target without changes",
    "adapter_required": "a registered bridge adapter is available",
    "conversion_required": "a registered conversion adapter is available",
    "custom_integration_required": "no available adapter; custom code is needed",
    "incompatible": "no compatible path, or blocked by licence/alpha rules",
    "unknown": "I/O or licence evidence is not confirmed",
}


def _parse_bool(value: Optional[str]) -> Optional[bool]:
    if value is None or value == "":
        return None
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _engine_summary(e: EngineManifest) -> dict[str, Any]:
    d = e.level1_compact()
    d.update({
        "documented": e.evidence.documentation_reviewed,
        "verified": e.evidence.repository_verified,
        "licence_verified": e.evidence.licence_verified,
        "tested": e.evidence.implementation_tested,
        "integrated": e.evidence.integration_tested,
        "production_approved": e.production_approved,
        "licence": e.licensing.repository_license,
        "commercial_use": e.licensing.commercial_use.value,
        "repository_url": e.repository.url,
        "is_mock": e.engine_id.startswith("mock_"),
    })
    return d


def create_app(settings: Optional[Settings] = None, container: Optional[Container] = None) -> FastAPI:
    c = container or Container(settings)

    async def project_completed_work(stop):
        last = None
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=60)
                return
            except TimeoutError:
                pass
            try:
                revision = await asyncio.to_thread(c.graph.projection_revision)
                if revision != last:
                    await asyncio.to_thread(c.graph.sync_live)
                    last = revision
            except GraphNotConfiguredError:
                logging.getLogger(__name__).warning("The production projection will retry when Aura is reachable.")
            except Exception as error:
                logging.getLogger(__name__).warning("Production projection retry after %s", type(error).__name__)

    @asynccontextmanager
    async def lifespan(_app):
        stop = asyncio.Event()
        projection = asyncio.create_task(project_completed_work(stop)) if c.graph.aura else None
        try:
            yield
        finally:
            if projection:
                stop.set()
                await projection
                c.graph.aura.close()

    app = FastAPI(
        lifespan=lifespan,
        title="Video Production OS",
        version="0.2.0",
        description=(
            "Channel research, media archive, production planning, production queue and engine registry."
        ),
    )
    app.state.container = c
    protect(app, c.settings)
    errors(app)
    app.include_router(router(c))

    dashboard_dir = Path(__file__).resolve().parent / "dashboard"
    if dashboard_dir.exists():
        app.mount("/static", StaticFiles(directory=str(dashboard_dir)), name="static")

    def require_admin(
        request: Request,
        x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token"),
    ) -> str:
        token = request.app.state.container.settings.admin_token
        if token:
            if not authenticated(request, str(token)):
                raise HTTPException(status_code=401, detail="missing or invalid X-Admin-Token")
            return "admin"
        return "local"

    def _get(engine_id: str) -> EngineManifest:
        try:
            return app.state.container.registry.get(engine_id)
        except RegistryError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    def _compat_ctx(commercial_use: Optional[str], require_alpha: Optional[str]) -> CompatibilityContext:
        return CompatibilityContext(
            commercial_use=True if commercial_use is None or commercial_use == "" else bool(_parse_bool(commercial_use)),
            require_alpha=bool(_parse_bool(require_alpha)),
        )

    # ------------------------------------------------------------------ meta
    @app.get("/", include_in_schema=False)
    def dashboard():
        index = dashboard_dir / "workspace.html"
        if not index.exists():
            return JSONResponse({"message": "dashboard not built"}, status_code=404)
        return FileResponse(index)

    @app.get("/catalogue", include_in_schema=False)
    def catalogue_dashboard():
        return FileResponse(dashboard_dir / "index.html")

    @app.get("/api/health")
    def health():
        cc: Container = app.state.container
        return {
            "status": "ok",
            "mode": "secure" if cc.settings.secure_deployment else "local-mock",
            "counts": {
                "engines": len(cc.registry.list()),
                "catalogue_engines": len([e for e in cc.registry.list() if not e.engine_id.startswith("mock_")]),
                "capabilities": len(cc.taxonomy.list()),
                "adapters": len(cc.adapters.list()),
                "recipes": len(cc.recipes.all()),
            },
            "external_services": {
                "archive": "s3" if cc.settings.s3_mode == "aws" else "local",
                "neo4j": "connected" if cc.graph.status()["connected_to_neo4j"] else "not connected (local projection)",
                "paid_apis": "not used",
            },
        }

    # ------------------------------------------------------------------ catalogue
    @app.get("/api/engines")
    def list_engines(
        q: Optional[str] = None,
        capability: Optional[str] = None,
        lifecycle: Optional[str] = None,
        primary_type: Optional[str] = None,
        evidence_level: Optional[str] = None,
        licence: Optional[str] = None,
        commercial_use: Optional[str] = None,
        repository_verified: Optional[str] = None,
        documented: Optional[str] = None,
        installed: Optional[str] = None,
        tested: Optional[str] = None,
        integrated: Optional[str] = None,
        production_approved: Optional[str] = None,
        include_mock: bool = True,
    ):
        cc: Container = app.state.container
        try:
            life = LifecycleStatus(lifecycle) if lifecycle else None
            ptype = EngineType(primary_type) if primary_type else None
            evl = EvidenceLevel(evidence_level) if evidence_level else None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"invalid filter value: {exc}")
        if capability and not cc.taxonomy.exists(capability):
            raise HTTPException(status_code=422, detail=f"unknown capability '{capability}'")
        engines = cc.registry.list(
            lifecycle=life, primary_type=ptype, capability=capability, evidence_level=evl,
            licence=licence, search=q,
        )
        if not include_mock:
            engines = [e for e in engines if not e.engine_id.startswith("mock_")]
        if commercial_use:
            engines = [e for e in engines if e.licensing.commercial_use.value == commercial_use]
        for attr, flag in (
            ("repository_verified", lambda e: e.evidence.repository_verified),
            ("documented", lambda e: e.evidence.documentation_reviewed),
            ("installed", lambda e: e.installed),
            ("tested", lambda e: e.evidence.implementation_tested),
            ("integrated", lambda e: e.evidence.integration_tested),
            ("production_approved", lambda e: e.production_approved),
        ):
            raw = locals()[attr]
            parsed = _parse_bool(raw)
            if parsed is not None:
                engines = [e for e in engines if flag(e) == parsed]
        return {
            "count": len(engines),
            "search_query": q,
            "status_meanings": {
                "documented": "README/docs reviewed; functionality described, not executed",
                "verified": "repository identity and metadata checked",
                "installed": "installed locally and selectable",
                "tested": "implementation / adapter test evidence recorded",
                "integrated": "integration test passed; eligible for recipes",
                "production_approved": "explicitly approved for production dispatch",
            },
            "engines": [_engine_summary(e) for e in engines],
        }

    @app.get("/api/engines/{engine_id}")
    def get_engine(engine_id: str):
        cc: Container = app.state.container
        e = _get(engine_id)
        caps = []
        for cid in e.capabilities:
            try:
                caps.append(cc.taxonomy.get(cid).model_dump())
            except KeyError:
                caps.append({"capability_id": cid, "category": "unknown", "description": ""})
        return {
            "engine": e.model_dump(mode="json"),
            "evidence": cc.registry.evidence_summary(engine_id),
            "capabilities": caps,
            "benchmarks": [b.model_dump(mode="json") for b in cc.benchmarks.list(engine_id)],
            "status_flags": {
                "documented": e.evidence.documentation_reviewed,
                "verified": e.evidence.repository_verified,
                "licence_verified": e.evidence.licence_verified,
                "installed": e.installed,
                "tested": e.evidence.implementation_tested,
                "integrated": e.evidence.integration_tested,
                "benchmarked": e.evidence.benchmarked,
                "production_approved": e.production_approved,
            },
            "notes": {
                "evidence": "Documented/verified/installed/tested/integrated are separate states.",
                "compatibility": f"See /api/compatibility/report/{engine_id} for directional results.",
            },
        }

    @app.post("/api/engines")
    def register_engine(payload: dict[str, Any], actor: str = Depends(require_admin)):
        cc: Container = app.state.container
        try:
            m = cc.registry.register(payload)
        except UnknownCapabilitiesError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except ManifestValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except RegistryError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        cc.refresh_graph()
        return {"registered": True, "engine": _engine_summary(m)}

    @app.get("/api/engines/{engine_id}/evidence")
    def get_evidence(engine_id: str):
        cc: Container = app.state.container
        _get(engine_id)
        return cc.registry.evidence_summary(engine_id)

    @app.get("/api/engines/{engine_id}/benchmarks")
    def get_benchmarks(engine_id: str):
        cc: Container = app.state.container
        _get(engine_id)
        recs = cc.benchmarks.list(engine_id)
        return {
            "engine_id": engine_id,
            "count": len(recs),
            "benchmarks": [r.model_dump(mode="json") for r in recs],
            "note": "No benchmark records means nothing has been measured yet; values stay null until measured.",
        }

    @app.post("/api/engines/{engine_id}/benchmarks")
    def add_benchmark(engine_id: str, payload: dict[str, Any], actor: str = Depends(require_admin)):
        cc: Container = app.state.container
        _get(engine_id)
        try:
            rec = cc.benchmarks.record(engine_id, payload)
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        cc.refresh_graph()
        return {"benchmark": rec.model_dump(mode="json")}

    @app.post("/api/engines/{engine_id}/lifecycle")
    def update_lifecycle(engine_id: str, payload: dict[str, Any], actor: str = Depends(require_admin)):
        cc: Container = app.state.container
        _get(engine_id)
        status = payload.get("status")
        if not status:
            raise HTTPException(status_code=422, detail="body must include 'status'")
        try:
            m = cc.registry.update_lifecycle(engine_id, str(status), actor=actor, note=str(payload.get("note", "")))
        except (RegistryError, ManifestValidationError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        cc.refresh_graph()
        return {"engine_id": engine_id, "lifecycle_status": m.lifecycle_status.value,
                "evidence_level": m.evidence.evidence_level.value, "installed": m.installed}

    # ------------------------------------------------------------------ capabilities
    @app.get("/api/capabilities")
    def list_capabilities(category: Optional[str] = None, q: Optional[str] = None):
        cc: Container = app.state.container
        caps = cc.taxonomy.search(q) if q else cc.taxonomy.list(category)
        if q and category:
            caps = [x for x in caps if x.category == category]
        usage: dict[str, int] = {}
        for e in cc.registry.list():
            for cid in e.capabilities:
                usage[cid] = usage.get(cid, 0) + 1
        return {
            "count": len(caps),
            "categories": list(cc.taxonomy.CATEGORIES),
            "capabilities": [
                {**d.model_dump(), "engine_count": usage.get(d.capability_id, 0)} for d in caps
            ],
        }

    # ------------------------------------------------------------------ query
    @app.post("/api/engines/query")
    def query_engines(requirements: dict[str, Any]):
        cc: Container = app.state.container
        try:
            return cc.query.search(requirements)
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    # ------------------------------------------------------------------ compatibility
    @app.get("/api/compatibility")
    def compatibility(
        source: str = Query(...), target: str = Query(...),
        commercial_use: Optional[str] = "true", require_alpha: Optional[str] = "false",
    ):
        cc: Container = app.state.container
        a, b = _get(source), _get(target)
        res = cc.compatibility.evaluate(a, b, _compat_ctx(commercial_use, require_alpha))
        return {**res.model_dump(mode="json"), "legend": LEGEND}

    @app.get("/api/compatibility/matrix")
    def compatibility_matrix(
        scope: str = "catalogue", commercial_use: Optional[str] = "true",
        require_alpha: Optional[str] = "false", fmt: str = "compact",
    ):
        cc: Container = app.state.container
        engines = [e for e in cc.registry.list() if scope == "all" or
                   (scope == "mock" and e.engine_id.startswith("mock_")) or
                   (scope == "catalogue" and not e.engine_id.startswith("mock_"))]
        if scope not in {"catalogue", "mock", "all"}:
            raise HTTPException(status_code=422, detail="scope must be catalogue, mock or all")
        results = cc.compatibility.matrix(engines, _compat_ctx(commercial_use, require_alpha))
        if fmt == "full":
            return {"legend": LEGEND, "count": len(results), "results": [r.model_dump(mode="json") for r in results]}
        return {
            "legend": LEGEND,
            "scope": scope,
            "count": len(results),
            "engines": [e.engine_id for e in engines],
            "cells": [
                {"source": r.source_engine_id, "target": r.target_engine_id,
                 "compatibility": r.compatibility.value, "required_adapter": r.required_adapter}
                for r in results
            ],
            "note": "Compatibility is directional: source outputs -> target inputs. Rows are sources, columns are targets.",
        }

    @app.get("/api/compatibility/report/{engine_id}")
    def compatibility_report(engine_id: str, commercial_use: Optional[str] = "true",
                             require_alpha: Optional[str] = "false"):
        cc: Container = app.state.container
        _get(engine_id)
        return cc.compatibility.report_for(engine_id, cc.registry.list(), _compat_ctx(commercial_use, require_alpha))

    @app.post("/api/compatibility/tests")
    def record_compatibility_test(payload: dict[str, Any], actor: str = Depends(require_admin)):
        cc: Container = app.state.container
        src, tgt = payload.get("source_engine_id"), payload.get("target_engine_id")
        if not src or not tgt:
            raise HTTPException(status_code=422, detail="source_engine_id and target_engine_id are required")
        _get(src)
        _get(tgt)
        cc.compatibility.record_test(src, tgt, bool(payload.get("passed")), environment=str(payload.get("environment", "local")),
                                     notes=str(payload.get("notes", "")))
        return {"recorded": True, "source_engine_id": src, "target_engine_id": tgt, "passed": bool(payload.get("passed"))}

    # ------------------------------------------------------------------ adapters
    @app.get("/api/adapters")
    def list_adapters(status: Optional[str] = None):
        cc: Container = app.state.container
        return {"count": len(cc.adapters.list(status)),
                "adapters": [a.model_dump(mode="json") for a in cc.adapters.list(status)]}

    @app.post("/api/adapters/{adapter_id}/status")
    def set_adapter_status(adapter_id: str, payload: dict[str, Any], actor: str = Depends(require_admin)):
        cc: Container = app.state.container
        status = payload.get("status")
        if status not in {"available", "unavailable", "planned"}:
            raise HTTPException(status_code=422, detail="status must be available, unavailable or planned")
        try:
            a = cc.adapters.set_status(adapter_id, status)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        return {"adapter": a.model_dump(mode="json"),
                "note": "Compatibility results change immediately; stored recipe validations refresh on POST /api/graph/sync or refresh_validation."}

    # ------------------------------------------------------------------ recipes
    @app.get("/api/recipes")
    def list_recipes(video_type: Optional[str] = None, valid_only: bool = False):
        cc: Container = app.state.container
        items = cc.recipes.list(video_type=video_type, valid_only=valid_only)
        return {"count": len(items), "recipes": items}

    @app.get("/api/recipes/{recipe_id}")
    def get_recipe(recipe_id: str):
        cc: Container = app.state.container
        try:
            recipe = cc.recipes.get(recipe_id)
        except RecipeError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        result = cc.recipes.validate(recipe_id)
        return {
            "recipe": recipe.model_dump(mode="json"),
            "validation": result.model_dump(mode="json"),
            "audio_plans": {
                "default": resolve_audio_plan(recipe).model_dump(mode="json"),
                "external_narration": resolve_audio_plan(recipe, supplied_narration=True).model_dump(mode="json"),
                "captions_requested": resolve_audio_plan(recipe, captions_requested=True).model_dump(mode="json"),
            },
        }

    @app.get("/api/recipes/{recipe_id}/audio-plan")
    def recipe_audio_plan(recipe_id: str, supplied_narration: bool = False, captions_requested: bool = False):
        cc: Container = app.state.container
        try:
            return cc.recipes.audio_plan(recipe_id, supplied_narration, captions_requested).model_dump(mode="json")
        except RecipeError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.post("/api/recipes/validate")
    def validate_recipe(payload: dict[str, Any]):
        cc: Container = app.state.container
        try:
            recipe = Recipe(**payload)
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return cc.recipes.validator.validate(recipe).model_dump(mode="json")

    @app.post("/api/recipes")
    def create_recipe(payload: dict[str, Any], actor: str = Depends(require_admin)):
        cc: Container = app.state.container
        try:
            recipe, result = cc.recipes.create(payload, actor=actor)
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except RecipeError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        cc.refresh_graph()
        return {"created": True, "recipe_id": recipe.recipe_id, "validation": result.model_dump(mode="json")}

    @app.get("/api/benchmarks")
    def all_benchmarks(engine_id: Optional[str] = None):
        cc: Container = app.state.container
        recs = cc.benchmarks.list(engine_id) if engine_id else cc.benchmarks.list()
        from video_os.core.benchmarks import BenchmarkService

        return {
            "count": len(recs),
            "benchmarks": [r.model_dump(mode="json") for r in recs],
            "comparison": BenchmarkService.compare(recs),
            "note": "Null values mean 'not measured'. Results from different environments are not directly comparable.",
        }

    # ------------------------------------------------------------------ graph / export / channels
    @app.get("/api/graph/status")
    def graph_status():
        return app.state.container.graph.status()

    @app.post("/api/graph/sync")
    def graph_sync(actor: str = Depends(require_admin)):
        cc: Container = app.state.container
        synced = cc.refresh_graph()
        cc.recipes.refresh_validation()
        return {**synced, "recipes_revalidated": True}

    @app.get("/api/graph/export")
    def graph_export():
        return app.state.container.graph.export()

    @app.post("/api/graph/aura/sync")
    def graph_aura_sync(actor: str = Depends(require_admin)):
        return c.graph.sync_live()

    @app.get("/api/graph/aura/engines/{engine_id}")
    def graph_engine_context(engine_id: str):
        _get(engine_id)
        if not c.graph.aura:
            raise HTTPException(503, "Aura is not configured.")
        return c.graph.aura.engine_context(engine_id)

    @app.get("/api/catalogue/inventory")
    def catalogue_inventory():
        from video_os.core.inventory import inventory_report

        binding = {"packaged-ffmpeg"}
        if getattr(c.production, "hybrid", None):
            binding.update(c.production.hybrid.bindings)
        return inventory_report(c.registry, c.settings, binding)

    @app.get("/api/catalogue/export")
    def catalogue_export():
        return app.state.container.catalogue_export()

    @app.get("/api/channels")
    def list_channels():
        cc: Container = app.state.container
        return {"count": len(cc.channels.list()), "channels": [p.model_dump(mode="json") for p in cc.channels.list()]}

    return app

