"""Sample kits built from the template, for the kit's own tests.

The toolkit ships no kit of its own tests' making: these are written into a temporary folder
(a test's ``tmp_path``) when a test needs one. ``demo`` is a tool, a DB-API connection probe
whose driver (``demodb``) a test passes in as a fake; ``gizmo`` is a utility.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from tool_harness import TOOLKIT_DIR, load_path

TEMPLATE_DIR = TOOLKIT_DIR / "template"
sync_common = load_path("kit_samples_sync_common", TEMPLATE_DIR / "sync_common.py")

TOOL_ENV = """\
# Demo connection probe settings. Fill these in after unzipping.

# Host name, or several as h1,h2:5433.
DEMO_HOST=<host>
# Port, default 5432.
DEMO_PORT=
# User to log in as.
DEMO_USER=<user>
# Password. Leave it empty and add --ask to type it instead.
DEMO_PASSWORD=
# Seconds to wait for each connection, default 10.
DEMO_TIMEOUT=

# Set to 1 to always print info / permissions (same as --info / --perms).
SHOW_INFO=
SHOW_PERMISSIONS=
"""

TOOL_PYPROJECT = """\
[project]
name = "kit-{name}"
version = "0.1.0"
requires-python = ">=3.12,<3.13"
dependencies = []

[tool.uv]
package = false

[tool.kit]
title = "Demo connection probe"
summary = "Log in to a demo database, select 1, print the user and its grants."
engine = "demo"
script = "{name}.py"
tags = ["database", "connection", "demo"]
"""

TOOL_HEAD = '''\
"""Demo connection probe.

Logs in to a demo database through the DB-API driver ``demodb``, runs ``select 1`` and, on
request, prints the user and its grants. Run it with::

    uv run {name}.py --all
"""

from __future__ import annotations

'''

TOOL_BODY = """

RULES: tuple[Rule, ...] = (
    (
        r"password authentication failed",
        "AUTH_FAILED",
        EXIT_AUTH,
        "The user or password is wrong.",
        "Check DEMO_USER and DEMO_PASSWORD.",
    ),
    (
        r"database \\S+ does not exist",
        "UNKNOWN_DATABASE",
        EXIT_SETTINGS,
        "The database does not exist.",
        "Check DEMO_HOST.",
    ),
)
DENIED = (r"permission denied",)


def check(ctx: Ctx) -> None:
    env = ctx.env
    env.require("DEMO_HOST", "DEMO_USER")
    host, user = env.get("DEMO_HOST") or "", env.get("DEMO_USER") or ""
    password = env.secret("DEMO_PASSWORD")
    endpoints = parse_endpoints(host, env.port("DEMO_PORT", 5432))
    ctx.report.step("settings", f"{{user}} @ {{host}}")
    check_tcp(endpoints, env.seconds("DEMO_TIMEOUT", 10.0), ctx.report)
    demodb = ctx.driver or require_driver("demodb", "{name}.py")
    host_name, port = endpoints[0]
    conn = demodb.connect(host=host_name, port=port, user=user, password=password)
    ctx.stack.callback(conn.close)
    ctx.report.step("login", user)
    ctx.report.step("select 1", str(sql_value(conn, "select 1")))
    if ctx.show_info:
        ctx.probe(
            ctx.report.info,
            "user",
            lambda: sql_value(conn, "select current_user"),
            denied=DENIED,
            rules=RULES,
        )
    if ctx.show_perms:
        ctx.probe(
            ctx.report.permissions,
            "grants",
            lambda: sql_value(conn, "select grants from demo_grants"),
            denied=DENIED,
            rules=RULES,
        )


def main(
    argv: list[str] | None = None,
    *,
    driver: Any = None,
    environ: MutableMapping[str, str] | None = None,
) -> int:
    return run(
        "Demo connection probe.", check, argv=argv, environ=environ, rules=RULES, driver=driver
    )


if __name__ == "__main__":
    sys.exit(main())
"""

UTILITY_ENV = """\
# Gizmo settings. Every value has a default, so it runs as shipped.

# How many times to repeat each word, default 1.
GIZMO_TIMES=
"""

UTILITY_PYPROJECT = """\
[project]
name = "kit-{name}"
version = "0.1.0"
requires-python = ">=3.12,<3.13"
dependencies = ["psutil>=6,<8"]

[tool.uv]
package = false

[tool.kit]
title = "Gizmo"
summary = "Repeat words, and say how many CPUs this machine has."
engine = "dev"
script = "{name}.py"
kind = "utility"
shape = "oneshot"
tags = ["dev", "sample"]
"""

UTILITY_HEAD = '''\
"""Gizmo.

Repeats the words it is given, and says how many CPUs this machine has. Run it with::

    uv run {name}.py hello world
"""

from __future__ import annotations

'''

UTILITY_BODY = """
EXAMPLES = (("uv run {name}.py hello", "repeat one word"),)
ERRORS = (("NO_WORDS", 2, "No word was given.", "Give at least one word."),)


def work(ctx: Ctx) -> None:
    if not ctx.args.words:
        raise bad_input("NO_WORDS", "No word was given.", "Give at least one word.")
    times = ctx.env.integer("GIZMO_TIMES", 1, 1, 10)
    words = [word for word in ctx.args.words for _ in range(times)]
    ctx.report.say(" ".join(words))
    ctx.report.result["words"] = words


def check_offline(report: Report) -> None:
    report.result["cpus"] = need("psutil").cpu_count()


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("words", nargs="*", help="words to repeat")


def main(argv: list[str] | None = None, environ: MutableMapping[str, str] | None = None) -> int:
    return run(
        "Gizmo: repeat words.",
        work,
        argv=argv,
        environ=environ,
        shape="oneshot",
        add_arguments=add_arguments,
        self_check=check_offline,
    )


if __name__ == "__main__":
    sys.exit(main())
"""

TOOLKIT_README = """\
# A toolkit

## Tools

| Tool | Probes | Also covers |
|---|---|---|
| `demo` | login, `select 1`, user and grants | Demo Cloud |

## Utilities

| Utility | What it does | Shape |
|---|---|---|
| `gizmo` | Repeats words. | oneshot |
"""


def _block(template: str, begin: str, end: str) -> str:
    return sync_common.block((TEMPLATE_DIR / template).read_text(encoding="utf-8"), begin, end)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def write_sample_tool(tools_dir: Path, name: str = "demo") -> Path:
    """A tool folder ``tools_dir/name`` that keeps the folder contract, with a test."""
    folder = tools_dir / name
    block = _block("kit_common.py", sync_common.BEGIN, sync_common.END)
    _write(folder / ".env", TOOL_ENV)
    _write(folder / "pyproject.toml", TOOL_PYPROJECT.format(name=name))
    script = TOOL_HEAD.format(name=name) + block + TOOL_BODY.format(name=name)
    _write(folder / f"{name}.py", script)
    _write(folder / "tests" / f"test_{name}.py", "def test_nothing():\n    pass\n")
    return folder


def write_sample_utility(utils_dir: Path, name: str = "gizmo") -> Path:
    """A utility folder ``utils_dir/name`` that keeps the folder contract, with a test."""
    folder = utils_dir / name
    block = _block("kit_util.py", sync_common.UTIL_BEGIN, sync_common.UTIL_END)
    _write(folder / ".env", UTILITY_ENV)
    _write(folder / "pyproject.toml", UTILITY_PYPROJECT.format(name=name))
    script = UTILITY_HEAD.format(name=name) + block + "\n" + UTILITY_BODY.format(name=name)
    _write(folder / f"{name}.py", script)
    _write(folder / "tests" / f"test_{name}.py", 'def test_no_words():\n    assert "NO_WORDS"\n')
    return folder


def write_sample_toolkit(root: Path) -> Path:
    """A toolkit folder like this one: the template scripts, a README with the kit tables,
    the sample tool in tools/ and the sample utility in utils/."""
    shutil.copytree(TEMPLATE_DIR, root / "template", ignore=shutil.ignore_patterns("__pycache__"))
    _write(root / "README.md", TOOLKIT_README)
    write_sample_tool(root / "tools")
    write_sample_utility(root / "utils")
    return root
