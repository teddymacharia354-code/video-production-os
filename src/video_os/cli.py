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

    p_query = sub.add_parser("engines", help="list or query engines")
    p_query.add_argument("--capability")
    p_query.add_argument("--lifecycle")
    p_query.add_argument("--installed", action="store_true")
    p_query.add_argument("--no-mock", action="store_true")

    p_graph = sub.add_parser("graph", help="graph commands")
    graph_sub = p_graph.add_subparsers(dest="graph_command", required=True)
    graph_sub.add_parser("sync")
    graph_sub.add_parser("export")

    p_status = sub.add_parser("status", help="show catalogue, adapter and recipe counts")

    args = parser.parse_args(argv)
    settings = Settings.from_env()
    container = Container(settings)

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
