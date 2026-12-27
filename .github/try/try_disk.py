"""What SQLite and the disk take under $TMPDIR."""

import os
import shutil
import sqlite3
import tempfile
import time

top = tempfile.mkdtemp()
took = {}


def timed(name, times, work):
    began = time.perf_counter()
    for at in range(times):
        work(at)
    took[name] = (time.perf_counter() - began) / times * 1e6


def make(at):
    with open(f"{top}/f{at}", "wb") as out:
        out.write(b"x" * 100)


def opened(at):
    con = sqlite3.connect(f"{top}/a.sqlite", autocommit=True)
    con.execute("PRAGMA synchronous = OFF")
    con.execute("SELECT * FROM t").fetchall()
    con.close()


def written(at):
    con = sqlite3.connect(f"{top}/a.sqlite", autocommit=True)
    con.execute("PRAGMA synchronous = OFF")
    con.execute("INSERT INTO t VALUES (1)")
    con.close()


def full(at):
    con = sqlite3.connect(f"{top}/b.sqlite", autocommit=True)
    con.execute("PRAGMA synchronous = FULL")
    con.execute("INSERT INTO t VALUES (1)")
    con.close()


for name in "ab":
    con = sqlite3.connect(f"{top}/{name}.sqlite", autocommit=True)
    con.execute("PRAGMA journal_mode = WAL")
    con.execute("CREATE TABLE t (n)")
    con.close()
timed("make a file", 2000, make)
timed("delete it", 2000, lambda at: os.unlink(f"{top}/f{at}"))
timed("open, read, close a WAL catalog", 1000, opened)
timed("open, write, close it", 1000, written)
timed("the same with synchronous=FULL", 300, full)
shutil.rmtree(top)
print(os.environ.get("TMPDIR"), sqlite3.sqlite_version, {k: f"{v:.0f} us" for k, v in took.items()})
