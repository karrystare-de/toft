from __future__ import annotations

import json
import socket
import subprocess
import sys
import time

import pytest

from ports import closed_port
from tool_harness import load_util, run_util

np = load_util("netpath")

LINUX_PING = """PING admin.corp (10.0.0.1) 56(84) bytes of data.
64 bytes from admin.corp (10.0.0.1): icmp_seq=1 ttl=63 time=1.00 ms
64 bytes from admin.corp (10.0.0.1): icmp_seq=2 ttl=63 time=3.00 ms
64 bytes from admin.corp (10.0.0.1): icmp_seq=4 ttl=63 time=2.00 ms

--- admin.corp ping statistics ---
4 packets transmitted, 3 received, 25% packet loss, time 3004ms
rtt min/avg/max/mdev = 1.000/2.000/3.000/0.816 ms
"""

WINDOWS_PING = """Pinging 10.0.0.1 with 32 bytes of data:
Reply from 10.0.0.1: bytes=32 time<1ms TTL=128
Reply from 10.0.0.1: bytes=32 time=12ms TTL=128

Ping statistics for 10.0.0.1:
    Packets: Sent = 2, Received = 2, Lost = 0 (0% loss),
Approximate round trip times in milli-seconds:
    Minimum = 0ms, Maximum = 12ms, Average = 6ms
"""

TRACEPATH = """ 1?: [LOCALHOST]                      pmtu 1500
 1:  10.0.0.1                                              0.512ms
 1:  10.0.0.1                                              0.400ms
 2:  no reply
 3:  172.16.4.9                                            4.100ms pmtu 1400
 4:  10.9.9.9                                              5.000ms reached
     Resume: pmtu 1400 hops 4 back 4
"""

TRACERT = """Tracing route to 10.9.9.9 over a maximum of 20 hops

  1    <1 ms    <1 ms    <1 ms  10.0.0.1
  2     *        *        *     Request timed out.
  3     4 ms     4 ms     5 ms  10.9.9.9

Trace complete.
"""


@pytest.fixture(autouse=True)
def _no_env(monkeypatch, tmp_path):
    monkeypatch.setattr(np, "DEFAULT_ENV", tmp_path / "none")


def test_linux_ping_is_parsed_even_for_a_host_named_admin():
    times = np.parse_ping(LINUX_PING)
    assert times == [1.0, 3.0, 2.0]
    row = np.summarize(times, 4)
    assert row["loss_pct"] == 25.0 and row["avg_ms"] == 2.0 and row["jitter_ms"] == 1.5


def test_windows_ping_is_parsed():
    assert np.parse_ping(WINDOWS_PING) == [1.0, 12.0]


def test_tracepath_hops_and_mtu():
    hops, mtu = np.parse_trace(TRACEPATH)
    assert [h["hop"] for h in hops] == [1, 2, 3, 4]
    assert hops[0] == {"hop": 1, "address": "10.0.0.1", "ms": 0.512}
    assert hops[1]["address"] is None
    assert mtu == 1400


def test_tracert_hops():
    hops, mtu = np.parse_trace(TRACERT)
    assert [(h["hop"], h["address"]) for h in hops] == [
        (1, "10.0.0.1"),
        (2, None),
        (3, "10.9.9.9"),
    ]
    assert mtu is None


@pytest.fixture
def listening():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(16)
    yield server.getsockname()[1]
    server.close()


def fake_commands(monkeypatch, outputs):
    calls = []

    def fake(argv, timeout):
        calls.append(argv)
        return outputs.get(argv[0])

    monkeypatch.setattr(np, "run_command", fake)
    return calls


def test_full_run_with_ping_trace_and_tcp(monkeypatch, listening, capsys):
    monkeypatch.setattr(np, "SYSTEM", "posix")
    fake_commands(monkeypatch, {"ping": LINUX_PING, "tracepath": TRACEPATH})
    code, data, _ = run_util(
        np, ["127.0.0.1", "--port", str(listening), "--count", "4"], {}, capsys
    )
    assert code == 0
    result = data["result"]
    assert result["ping"]["received"] == 3
    assert result["tcp"]["received"] == 4 and result["tcp"]["port"] == listening
    assert result["trace"]["command"] == "tracepath" and len(result["trace"]["hops"]) == 4
    assert result["path_mtu"] == 1400
    assert any("25.0%" in w for w in data["warnings"])


def test_icmp_blocked_but_tcp_answers_is_a_warning(monkeypatch, listening, capsys):
    fake_commands(monkeypatch, {"ping": "Request timeout for icmp_seq 0\n"})
    code, data, _ = run_util(np, ["127.0.0.1", "--port", str(listening), "--no-trace"], {}, capsys)
    assert code == 0
    assert any("ICMP is blocked" in w for w in data["warnings"])


def test_nothing_answers_exits_1(monkeypatch, listening, capsys):
    fake_commands(monkeypatch, {"ping": ""})
    with closed_port() as closed:
        argv = ["127.0.0.1", "--port", str(closed), "--no-trace"]
        code, data, _ = run_util(np, argv, {}, capsys)
    assert code == 1
    assert data["error"]["code"] == "UNREACHABLE"


def test_missing_commands_are_warnings(monkeypatch, listening, capsys):
    fake_commands(monkeypatch, {})
    code, data, _ = run_util(np, ["127.0.0.1", "--port", str(listening)], {}, capsys)
    assert code == 0
    text = " ".join(data["warnings"])
    assert "ping command is not installed" in text and "No trace command" in text


def test_path_mtu_binary_search(monkeypatch):
    def fake(argv, timeout):
        size = int(argv[argv.index("-s") + 1])
        return LINUX_PING if size <= 1372 else ""

    monkeypatch.setattr(np, "run_command", fake)
    assert np.path_mtu("10.0.0.1", 1.0, "posix") == 1400


def test_missing_target_exits_2(capsys):
    code, data, _ = run_util(np, [], {}, capsys)
    assert code == 2 and data["error"]["code"] == "MISSING_INPUT"


def test_windows_run_uses_tracert(monkeypatch, listening, capsys):
    monkeypatch.setattr(np, "SYSTEM", "nt")
    calls = fake_commands(monkeypatch, {"ping": WINDOWS_PING, "tracert": TRACERT})
    code, data, _ = run_util(np, ["127.0.0.1", "--count", "2", "--no-mtu"], {}, capsys)
    assert code == 0
    assert calls[0][:3] == ["ping", "-n", "2"]
    assert data["result"]["trace"]["command"] == "tracert"


# A token known by its shape, and 16 letters and digits mixed: both read as credentials.
TOKEN_SEGMENT = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
RANDOM_SEGMENT = "x7Kp2Qm9Lr4Tz8Wn"


def test_a_target_shows_no_credential_segment_and_no_fragment(monkeypatch, capsys):
    """A plain segment (/health) stays; a token-shaped or long random one, and the fragment,
    show as ***."""
    fake_commands(monkeypatch, {"ping": ""})
    target = f"https://kit@127.0.0.1/hooks/{TOKEN_SEGMENT}/health/{RANDOM_SEGMENT}#Fr4gment"
    _, data, err = run_util(np, [target, "--no-trace"], {}, capsys)
    assert data["result"]["target"] == "https://***@127.0.0.1/hooks/***/health/***#***"
    text = json.dumps(data) + err
    assert TOKEN_SEGMENT not in text and RANDOM_SEGMENT not in text and "Fr4gment" not in text


@pytest.mark.parametrize(("segment", "credential"), [
    ("health", False),
    ("123e4567-e89b-12d3-a456-426614174000", False),  # a UUID's pieces are shorter than 16
    ("abcdefghijklmnopqrstu", False),  # letters alone: a word
    ("20261218093000123456", False),  # digits alone: an id or a time
    ("task-runner1", False),
    (RANDOM_SEGMENT, True),
    ("report-x7Kp2Qm9Lr4Tz8Wn.csv", True),
    (TOKEN_SEGMENT, True),
    ("%67hp_A1b2C3d4E5f6G7h8", True),  # percent-encoded, read decoded
])  # fmt: skip
def test_which_path_segments_look_like_credentials(segment, credential):
    assert np.credential_segment(segment) is credential


def test_a_port_out_of_range_exits_2(capsys):
    code, data, _ = run_util(np, ["127.0.0.1", "--port", "70000"], {}, capsys)
    assert (code, data["error"]["code"]) == (2, "BAD_SETTING")


def test_no_ping_and_no_port_exits_2(monkeypatch, capsys):
    fake_commands(monkeypatch, {})
    code, data, _ = run_util(np, ["127.0.0.1", "--no-trace"], {}, capsys)
    assert (code, data["error"]["code"]) == (2, "MISSING_PORTS")


INTERRUPTED_RUN = """
import _thread, importlib.util, sys, threading, time
spec = importlib.util.spec_from_file_location("netpath_under_test", sys.argv[1])
netpath = sys.modules[spec.name] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(netpath)
threading.Timer(0.5, _thread.interrupt_main).start()
started = time.monotonic()
try:
    netpath.run_command([sys.executable, "-c", "import time; time.sleep(20)"], 60)
except KeyboardInterrupt:
    print(f"stopped after {time.monotonic() - started:.1f}")
"""


def test_ctrl_c_stops_a_long_command_at_once():
    """Ctrl-C reaches Python only between steps: one long wait on the child held it for the
    whole ping or trace (16 s seen on Windows)."""
    done = subprocess.run(
        [sys.executable, "-c", INTERRUPTED_RUN, np.__file__],
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert done.stdout.startswith("stopped after"), done.stdout + done.stderr
    assert float(done.stdout.split()[-1]) < 5


def test_run_command_returns_output_and_stops_at_its_timeout():
    script = "import sys, time; print('out', flush=True); print('err', file=sys.stderr, flush=True)"
    out = np.run_command([sys.executable, "-c", script], 30)
    assert "out" in out and "err" in out
    started = time.monotonic()
    out = np.run_command([sys.executable, "-c", script + "; time.sleep(30)"], 1)
    assert "out" in out and time.monotonic() - started < 10


def test_process_called_directly(monkeypatch, listening, capsys):
    """The importable interface: the target and port come as Params, the timeout as
    Config; the findings come back, nothing is printed."""
    monkeypatch.setattr(np, "SYSTEM", "posix")
    fake_commands(monkeypatch, {"ping": LINUX_PING})
    params = np.Params(target="127.0.0.1", port=listening, count=4, no_trace=True, no_mtu=True)
    found = np.process(np.Config(timeout=1.0), params)
    assert found["ping"]["received"] == 3 and found["tcp"]["received"] == 4
    assert any("25.0%" in w for w in found["warnings"])
    fake_commands(monkeypatch, {"ping": ""})
    with pytest.raises(np.UtilError) as failed:
        np.process(np.Config(), np.Params(target="127.0.0.1", no_trace=True))
    assert failed.value.code == "UNREACHABLE" and failed.value.result["ping"]["received"] == 0
    assert capsys.readouterr() == ("", "")


# What main printed for the same runs (the review's comparison cases): the kit interface keeps it.
def test_no_target_says_what_it_always_said(capsys):
    assert np.main([], {}) == 2
    assert capsys.readouterr().err == (
        "error: MISSING_INPUT: Name a target.\nhint: uv run netpath.py host\n"
    )


def test_port_zero_on_the_command_line_beats_the_setting(monkeypatch, capsys):
    """As on main: --port 0 times no TCP port, whatever NETPATH_PORT says."""
    monkeypatch.setattr(np, "SYSTEM", "posix")
    fake_commands(monkeypatch, {"ping": LINUX_PING})
    argv = ["127.0.0.1", "--count", "4", "--port", "0", "--no-trace", "--no-mtu"]
    code, data, _ = run_util(np, argv, {"NETPATH_PORT": "443"}, capsys)
    assert code == 0 and "tcp" not in data["result"]


def test_count_zero_on_the_command_line_is_refused(monkeypatch, capsys):
    """Given, 0 beats NETPATH_COUNT; zero tries measure nothing, so it is refused."""
    calls = fake_commands(monkeypatch, {"ping": LINUX_PING})
    argv = ["127.0.0.1", "--count", "0", "--no-trace", "--no-mtu"]
    code, data, _ = run_util(np, argv, {"NETPATH_COUNT": "4"}, capsys)
    assert (code, data["error"]["message"], calls) == (2, "--count must be 1 or more.", [])


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("NETPATH_COUNT", "abc", "NETPATH_COUNT must be a whole number from 1 to 1000."),
        ("NETPATH_COUNT", "0", "NETPATH_COUNT must be a whole number from 1 to 1000."),
        ("NETPATH_PORT", "70000", "NETPATH_PORT must be a whole number from 0 to 65535."),
        ("NETPATH_TIMEOUT", "-1", "NETPATH_TIMEOUT must be a number of seconds above 0."),
    ],
)
def test_a_setting_out_of_range_names_its_key_and_range(capsys, key, value, message):
    assert np.main(["127.0.0.1"], {key: value}) == 2
    assert capsys.readouterr().err == (
        f"error: BAD_SETTING: {message}\n"
        f"hint: Fix {key} in .env, or leave it empty for the default.\n"
    )


def test_each_measurement_prints_as_it_comes(monkeypatch, listening):
    """The ping line is out before the route is traced, as main printed it."""
    monkeypatch.setattr(np, "SYSTEM", "posix")
    said = []

    def fake(argv, timeout):
        said.append(f"run {argv[0]}")
        return {"ping": LINUX_PING, "tracepath": TRACEPATH}.get(argv[0])

    monkeypatch.setattr(np, "run_command", fake)
    params = np.Params(target="127.0.0.1", port=listening, count=4, no_mtu=True)
    np.process(np.Config(timeout=1.0), params, progress=said.append)
    assert said[0] == "run ping" and said[1].startswith("ping     3/4 answered (25.0% loss)")
    assert said[2].startswith(f"tcp/{listening}") and said[3] == "run tracepath"
    assert (
        said[4:6] == ["", "route (tracepath)"]
        and said[-1] == "path MTU 1400  (below 1500: a tunnel or VPN)"
    )


def test_ctrl_c_keeps_what_was_measured(monkeypatch, capsys):
    monkeypatch.setattr(np, "SYSTEM", "posix")

    def fake(argv, timeout):
        if argv[0] == "ping":
            return LINUX_PING
        raise KeyboardInterrupt

    monkeypatch.setattr(np, "run_command", fake)
    assert np.main(["127.0.0.1", "--count", "4"], {}) == 130
    printed = capsys.readouterr()
    assert printed.out.startswith("ping     3/4 answered (25.0% loss)")
    assert printed.err == "error: INTERRUPTED: Interrupted.\n"
    code, data, _ = run_util(np, ["127.0.0.1", "--count", "4"], {}, capsys)
    ping = np.summarize(np.parse_ping(LINUX_PING), 4)
    assert (code, data["result"]) == (130, {"target": "127.0.0.1", "ping": ping})


def test_no_answer_without_a_port_names_the_field_and_its_flag(monkeypatch):
    fake_commands(monkeypatch, {"ping": ""})
    with pytest.raises(np.UtilError) as failed:
        np.process(np.Config(), np.Params(target="127.0.0.1", no_trace=True))
    assert failed.value.hint == (
        "ICMP is often blocked: add `port` (--port) with a port the target listens on."
    )
