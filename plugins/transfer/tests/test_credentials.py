"""The secret as what a profile logs in with: a password, or a private key and its passphrase,
told by the line it begins with. No key file, `~/.ssh` or agent is ever looked at."""

from __future__ import annotations

import pytest

from toft.testing import failed, ok
from toft_transfer.credentials import Password, PrivateKey, credential_of
from toft_transfer.server import Trouble

from .conftest import add_sftp
from .fakes import private_key

BODY = "b3BlbnNzaC1rZXktdjEAAAAABG5vbmU="
KEY_TEXT = (
    f"-----BEGIN OPENSSH PRIVATE KEY-----\n{BODY}\n{BODY}\n-----END OPENSSH PRIVATE KEY-----\n"
)


def test_a_password_goes_as_it_is():
    for text in ("hunter2", " spaces kept ", "-----not a key", "ssh-rsa of old", "#BEGIN 1 "):
        assert credential_of("bank", text) == Password(text)


BAG = "Bag Attributes\n    localKeyID: 01\nKey Attributes: <none>\n"


@pytest.mark.parametrize("ends", ["\n", "\r\n"])
@pytest.mark.parametrize("before", ["", "\n", "\ufeff", "# my key\n", BAG])
def test_a_key_is_told_wherever_it_begins_and_its_passphrase_is_the_line_after(before, ends):
    text = (before + KEY_TEXT).replace("\n", ends)
    assert credential_of("bank", text) == PrivateKey(KEY_TEXT, None)
    for phrase in ("open it", "ends in a space ", " begins with one", '"'):
        assert credential_of("bank", text + phrase) == PrivateKey(KEY_TEXT, phrase)
        assert credential_of("bank", f"{text}{ends}{phrase}{ends}") == PrivateKey(KEY_TEXT, phrase)


@pytest.mark.parametrize(
    "text",
    [
        f'"{KEY_TEXT.rstrip()}"',  # as a value of a .env file
        "\n".join(f"   {line}\t" for line in KEY_TEXT.splitlines()),
    ],
)
def test_quotes_and_indents_around_a_key_are_not_its_own(text):
    assert credential_of("bank", text) == PrivateKey(KEY_TEXT, None)


PUBLIC = "AAAAC3NzaC1lZDI1NTE5AAAAIPubLicPubLicPubLicPubLicPubLicPubLicPubLicPub"


@pytest.mark.parametrize(
    "text",
    [
        "PuTTY-User-Key-File-3: ssh-ed25519\nEncryption: none\n",
        "\ufeffPuTTY-User-Key-File-2: ssh-rsa\r\nEncryption: none\r\n",
        "-----BEGIN OPENSSH PRIVATE KEY-----",  # the first line alone, as a paste can be
        KEY_TEXT.rpartition("-----END")[0],
        KEY_TEXT.partition("\n")[2],  # its first line lost
        "\n".join(KEY_TEXT.splitlines()[1:-1]),  # both
        KEY_TEXT.replace("\n", "\\n"),  # its line ends written out
        KEY_TEXT.replace("\n", " "),  # or lost
        "my key: " + KEY_TEXT,
        "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----",
        "-----BEGIN PUBLIC KEY-----\nAAAA\n-----END PUBLIC KEY-----",
        "---- BEGIN SSH2 PUBLIC KEY ----\nAAAA\n---- END SSH2 PUBLIC KEY ----",
        f"ssh-ed25519 {PUBLIC} ann@pc",
        f'from="10.0.0.1" ecdsa-sha2-nistp256 {PUBLIC}',
        f"sk-ssh-ed25519@openssh.com {PUBLIC}",
        KEY_TEXT + "one\ntwo\n",
    ],
)
def test_a_key_that_can_t_be_one_is_refused_and_never_sent_as_a_password(s, server, text):
    add_sftp(s, "keyed", secret=text)
    error = failed(s.dispatch("vault.test", name="keyed"), "KEY_UNREADABLE")
    assert "ssh-keygen" in error.hint and "toft vault edit keyed --secret -" in error.hint
    assert BODY not in str(error) + error.hint and PUBLIC not in str(error) + error.hint
    assert server.seen == [] and server.credentials == []


def test_a_key_logs_in_as_one(s, server):
    add_sftp(s, "keyed", secret=KEY_TEXT + "open it")
    assert ok(s.dispatch("vault.test", name="keyed")).report["login"] == "private key"
    key = private_key(server.credentials[0])
    assert (key.text, key.passphrase) == (KEY_TEXT, "open it")
    assert "open it" not in repr(key) and BODY not in repr(key)


def test_a_key_is_read_before_the_server_is_reached(s, server):
    add_sftp(s, "keyed", secret=KEY_TEXT)
    for trouble, code in (
        (Trouble.KEY_LOCKED, "KEY_LOCKED"),
        (Trouble.KEY_UNREADABLE, "KEY_UNREADABLE"),
    ):
        server.fails["load"] = trouble
        server.seen.clear()
        error = failed(s.dispatch("vault.test", name="keyed"), code)
        assert "toft vault edit keyed --secret -" in error.hint
        assert [step for step, _ in server.seen] == ["load"]
