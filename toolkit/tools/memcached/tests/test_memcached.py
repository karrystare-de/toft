"""Memcached tool tests."""

from __future__ import annotations

import pytest

from tool_checks import (
    NS,
    SECRET,
    assert_warned,
    error_rule_case,
    expect,
    items,
    leak_case,
    leaky_errors,
    run,
    steps,
    untried_codes,
)
from tool_harness import load_script

memcached = load_script("memcached")
MC_ENV = {"MEMCACHED_HOST": "mc1,mc2:11212"}


def mc_driver(error=None, store_ok=True, delete_error=None, auth_required=False):
    """A fake pymemcache. With ``auth_required`` it acts like memcached -Y: every command but
    "set" is refused until a set of "user password" logs in (and stores nothing)."""
    calls = []
    stores = []

    class Client:
        def __init__(self, server, **kwargs):
            calls.append(("client", server, kwargs.get("tls_context") is not None))
            self.store = {}
            stores.append(self.store)
            self.logged_in = not auth_required

        def version(self):
            calls.append(("version",))
            if error:
                raise error
            if not self.logged_in:
                raise RuntimeError("MemcacheClientError: b'unauthenticated'")
            return b"1.6.29"

        def set(self, key, value, expire=0, noreply=True):
            calls.append(("set", key, value))
            if error:
                raise error
            if not self.logged_in:
                self.logged_in = True
                return True
            self.store[key] = value
            return store_ok

        def get(self, key):
            return self.store.get(key)

        def delete(self, key, noreply=True):
            calls.append(("delete", key))
            if delete_error:
                raise delete_error

        def stats(self):
            if error:
                raise error
            return {
                b"version": b"1.6.29",
                b"curr_items": b"5",
                b"limit_maxbytes": b"67108864",
                b"bytes": b"1048576",
                b"get_hits": b"3",
                b"get_misses": b"1",
            }

        def close(self):
            pass

    return NS(Client=Client, calls=calls, stores=stores)


def test_memcached_each_server_stats_and_write(monkeypatch, tmp_path):
    driver = mc_driver()
    env = MC_ENV | {"MEMCACHED_WRITE_TEST": "1"}
    got, data = run(memcached, env, driver, monkeypatch, tmp_path, "--info")
    assert got == 0, data
    assert "memcached 1.6.29, 5 items, wrote and deleted toft-kit:" in steps(data)["mc2:11212"]
    info = items(data, "info")
    assert info["mc1:11211 hit_rate"] == "75.0%"
    assert info["mc1:11211 memory"] == "1.0 of 64 MB"


def test_memcached_login_is_sent_when_the_server_asks_for_it(monkeypatch, tmp_path):
    driver = mc_driver(auth_required=True)
    env = {"MEMCACHED_HOST": "mc1", "MEMCACHED_USER": "kit", "MEMCACHED_PASSWORD": SECRET}
    got, data = run(memcached, env, driver, monkeypatch, tmp_path)
    assert got == 0, data
    assert driver.calls[1:3] == [("version",), ("set", "toft-kit-auth", f"kit {SECRET}".encode())]
    assert driver.stores == [{}]


def test_memcached_never_stores_the_password_on_a_server_without_login(monkeypatch, tmp_path):
    driver = mc_driver()  # no -Y: a "set" of "user password" would be a real key
    env = {"MEMCACHED_HOST": "mc1", "MEMCACHED_USER": "kit", "MEMCACHED_PASSWORD": SECRET}
    got, data = run(memcached, env, driver, monkeypatch, tmp_path, "--all")
    assert got == 0, data
    assert not [c for c in driver.calls if c[0] in ("set", "delete")]
    assert driver.stores == [{}]
    assert any("PASSWORD were not sent" in w for w in data["warnings"])


@pytest.mark.parametrize(
    ("error", "code", "exit_code"),
    [
        (RuntimeError("b'authentication failure'"), "AUTH_FAILED", 3),
        (RuntimeError("b'unauthenticated'"), "AUTH_REQUIRED", 3),
        (RuntimeError("MemcacheUnexpectedCloseError"), "CONNECTION_CLOSED", 1),
    ],
)
def test_memcached_errors(error, code, exit_code, monkeypatch, tmp_path):
    env = {"MEMCACHED_HOST": "mc1", "MEMCACHED_USER": "kit", "MEMCACHED_PASSWORD": SECRET}
    got, data = run(memcached, env, mc_driver(error), monkeypatch, tmp_path)
    expect(got, data, code, exit_code)


def test_memcached_needs_user_and_password(monkeypatch, tmp_path):
    env = {"MEMCACHED_HOST": "mc1", "MEMCACHED_USER": "kit"}
    got, data = run(memcached, env, mc_driver(), monkeypatch, tmp_path)
    expect(got, data, "MISSING_SETTING", 2)


LOGIN_ENV = {"MEMCACHED_HOST": "mc1", "MEMCACHED_USER": "kit", "MEMCACHED_PASSWORD": SECRET}


def test_memcached_writes_nothing_by_default(monkeypatch, tmp_path):
    driver = mc_driver()
    got, data = run(memcached, MC_ENV, driver, monkeypatch, tmp_path, "--all")
    assert got == 0, data
    assert not [c for c in driver.calls if c[0] in ("set", "delete")]


def test_memcached_a_failed_delete_names_the_key_left(monkeypatch, tmp_path):
    driver = mc_driver(delete_error=RuntimeError("MemcacheServerError: b'busy'"))
    env = {"MEMCACHED_HOST": "mc1", "MEMCACHED_WRITE_TEST": "1"}
    got, data = run(memcached, env, driver, monkeypatch, tmp_path)
    assert got == 0, data
    key = next(c[1] for c in driver.calls if c[0] == "set")
    assert steps(data)["mc1:11211"].endswith(f"wrote {key}, could not delete it")
    assert_warned(data, key, "busy", "It expires within 60 s.")


RULE_CASES = [
    ("b'authentication failure'", "AUTH_FAILED", 3),
    ("b'unauthenticated'", "AUTH_REQUIRED", 3),
    ("MemcacheUnexpectedCloseError", "CONNECTION_CLOSED", 1),
    ("MemcacheServerError: b'SERVER_ERROR out of memory storing object'", "OUT_OF_MEMORY", 1),
]


@pytest.mark.parametrize(("text", "code", "exit_code"), RULE_CASES)
def test_memcached_rules(text, code, exit_code, monkeypatch, tmp_path):
    error_rule_case(memcached, LOGIN_ENV, mc_driver, text, code, exit_code, monkeypatch, tmp_path)


def test_every_rule_code_is_tried():
    assert untried_codes(memcached, RULE_CASES) == []


@pytest.mark.parametrize("text", leaky_errors())
def test_a_secret_in_a_url_or_connection_string_is_scrubbed(text, monkeypatch, tmp_path):
    leak_case(memcached, LOGIN_ENV, mc_driver, text, monkeypatch, tmp_path)
