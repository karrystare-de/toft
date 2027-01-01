"""What IPython reads as a kernel of main's Python starts: toft's install puts it in
`.venv/etc/ipython/` (pyproject.toml). A kernel that toft gave a file for its history
(`toft.core.jupyter.HISTORY_VARIABLE`) keeps there what is typed in its cells, any other where it
did before. The person's own profile is read after it, and what that says counts.

No kernel stops for want of the file: its folder is made when it is missing (in a level that was
just restored), and given a `Path`, IPython itself goes on without one that it can't open. One that
is damaged, or that another program holds, ends a kernel all the same: IPython goes to move it away,
and Windows moves no file that is open, which it is, in IPython itself. So it is looked at first."""

import os

c = get_config()  # type: ignore[name-defined]  # noqa: F821  # IPython gives it

WAIT_S = 2.0  # for another kernel that writes in it just then


def usable(file):
    """`file`, or `:memory:` where this kernel can't write in it; a damaged one is put aside."""
    import sqlite3
    from contextlib import closing

    if not file.is_file():
        return file
    if not os.access(file, os.W_OK):  # IPython goes on in memory then, and says nothing
        return in_memory(file, "is read-only")
    try:
        with closing(sqlite3.connect(file, timeout=WAIT_S, isolation_level=None)) as con:
            con.execute("BEGIN IMMEDIATE")  # as whoever writes, which a kernel does as it starts
            tables = con.execute("SELECT name FROM sqlite_schema WHERE type = 'table'").fetchall()
            for (table,) in tables:  # its end, where the next row goes: that takes no time
                con.execute(f'SELECT * FROM "{table}" ORDER BY rowid DESC LIMIT 1').fetchall()
            (page,) = con.execute("PRAGMA page_size").fetchone()
            whole = file.stat().st_size % page == 0  # SQLite reads a last page that is cut
        if whole:
            return file
    except sqlite3.DatabaseError as exc:
        if exc.sqlite_errorcode & 0xFF not in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
            return in_memory(file, f"can't be written to now ({exc})")
    try:
        aside = put_aside(file)
    except FileNotFoundError:  # another kernel did it just now
        return file
    except OSError as exc:
        return in_memory(file, f"is damaged, and can't be put aside ({exc.strerror})")
    say(f"{file.name} is damaged. It is {aside.name} now, and a new one begins: {file.parent}")
    return file


def put_aside(file):
    """Give the file another name, with the day in it, and what SQLite keeps beside it too."""
    from datetime import date
    from itertools import count

    name = f"{file.stem}-damaged-{date.today()}"  # noqa: TID251  # toft is not imported here
    names = (name if n == 1 else f"{name}-{n}" for n in count(1))
    aside = next(at for one in names if not (at := file.with_name(one + file.suffix)).exists())
    file.rename(aside)
    for more in ("-journal", "-wal", "-shm"):
        if os.path.exists(f"{file}{more}"):
            os.replace(f"{file}{more}", f"{aside}{more}")
    return aside


def in_memory(file, why):
    say(f"{file} {why}: this kernel keeps what is typed in it until it ends, and no longer")
    return ":memory:"


def say(what):
    """In the kernel's own output: JupyterLab's log, or VS Code's "Jupyter" output."""
    import sys

    print(f"toft: the history of what is typed in this level's notebooks: {what}", file=sys.stderr)


if history := os.environ.get("TOFT_IPYTHON_HISTORY"):
    from toft.core.paths import in_private_folder  # here: any other kernel starts without toft

    at = in_private_folder(history)
    try:
        c.HistoryManager.hist_file = usable(at)
    except Exception as exc:  # whatever is wrong with it, no kernel ends for it
        c.HistoryManager.hist_file = in_memory(at, f"can't be used ({type(exc).__name__})")
