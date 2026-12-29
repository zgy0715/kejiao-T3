import argparse
import platform
import sys
from pathlib import Path

from .config import ROOT, VERSION, configure_logging, load_settings
from .workspace import initialize, missing_folders


def main(argv: list[str] | None = None) -> int:
    from .llm.cli import dispatch, register
    from .graph import cli as graph
    from .research import cli as research
    from .teaching import cli as teaching_content

    parser = argparse.ArgumentParser(prog="python -m kg_pipeline", description="Course graph toolkit")
    parser.add_argument("--version", action="version", version=VERSION)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Create missing local data directories")
    commands.add_parser("doctor", help="Check the local installation without writing data")
    commands.add_parser("schema", help="Print the JSON Schema for all record types")
    validate = commands.add_parser("validate", help="Validate one JSON record or a linked array")
    validate.add_argument("file", type=Path)
    preparation = commands.add_parser("prepare", help="Prepare local materials and a quality report")
    audit = commands.add_parser("audit-chapter", help="Inspect chapter mappings locally without publishing")
    courses = commands.add_parser("audit-courses", help="Inventory every course and candidate teaching range locally")
    teaching = commands.add_parser("audit-teaching", help="Inspect explanation evidence in a verified research package offline")
    teaching.add_argument("directory", type=Path)
    structure = commands.add_parser("audit-structure", help="Inspect structured course materials offline")
    structure.add_argument("--root", type=Path, required=True)
    structure.add_argument("--plan", type=Path, required=True)
    materials = commands.add_parser("materials", help="Register a local chapter reader without publishing a graph")
    materials.add_argument("--media", type=Path)
    for command in (audit, materials):
        command.add_argument("--course", required=True)
        command.add_argument("--chapter", required=True, help="Chapter slug from the preparation plan")
    for command in (preparation, audit, courses, materials):
        command.add_argument("--root", type=Path, default=ROOT.parent)
        command.add_argument("--plan", type=Path, help="Local JSON plan with course and segment mappings")
    register(commands)
    graph.register(commands)
    research.register(commands)
    teaching_content.register(commands)
    publish = commands.add_parser("publish", help="Verify and publish an offline research package")
    publish.add_argument("directory", type=Path)
    publish.add_argument("--review", type=Path)
    publish.add_argument("--media", type=Path)
    commands.add_parser("releases", help="List current releases")
    pilots = commands.add_parser("pilots", help="Register verified extraction ledgers for local inspection")
    pilots.add_argument("directory", type=Path)
    pilots.add_argument("--config", type=Path, required=True)
    pilots.add_argument("--versions", nargs="+", choices=("graph-1","graph-2","graph-3","graph-4","graph-5"), required=True)
    commands.add_parser("archive", help="Index local MVP display graphs for browsing only").add_argument("directory", type=Path)
    commands.add_parser("course-map", help="Validate and register a local course map index").add_argument("index", type=Path)
    commands.add_parser("web-demo", help="Publish the synthetic search lesson").add_argument("--media", type=Path)
    args = parser.parse_args(argv)

    if args.command in {"schema", "validate"}:
        from .contracts.cli import check_file, print_schema

        return print_schema() if args.command == "schema" else check_file(args.file)

    try:
        if args.command == "audit-structure":
            import json
            from .preparation.structured.audit import audit_structure

            report = audit_structure(args.root, args.plan)
            print(json.dumps(report, ensure_ascii=False, separators=(",", ":")))
            return 1 if report["summary"]["file_status"].get("failed") else 0
        if args.command == "audit-teaching":
            import json
            from .teaching import audit_teaching

            print(json.dumps(audit_teaching(args.directory), ensure_ascii=False, indent=2))
            return 0
        settings = load_settings()
        configure_logging(settings)
        if args.command == "pilots":
            import json
            from .graph.pilot import register as register_trials
            from .llm import Config
            from .llm.cli import read

            config = Config.model_validate(read(args.config))
            configs = [config.model_copy(update={"prompt_version": v}) for v in args.versions]
            bundle, offsets = graph.prepared(args.directory)
            print(json.dumps(register_trials(settings.data_dir, args.directory, bundle, offsets, configs)))
            return 0
        if args.command == "archive":
            import json
            from .portal.archive import register as index_archive

            print(json.dumps(index_archive(settings.data_dir, args.directory), ensure_ascii=False))
            return 0
        if args.command == "course-map":
            import json
            from .portal.course_map import register as register_map

            print(json.dumps(register_map(settings.data_dir, args.index), ensure_ascii=False))
            return 0
        if args.command == "web-demo":
            import json
            from .portal.demo import demo
            print(json.dumps(demo(settings.data_dir, args.media)))
            return 0
        if args.command in {"publish", "releases"}:
            import json
            from .portal.release import current, publish
            root = settings.data_dir / "releases"
            result = (publish(root, args.directory, args.review, args.media) if args.command == "publish"
                      else [bundle["release"] for bundle in current(root)])
            print(json.dumps(result, ensure_ascii=False))
            return 0
        if args.command == "research":
            return research.dispatch(args, settings.data_dir)
        if args.command == "teaching-content":
            return teaching_content.dispatch(args,settings.data_dir)
        if args.command == "graph":
            return graph.dispatch(args, settings.data_dir)
        if args.command == "llm":
            return dispatch(args, settings.data_dir)
        if args.command in {"prepare", "audit-chapter", "audit-courses", "materials"}:
            from .preparation.pipeline import prepare

            plan = args.plan or settings.data_dir / "manifests" / "prepare.local.json"
            if args.command == "materials":
                import json
                from .portal.materials import prepare_reader

                result = prepare_reader(settings.data_dir, args.root, plan, args.course, args.chapter, args.media)
                print(json.dumps(result))
                return 0
            if args.command == "audit-chapter":
                import json
                from .preparation.audit import audit_chapter

                result = audit_chapter(settings.data_dir, args.root, plan, args.course, args.chapter)
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0
            if args.command == "audit-courses":
                import json
                from .preparation.audit import audit_courses

                print(json.dumps(audit_courses(settings.data_dir, args.root, plan), ensure_ascii=False, indent=2))
                return 0
            return prepare(args.root, plan, settings.data_dir)
        if args.command == "init":
            initialize(settings.data_dir)
            print(f"Data directories ready: {settings.data_dir}")
            return 0

        print(f"kejiao-t3 {VERSION} | Python {platform.python_version()}")
        print(f"Data: {settings.data_dir}")
        missing = missing_folders(settings.data_dir)
        frontend = (ROOT / "webapp/dist/index.html").is_file()
        print(f"Web build: {'ready' if frontend else 'missing (npm run build in webapp)'}")
        if missing:
            print(f"Missing: {', '.join(missing)} (run python -m kg_pipeline init)")
        else:
            print("Data directories: ready")
        print(f"Local URL: http://127.0.0.1:{settings.port}")
        return 1 if missing or not frontend else 0
    except (ValueError, OSError) as error:
        print(f"Configuration or filesystem error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
