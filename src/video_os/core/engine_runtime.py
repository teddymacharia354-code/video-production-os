"""Trusted adapter contract and dependency execution for installed engines."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import file_digest
import json
import os
from pathlib import Path
import signal
import subprocess
from threading import Event
from time import monotonic

from pydantic import BaseModel, Field

from video_os.core.formats import is_direct
from video_os.core.recipes import Recipe, RecipeError


@dataclass(frozen=True)
class EngineArtifact:
    path: Path
    format: str
    sha256: str


class InstalledAdapter(BaseModel):
    adapter_path: str = Field(min_length=1, max_length=300)
    timeout_seconds: int = Field(default=180, ge=1, le=1800)
    contract_version: str = "1.0"


class EngineRuntime:
    """Executes explicitly installed adapters under the current worker identity."""

    def __init__(self, install_root: Path, registry, work: Path, workers=2, bindings=None):
        self.install_root = install_root.resolve()
        self.registry = registry
        self.work = work.resolve()
        self.workers = max(1, min(workers, 4))
        self.bindings = bindings or {}

    def load(self, engine_id, *, require_approval=True):
        engine = self.registry.get(engine_id)
        if engine_id.startswith("mock_") or not engine.installed:
            raise RecipeError(f"{engine_id} has no production installation.")
        if require_approval and not (engine.production_approved and engine.evidence.integration_tested):
            raise RecipeError(f"{engine_id} needs a production approval and integration evidence.")
        if engine_id in self.bindings:
            return self.bindings[engine_id]
        root = (self.install_root / engine_id).resolve()
        if not root.is_relative_to(self.install_root):
            raise RecipeError("Engine installation escaped the configured root.")
        try:
            spec = InstalledAdapter.model_validate_json((root / "adapter.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise RecipeError(f"{engine_id} has no valid installed adapter.json.") from None
        entry = (root / spec.adapter_path).resolve()
        if not entry.is_relative_to(root) or not entry.is_file() or not os.access(entry, os.X_OK):
            raise RecipeError("The adapter executable must be inside the engine installation.")
        if spec.contract_version != "1.0":
            raise RecipeError("The adapter contract version is unsupported.")
        return root, entry, spec.timeout_seconds

    def run(self, recipe: Recipe, input_artifacts: list[EngineArtifact], context: dict, *, approved: bool,
            conditions: dict[str, bool] | None = None, cancel: Event | None = None, event=lambda *_: None):
        if not approved:
            raise RecipeError("The recipe run needs explicit approval.")
        conditions = conditions or {}
        cancel = cancel or Event()
        workers = {}
        for stage in recipe.stages:
            if stage.engine_id is None:
                raise RecipeError(f"{stage.stage_id} requires an unbound service adapter.")
            workers[stage.stage_id] = self.load(stage.engine_id)
        if self.work.exists():
            raise RecipeError("Recipe execution needs a fresh work directory.")
        self.work.mkdir(parents=True, mode=0o700)
        completed = {}
        pending = {stage.stage_id: stage for stage in recipe.stages}

        def run_stage(stage, artifacts):
            reasons = [kind for kind in stage.inputs if not any(is_direct(a.format, kind) for a in artifacts)]
            if reasons:
                raise RecipeError(f"{stage.stage_id} is missing inputs: {', '.join(reasons)}")
            attempts = recipe.failure_policy.max_retries + 1 if recipe.failure_policy.on_failure == "retry_stage" else 1
            for attempt in range(1, attempts + 1):
                destination = self.work / stage.stage_id / str(attempt)
                destination.mkdir(parents=True, mode=0o700)
                event(stage.stage_id, "running")
                try:
                    driver = workers[stage.stage_id]
                    if callable(driver):
                        outputs = driver(stage, destination, artifacts, context, cancel)
                        result = self._artifacts(destination, outputs, stage.outputs)
                    else:
                        result = self._invoke(driver, destination, artifacts, context, stage.outputs, cancel)
                    event(stage.stage_id, "completed")
                    return result
                except RecipeError:
                    event(stage.stage_id, "failed")
                    if cancel.is_set() or attempt == attempts:
                        if stage.optional and recipe.failure_policy.on_failure == "skip_optional" and not cancel.is_set():
                            return []
                        raise
            return []

        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            while pending:
                if cancel.is_set():
                    raise RecipeError("Recipe cancelled.")
                ready = [stage for stage in pending.values() if all(dep in completed for dep in stage.wait_for)]
                if not ready:
                    raise RecipeError("Recipe dependency graph is blocked.")
                current = {}
                for stage in ready:
                    if stage.condition and stage.condition not in conditions:
                        raise RecipeError(f"Missing condition binding for {stage.stage_id}.")
                    if stage.condition and not conditions[stage.condition]:
                        event(stage.stage_id, "skipped")
                        completed[stage.stage_id] = []
                        continue
                    available = input_artifacts + [asset for dep in stage.wait_for for asset in completed[dep]]
                    current[stage.stage_id] = pool.submit(run_stage, stage, available)
                try:
                    for stage_id, future in current.items():
                        completed[stage_id] = future.result()
                except Exception:
                    cancel.set()
                    raise
                for stage in ready:
                    del pending[stage.stage_id]
        produced = {artifact.format for group in completed.values() for artifact in group}
        if set(recipe.output_validation.required_outputs) - produced:
            raise RecipeError("Recipe did not produce every required output format.")
        return completed

    @staticmethod
    def _invoke(driver, work, artifacts, context, outputs, cancel):
        root, entry, seconds = driver
        request = work / "request.json"
        response = work / "response.json"
        request.write_text(json.dumps({
            "contract_version": "1.0", "work_dir": str(work), "context": context,
            "inputs": [{"path": str(a.path), "format": a.format, "sha256": a.sha256} for a in artifacts],
            "expected_formats": outputs,
        }), encoding="utf-8")
        safe_env = {"PATH": os.defpath, "HOME": str(work), "TMPDIR": str(work), "LANG": "C.UTF-8"}
        with (work / "adapter.log").open("wb") as log:
            process = subprocess.Popen(
                [str(entry), "--request", str(request), "--response", str(response)], cwd=root,
                env=safe_env, start_new_session=True, stdout=log, stderr=subprocess.STDOUT,
            )
            deadline = monotonic() + seconds
            while process.poll() is None:
                if monotonic() >= deadline or cancel.wait(0.2):
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait()
                    raise RecipeError("Adapter cancelled or timed out.")
            if process.returncode:
                raise RecipeError("Adapter failed. Review the stage log on the worker.")
        try:
            if response.stat().st_size > 128_000:
                raise ValueError("response too large")
            data = json.loads(response.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise RecipeError("Adapter returned an invalid response.") from None
        return EngineRuntime._artifacts(work, data.get("artifacts", []), outputs)

    @staticmethod
    def _artifacts(work, reported, outputs):
        try:
            result = []
            for item in reported:
                path = (work / item["path"]).resolve(strict=True)
                if not path.is_relative_to(work) or not path.is_file() or not path.stat().st_size:
                    raise ValueError("invalid artifact path")
                if item["format"] not in outputs:
                    raise ValueError("undeclared artifact format")
                with path.open("rb") as body:
                    result.append(EngineArtifact(path, item["format"], file_digest(body, "sha256").hexdigest()))
            if set(outputs) - {item.format for item in result}:
                raise ValueError("missing expected artifacts")
            return result
        except (OSError, KeyError, ValueError, TypeError):
            raise RecipeError("Adapter returned invalid artifacts.") from None
