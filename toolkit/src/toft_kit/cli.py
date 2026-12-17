"""``kit``: list, show, bundle and verify the instant toolkit's kits.

Human output by default; ``--json`` prints one JSON document on stdout. Exit codes: 0 ok,
1 failure while working (for example a download), 2 invalid input.
"""

from __future__ import annotations

import argparse
import functools
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from toft_kit import __version__, api
from toft_kit.bundle import MODES, TARGETS
from toft_kit.errors import InvalidInput, KitError
from toft_kit.kinds import Kind

JSON_HELP = "print JSON on stdout"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kit", description="The instant toolkit's kits.")
    parser.add_argument("--version", action="version", version=f"kit {__version__}")
    parser.add_argument("--json", action="store_true", help=JSON_HELP)
    parser.add_argument("--kits-dir", type=Path, help="read kits from this one folder")
    # --json after the command too (`kit list --json`). SUPPRESS keeps a --json given before
    # the command when the command's own is not given.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help=JSON_HELP)
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    add = functools.partial(sub.add_parser, parents=[common])

    ls = add("list", help="list the tools and utilities")
    ls.add_argument("--tag", help="only kits with this tag (database, messaging...)")
    ls.add_argument("--engine", help="only kits for this engine")
    ls.add_argument("--kind", choices=list(Kind), help="only connection probes, or only utilities")

    show = add("show", help="a kit's details, settings and run commands")
    show.add_argument("name")
    show.add_argument("--file", help="print one of the kit's files")

    bundle = add("bundle", help="write kits' zips to ./dist")
    bundle.add_argument("names", nargs="*", metavar="name")
    bundle.add_argument("--all", action="store_true", help="every tool and utility")
    bundle.add_argument(
        "--kind", choices=list(Kind), help="with --all: only tools, or only utilities"
    )
    bundle.add_argument("--mode", choices=MODES, default="slim", help="default: slim")
    bundle.add_argument("--target", choices=TARGETS, help="default: this machine")
    bundle.add_argument("--out", type=Path, help="output folder (default: ./dist)")
    bundle.add_argument("--force", action="store_true", help="replace an existing zip")
    bundle.add_argument(
        "--with-client", action="store_true", help="package mode: add Oracle Instant Client"
    )

    verify = add("verify", help="check a bundled zip: checksum, settings, staleness")
    verify.add_argument("zip", type=Path)

    cache = add("cache", help="show or clean the download cache")
    cache.add_argument("action", nargs="?", choices=("list", "clean"), default="list")
    cache.add_argument("--what", choices=("all", *api.CACHE_PARTS), default="all")

    doctor = add("doctor", help="check what bundling needs (uv, cache, network)")
    doctor.add_argument("--offline", action="store_true", help="skip the network checks")
    return parser


def _print_list(data: dict[str, Any]) -> None:
    kits = data["kits"]
    width = max((len(kit["name"]) for kit in kits), default=4)
    for kit in kits:
        print(f"{kit['name']:<{width}}  {kit['kind']:<7}  {kit['engine']:<8}  {kit['summary']}")
    if not kits:
        print("no kits found")
    for problem in data.get("problems", []):
        print(f"warning: {problem['code']}: {problem['message']}", file=sys.stderr)
        print(f"  hint: {problem['hint']}", file=sys.stderr)
    print(f"(from {data['source']['path']}, {data['source']['origin']})", file=sys.stderr)


def _print_show(data: dict[str, Any]) -> None:
    if "content" in data:
        sys.stdout.write(data["content"])
        return
    print(f"{data['name']}: {data['title']}")
    print(f"  {data['summary']}")
    kind = data["kind"] + (f" ({data['shape']})" if data.get("shape") else "")
    print(f"  kind: {kind}")
    print(f"  engine: {data['engine']}   dependencies: {', '.join(data['dependencies']) or '-'}")
    print(f"  files: {', '.join(data['files'])}")
    source, prov = data["source"], data["provenance"]
    commit = (prov["commit"] or "")[:12] or "not in Git"
    state = ", uncommitted changes" if prov["dirty"] else ""
    print(f"  from: {source['path']} ({source['origin']}), commit {commit}{state}")
    print("\nSettings (.env)")
    for entry in data["env"]:
        comment = f"  # {entry['comment']}" if entry["comment"] else ""
        print(f"  {entry['key']}{comment}")
    run = data["run"]
    print("\nRun after unzipping")
    print(f"  slim:    {run['slim']}")
    for mode in ("box", "package"):
        print(f"  {mode + ':':<8} {run[mode]['linux']} (Linux), {run[mode]['windows']} (Windows)")
    if data["client"]:
        print("  package mode can add Oracle Instant Client with --with-client")


def _print_bundle(data: dict[str, Any]) -> None:
    for warning in data["warnings"]:
        print(f"warning: {warning}", file=sys.stderr)
    print(f"wrote {data['path']} ({data['files']} files, {data['bytes']:,} bytes)")
    print(f"  sha256 {data['sha256']} (also in {Path(data['path']).name}.sha256)")
    print(f"run: unzip it, fill in .env, then {data['run_command']}")


def _print_bundle_many(data: dict[str, Any]) -> None:
    for result in data["results"]:
        _print_bundle(result)
    for error in data["errors"]:
        print(f"kit: error: {error['kit']}: {error['code']}: {error['message']}", file=sys.stderr)
        print(f"  hint: {error['hint']}", file=sys.stderr)
    print(f"{len(data['results'])} written, {len(data['errors'])} failed")


def _print_verify(data: dict[str, Any]) -> None:
    built = f"commit {(data['commit'] or 'unknown')[:12]}" + (", dirty" if data["dirty"] else "")
    target = f"/{data['target']}" if data["target"] else ""
    print(f"{data['kit']} {data['mode']}{target}, {built}, toft-kit {data['kit_version']}")
    checksum = {True: "matches", False: "DOES NOT MATCH", None: "no .sha256 file"}
    print(f"  checksum: {checksum[data['checksum_ok']]}")
    stale = {True: "STALE", False: "same as the source", None: "kit not in this source"}
    print(f"  source:   {stale[data['stale']]}")
    for problem in data["problems"]:
        print(f"problem: {problem}", file=sys.stderr)
    print("ok" if data["ok"] else "not ok")


def _print_cache(data: dict[str, Any]) -> None:
    if "removed" in data:
        print(f"removed {data['removed']} from {data['path']} ({data['bytes']:,} bytes)")
        return
    print(f"{data['path']} ({data['bytes']:,} bytes)")
    for part in data["parts"]:
        entries = ", ".join(part["entries"]) or "-"
        print(f"  {part['name']:<14} {part['bytes']:>14,}  {entries}")


def _print_doctor(data: dict[str, Any]) -> None:
    for check in data["checks"]:
        print(f"[{check['status']}] {check['name']}: {check['detail']}")


def utf8_streams() -> None:
    """Redirected output on Windows uses the ANSI code page, which cannot hold the Vietnamese
    and other text in kit summaries; switch stdout and stderr to UTF-8, which holds anything."""
    for stream in (sys.stdout, sys.stderr):
        encoding = (getattr(stream, "encoding", "") or "").lower().replace("-", "")
        if encoding != "utf8" and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    utf8_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help(sys.stderr)
        return 2
    progress = None if args.json else (lambda message: print(message, file=sys.stderr))
    try:
        failed = False
        if args.command == "list":
            data = api.list_kits(
                kits_dir=args.kits_dir, tag=args.tag, engine=args.engine, kind=args.kind
            )
            printer = _print_list
        elif args.command == "show":
            data = api.show_kit(args.name, file=args.file, kits_dir=args.kits_dir)
            printer = _print_show
        elif args.command == "verify":
            data = api.verify_zip(args.zip, kits_dir=args.kits_dir)
            printer, failed = _print_verify, not data["ok"]
        elif args.command == "cache":
            data = api.cache_clean(args.what) if args.action == "clean" else api.cache_info()
            printer = _print_cache
        elif args.command == "doctor":
            data = api.doctor(kits_dir=args.kits_dir, network=not args.offline)
            printer, failed = _print_doctor, not data["ok"]
        else:
            if args.kind and not args.all:
                raise InvalidInput(
                    "BAD_KIND", "--kind goes with --all", hint="Add --all, or drop --kind."
                )
            options = {
                "mode": args.mode,
                "target": args.target,
                "out_dir": args.out,
                "force": args.force,
                "with_client": args.with_client,
                "kits_dir": args.kits_dir,
                "progress": progress,
            }
            if len(args.names) == 1 and not args.all:
                data = api.bundle_kit(args.names[0], **options)
                printer = _print_bundle
            else:
                data = api.bundle_kits(args.names, all_kits=args.all, kind=args.kind, **options)
                printer, failed = _print_bundle_many, bool(data["errors"])
    except KitError as exc:
        if args.json:
            print(json.dumps({"error": exc.to_dict()}))
        else:
            print(f"kit: error: {exc.code}: {exc.message}", file=sys.stderr)
            print(f"  hint: {exc.hint}", file=sys.stderr)
        return exc.exit_code
    except Exception as exc:  # noqa: BLE001 - never a traceback, never details
        hint = "This is a bug in kit; report it with the command you ran."
        if args.json:
            error = {"code": "UNEXPECTED", "message": type(exc).__name__, "hint": hint}
            print(json.dumps({"error": error}))
        else:
            print(f"kit: error: UNEXPECTED: {type(exc).__name__}", file=sys.stderr)
            print(f"  hint: {hint}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        printer(data)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
