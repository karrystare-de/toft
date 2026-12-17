from __future__ import annotations

import io
import json
import struct
import urllib.error
from types import SimpleNamespace

import pytest

from kafka_checks import kafka_refusal_case, silent_refusal_case
from registry_checks import fake_registry
from tool_harness import load_util, run_util

kt = load_util("kafkatail")
fastavro = pytest.importorskip("fastavro")
kafka = pytest.importorskip("confluent_kafka")

SCHEMA = {
    "type": "record",
    "name": "Order",
    "fields": [{"name": "id", "type": "int"}, {"name": "status", "type": "string"}],
}


def avro(value, schema_id=7):
    buffer = io.BytesIO()
    fastavro.schemaless_writer(buffer, fastavro.parse_schema(SCHEMA), value)
    return b"\x00" + struct.pack(">I", schema_id) + buffer.getvalue()


class Message:
    def __init__(self, partition, offset, value, key=None, ts=1_765_000_000_000):
        self._p, self._o, self._v, self._k, self._ts = partition, offset, value, key, ts

    def error(self):
        return None

    def partition(self):
        return self._p

    def offset(self):
        return self._o

    def value(self):
        return self._v

    def key(self):
        return self._k

    def timestamp(self):
        return (1, self._ts)

    def headers(self):
        return [("trace", b"abc")]


class FakeConsumer:
    """Partition -> list of values (offset = index); remembers config and assignment."""

    def __init__(self, data, config):
        self.data, self.config, self.queue, self.closed = data, config, [], False

    def list_topics(self, topic, timeout):
        if topic not in ("orders",):
            error = SimpleNamespace(code=lambda: 3, str=lambda: "Broker: Unknown topic")
            return SimpleNamespace(topics={topic: SimpleNamespace(error=error, partitions={})})
        parts = {p: object() for p in self.data}
        return SimpleNamespace(topics={topic: SimpleNamespace(error=None, partitions=parts)})

    def get_watermark_offsets(self, tp, timeout):
        return 0, len(self.data[tp.partition])

    def offsets_for_times(self, tps, timeout):
        return [kafka.TopicPartition(tp.topic, tp.partition, 1) for tp in tps]

    def assign(self, tps):
        self.assigned = {tp.partition: tp.offset for tp in tps}
        for tp in tps:
            values = self.data[tp.partition]
            self.queue += [
                Message(tp.partition, o, values[o], b"k") for o in range(tp.offset, len(values))
            ]

    def poll(self, timeout):
        return self.queue.pop(0) if self.queue else None

    def close(self):
        self.closed = True


@pytest.fixture
def broker(monkeypatch, tmp_path):
    monkeypatch.setattr(kt, "DEFAULT_ENV", tmp_path / "none")
    state = SimpleNamespace(
        consumer=None,
        data={
            0: [b'{"id": 1, "status": "new"}', b'{"id": 2, "status": "paid"}', b"plain text"],
            1: [avro({"id": 3, "status": "paid"}), b"\xff\xfe\x00binary"],
        },
    )

    def make(config):
        state.consumer = FakeConsumer(state.data, config)
        return state.consumer

    monkeypatch.setattr(kt, "make_consumer", make)
    state.seen = fake_registry(
        monkeypatch, kt, {f"{REGISTRY}/schemas/ids/7": {"schema": json.dumps(SCHEMA)}}
    )
    return state


ENV = {"KAFKATAIL_BOOTSTRAP": "b:9092", "KAFKATAIL_TOPIC": "orders"}
REGISTRY = "http://registry:8081"
REGISTRY_PASSWORD = "reg-" + "Pw9"


def test_reads_backlog_and_decodes(broker, capsys):
    env = {**ENV, "KAFKATAIL_REGISTRY_URL": REGISTRY}
    code, data, _ = run_util(kt, ["--from", "beginning"], env, capsys=capsys)
    assert code == 0
    messages = data["result"]["messages"]
    assert len(messages) == 5
    by_offset = {(m["partition"], m["offset"]): m for m in messages}
    assert by_offset[(0, 0)]["format"] == "json" and by_offset[(0, 0)]["value"] == {
        "id": 1,
        "status": "new",
    }
    assert by_offset[(0, 2)]["format"] == "text" and by_offset[(0, 2)]["value"] == "plain text"
    assert by_offset[(1, 0)]["format"] == "avro" and by_offset[(1, 0)]["value"]["status"] == "paid"
    assert by_offset[(1, 0)]["schema_id"] == 7
    assert by_offset[(1, 1)]["format"] == "binary"
    assert by_offset[(0, 0)]["key"] == "k" and by_offset[(0, 0)]["headers"] == {"trace": "abc"}
    config = broker.consumer.config
    assert config["enable.auto.commit"] is False and config["group.id"].startswith("kit-kafkatail-")
    assert broker.consumer.closed


def test_avro_without_registry_is_reported(broker, capsys):
    code, data, _ = run_util(kt, ["--from", "beginning", "--partitions", "1"], ENV, capsys=capsys)
    assert code == 0
    first = data["result"]["messages"][0]
    assert first["format"] == "avro?" and first["schema_id"] == 7
    assert any("KAFKATAIL_REGISTRY_URL" in w for w in data["warnings"])


@pytest.mark.parametrize(
    ("start", "assigned"),
    [("end-1", {0: 2, 1: 1}), ("1", {0: 1, 1: 1}), ("15m", {0: 1, 1: 1}), ("end", {0: 3, 1: 2})],
)
def test_start_positions(broker, capsys, start, assigned):
    code, _, _ = run_util(kt, ["--from", start], ENV, capsys=capsys)
    assert code == 0 and broker.consumer.assigned == assigned


def test_filters(broker, capsys):
    env = {**ENV, "KAFKATAIL_REGISTRY_URL": REGISTRY}
    code, data, _ = run_util(
        kt, ["--from", "beginning", "--where", "status=paid"], env, capsys=capsys
    )
    assert code == 0 and [m["offset"] for m in data["result"]["messages"]] == [1, 0]
    code, data, _ = run_util(kt, ["--from", "beginning", "--grep", "plain"], env, capsys=capsys)
    assert [m["value"] for m in data["result"]["messages"]] == ["plain text"]


def test_max_stops_early(broker, capsys):
    code, data, _ = run_util(kt, ["--from", "beginning", "--max", "2"], ENV, capsys=capsys)
    assert code == 0 and len(data["result"]["messages"]) == 2


def test_unknown_topic_and_bad_from(broker, capsys):
    code, data, _ = run_util(kt, ["nope"], ENV, capsys=capsys)
    assert code == 2 and data["error"]["code"] == "NO_TOPIC"
    code, data, _ = run_util(kt, ["--from", "yesterday"], ENV, capsys=capsys)
    assert code == 2 and data["error"]["code"] == "BAD_FROM"
    code, data, _ = run_util(kt, [], {"KAFKATAIL_BOOTSTRAP": "b:9092"}, capsys=capsys)
    assert code == 2 and data["error"]["code"] == "MISSING_INPUT"


def test_sasl_config_and_password_scrubbed(broker, capsys, monkeypatch):
    env = {**ENV, "KAFKATAIL_USER": "kit", "KAFKATAIL_PASSWORD": "Kafka-S3cret"}

    def boom(config):
        assert config["security.protocol"] == "SASL_SSL" and config["sasl.mechanism"] == "PLAIN"
        assert config["sasl.password"] == "Kafka-S3cret"
        raise kafka.KafkaException(
            "SASL authentication error: Authentication failed for Kafka-S3cret"
        )

    monkeypatch.setattr(kt, "make_consumer", boom)
    code, data, err = run_util(kt, [], env, capsys=capsys)
    assert code == 3 and data["error"]["code"] == "LOGIN_FAILED"
    assert "Kafka-S3cret" not in json.dumps(data) + err


def test_login_failure_reported_through_error_callback(broker, capsys, monkeypatch):
    class Refused(FakeConsumer):
        def list_topics(self, topic, timeout):
            raise kafka.KafkaException("Local: Broker transport failure")

        def poll(self, timeout):  # librdkafka serves error_cb only while polling
            error = SimpleNamespace(
                name=lambda: "_AUTHENTICATION", str=lambda: "SASL authentication error"
            )
            self.config["error_cb"](error)

    monkeypatch.setattr(kt, "make_consumer", lambda config: Refused({}, config))
    code, data, _ = run_util(kt, [], ENV, capsys=capsys)
    assert code == 3 and data["error"]["code"] == "LOGIN_FAILED"


def test_group_authorization_error_is_only_a_warning(broker, capsys, monkeypatch):
    denied = kafka.KafkaError(kafka.KafkaError.GROUP_AUTHORIZATION_FAILED)

    class NoGroupRights(FakeConsumer):
        def assign(self, tps):
            super().assign(tps)
            self.queue.insert(0, SimpleNamespace(error=lambda: denied))

    monkeypatch.setattr(kt, "make_consumer", lambda config: NoGroupRights(broker.data, config))
    code, data, _ = run_util(kt, ["--from", "beginning", "--partitions", "0"], ENV, capsys=capsys)
    assert code == 0 and len(data["result"]["messages"]) == 3
    assert any("consumer groups" in w for w in data["warnings"])


@pytest.mark.parametrize(("answer", "error", "exit_code"), [
    (None, "NO_SCHEMA_ID", 2),
    (401, "LOGIN_FAILED", 3),
    (403, "DENIED", 3),
    (500, "REGISTRY_ERROR", 1),
    (urllib.error.URLError("connection refused"), "UNREACHABLE", 1),
])  # fmt: skip
def test_registry_failures(broker, capsys, monkeypatch, answer, error, exit_code):
    seen = fake_registry(monkeypatch, kt, {f"{REGISTRY}/schemas/ids/7": answer})
    env = {**ENV, "KAFKATAIL_REGISTRY_URL": REGISTRY, "KAFKATAIL_REGISTRY_USER": "reader",
           "KAFKATAIL_REGISTRY_PASSWORD": REGISTRY_PASSWORD}  # fmt: skip
    code, data, err = run_util(kt, ["--from", "beginning"], env, capsys)
    assert (code, data["error"]["code"]) == (exit_code, error)
    assert seen[0][1]["Authorization"].startswith("Basic ")
    assert REGISTRY_PASSWORD not in json.dumps(data) + err


def test_a_framed_message_of_another_schema_type_stays_hex(broker, capsys, monkeypatch):
    fake_registry(monkeypatch, kt, {f"{REGISTRY}/schemas/ids/7": {
        "schema": 'syntax = "proto3"; message M {}', "schemaType": "PROTOBUF"}})  # fmt: skip
    env = {**ENV, "KAFKATAIL_REGISTRY_URL": REGISTRY}
    code, data, _ = run_util(kt, ["--from", "beginning"], env, capsys)
    assert code == 0, data
    framed = [m for m in data["result"]["messages"] if m.get("schema_id") == 7]
    assert framed and framed[0]["format"] == "protobuf?"


@pytest.mark.parametrize(("env", "error"), [
    ({"KAFKATAIL_USER": "app", "KAFKATAIL_SECURITY": "plaintext"}, "BAD_SETTING"),
    ({"KAFKATAIL_SECURITY": "ssl", "KAFKATAIL_CLIENT_CERT": "{cert}"}, "MISSING_SETTING"),
    ({"KAFKATAIL_BOOTSTRAP": ""}, "MISSING_SETTING"),
])  # fmt: skip
def test_kafka_settings_refused(broker, capsys, tmp_path, env, error):
    (tmp_path / "client.pem").write_text("x", encoding="utf-8")
    env = {k: v.format(cert=tmp_path / "client.pem") for k, v in env.items()}
    code, data, _ = run_util(kt, [], {**ENV, **env}, capsys)
    assert (code, data["error"]["code"]) == (2, error)
    assert "KAFKATAIL_" in data["error"]["message"] + data["error"]["hint"]


@pytest.mark.parametrize(
    "code", ["LOGIN_FAILED", "DENIED", "CANNOT_CONNECT", "BAD_CLIENT_CERT", "FILE_NOT_FOUND"]
)
def test_refusals_by_the_broker(code, monkeypatch, capsys):
    kafka_refusal_case(
        kt, "make_consumer", code, monkeypatch, capsys, argv=[], KAFKATAIL_TOPIC="orders"
    )


def test_a_partition_the_topic_lacks(broker, capsys):
    code, data, _ = run_util(kt, ["--partitions", "0,5"], ENV, capsys)
    assert (code, data["error"]["code"]) == (2, "NO_PARTITION")


def test_a_login_refused_only_through_error_cb(monkeypatch, capsys):
    silent_refusal_case(kt, "make_consumer", monkeypatch, capsys, argv=[], KAFKATAIL_TOPIC="orders")


def test_the_missing_setting_row_names_the_settings():
    assert "KAFKATAIL_BOOTSTRAP" in {row[0]: row[3] for row in kt.ERRORS}["MISSING_SETTING"]


@pytest.mark.parametrize("own", [False, True])
def test_the_registry_trusts_kafkatail_ca_unless_it_has_its_own(
    broker, capsys, monkeypatch, tmp_path, own
):
    """debox read the registry with KAFKATAIL_CA: a setup that relies on it keeps working."""
    fake_registry(monkeypatch, kt, {f"{REGISTRY}/schemas/ids/7": {"schema": json.dumps(SCHEMA)}})
    used = []
    monkeypatch.setattr(kt, "tls_context", lambda ca=None, verify=True, *_: used.append(ca))
    (tmp_path / "broker.pem").write_text("ca", encoding="utf-8")
    (tmp_path / "registry.pem").write_text("ca", encoding="utf-8")
    env = {**ENV, "KAFKATAIL_REGISTRY_URL": REGISTRY, "KAFKATAIL_SECURITY": "ssl",
           "KAFKATAIL_CA": str(tmp_path / "broker.pem")}  # fmt: skip
    if own:
        env["KAFKATAIL_REGISTRY_CA"] = str(tmp_path / "registry.pem")
    code, data, _ = run_util(kt, ["--from", "beginning"], env, capsys)
    assert code == 0, data
    assert used and set(used) == {str(tmp_path / ("registry.pem" if own else "broker.pem"))}


def test_the_registry_rows_name_kafkatail_settings():
    rows = [row for row in kt.ERRORS if row[0] in ("FILE_NOT_FOUND", "LOGIN_FAILED")]
    hints = " ".join(row[3] for row in rows)
    assert "KAFKATAIL_REGISTRY_CA" in hints and "KAFKATAIL_REGISTRY_USER" in hints
