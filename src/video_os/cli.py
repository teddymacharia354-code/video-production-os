"""Command line interface for local catalogue and compatibility operations."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from video_os.config import Settings, load_dotenv
from video_os.container import Container


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(prog="video-os", description="Video OS catalogue and compatibility CLI (local/mock mode)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_seed = sub.add_parser("seed", help="initialise the database and load seed catalogue, adapters, channels and recipes")
    p_seed.add_argument("--reset", action="store_true", help="overwrite existing seed rows")

    p_serve = sub.add_parser("serve", help="start the local API and dashboard")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)

    p_worker = sub.add_parser("worker", help="process the bounded CPU production queue")
    p_worker.add_argument("--once", action="store_true")

    p_export = sub.add_parser("export", help="write the machine-readable catalogue export")
    p_export.add_argument("--out", default="exports/catalogue.json")

    p_compat = sub.add_parser("compat", help="directional compatibility between two engines")
    p_compat.add_argument("source")
    p_compat.add_argument("target")
    p_compat.add_argument("--personal", action="store_true", help="use non-commercial licence context")

    p_recipe = sub.add_parser("recipe", help="recipe commands")
    recipe_sub = p_recipe.add_subparsers(dest="recipe_command", required=True)
    recipe_sub.add_parser("list")
    rv = recipe_sub.add_parser("validate")
    rv.add_argument("recipe_id")
    run = recipe_sub.add_parser("run-installed", help="run an approved engine recipe on a dedicated worker")
    run.add_argument("recipe_id")
    run.add_argument("--approved", action="store_true", required=True)
    run.add_argument("--engine-root", type=Path, required=True)
    run.add_argument("--work", type=Path, required=True)
    run.add_argument("--inputs", type=Path, required=True, help="JSON document with inputs, context and conditions")

    p_query = sub.add_parser("engines", help="list or query engines")
    p_query.add_argument("--capability")
    p_query.add_argument("--lifecycle")
    p_query.add_argument("--installed", action="store_true")
    p_query.add_argument("--no-mock", action="store_true")

    p_graph = sub.add_parser("graph", help="graph commands")
    graph_sub = p_graph.add_subparsers(dest="graph_command", required=True)
    graph_sub.add_parser("sync")
    graph_sub.add_parser("export")
    graph_sub.add_parser("sync-aura", help="explicitly sync to an existing configured Aura database")

    p_status = sub.add_parser("status", help="show catalogue, adapter and recipe counts")

    args = parser.parse_args(argv)
    settings = Settings.from_env()
    if args.command == "serve" and args.host not in {"127.0.0.1", "::1", "localhost"} and not settings.secure_deployment:
        parser.error("Non-loopback binding requires VIDEO_OS_SECURE_DEPLOYMENT")
    container = Container(settings, bootstrap=args.command != "worker")

    if args.command == "worker":
        import time

        if not settings.allow_local_execution:
            parser.error("This deployment has disabled bounded CPU execution")
        while True:
            processed = container.production.work_once()
            if args.once:
                return 0
            if not processed:
                time.sleep(2)


    if args.command == "seed":
        _print(container.bootstrap(reset=args.reset))
        return 0
    if args.command == "serve":
        import uvicorn

        from video_os.api import create_app

        uvicorn.run(create_app(container=container), host=args.host, port=args.port)
        return 0
    if args.command == "export":
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(container.catalogue_export(), indent=1), encoding="utf-8")
        print(f"wrote {out}")
        return 0
    if args.command == "compat":
        try:
            a = container.registry.get(args.source)
            b = container.registry.get(args.target)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        from video_os.core.compatibility import CompatibilityContext

        res = container.compatibility.evaluate(a, b, CompatibilityContext(commercial_use=not args.personal))
        _print(res.model_dump(mode="json"))
        return 0
    if args.command == "recipe":
        if args.recipe_command == "list":
            _print(container.recipes.list())
            return 0
        if args.recipe_command == "run-installed":
            from video_os.core.archive import digest
            from video_os.core.engine_runtime import EngineArtifact, EngineRuntime

            recipe = container.recipes.get(args.recipe_id)
            validation = container.recipes.validate(args.recipe_id)
            if not validation.valid:
                print("Recipe validation failed: " + " | ".join(validation.errors), file=sys.stderr)
                return 2
            document = json.loads(args.inputs.read_text(encoding="utf-8"))
            inputs = []
            for row in document.get("inputs", []):
                path = (args.inputs.parent / row["path"]).resolve(strict=True)
                inputs.append(EngineArtifact(path, row["format"], digest(path)))
            runtime = EngineRuntime(args.engine_root, container.registry, args.work)
            results = runtime.run(recipe, inputs, document.get("context", {}), approved=args.approved,
                                  conditions=document.get("conditions"), event=lambda *state: print(*state, file=sys.stderr))
            _print({stage: [vars(artifact) for artifact in artifacts] for stage, artifacts in results.items()})
            return 0
        try:
            _print(container.recipes.validate(args.recipe_id).model_dump(mode="json"))
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        return 0
    if args.command == "engines":
        from video_os.core.manifest import LifecycleStatus

        engines = container.registry.list(
            capability=args.capability,
            lifecycle=LifecycleStatus(args.lifecycle) if args.lifecycle else None,
            installed=True if args.installed else None,
        )
        if args.no_mock:
            engines = [e for e in engines if not e.engine_id.startswith("mock_")]
        _print([e.level1_compact() for e in engines])
        return 0
    if args.command == "graph":
        if args.graph_command == "sync":
            _print(container.refresh_graph())
        elif args.graph_command == "sync-aura":
            from video_os.core.aura import sync_projection
            from video_os.core.graph import GraphNotConfiguredError

            try:
                _print(sync_projection(settings, container.graph.export()))
            except GraphNotConfiguredError as exc:
                print(str(exc), file=sys.stderr)
                return 1
        else:
            _print(container.graph.export())
        return 0
    if args.command == "status":
        _print({
            "engines": len(container.registry.list()),
            "catalogue_engines": len([e for e in container.registry.list() if not e.engine_id.startswith("mock_")]),
            "capabilities": len(container.taxonomy.list()),
            "adapters": len(container.adapters.list()),
            "recipes": len(container.recipes.all()),
            "channels": len(container.channels.list()),
            "graph": container.graph.status()["stats"],
        })
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
