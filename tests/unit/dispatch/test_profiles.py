"""What every plugin that connects with a profile says of it (`toft.dispatch.profiles`)."""

from __future__ import annotations

import pytest

from toft.core.errors import HandlerError
from toft.dispatch.profiles import no_secret, port_in_range, port_setting


@pytest.mark.parametrize(
    ("settings", "port"), [({}, 22), ({"port": 2222}, 2222), ({"port": " 2222 "}, 2222)]
)
def test_a_port_is_a_number_or_its_text(settings, port):
    assert port_setting("box", settings, 22) == port


@pytest.mark.parametrize("port", ["ssh", "²", "", "9" * 5000, True, 2.5, 0, -1, 65536, "0", None])
def test_a_port_that_is_none_is_refused_without_its_value(port):
    with pytest.raises(HandlerError) as e:
        port_setting("my box", {"port": port}, 22)
    assert e.value.code == "SETTINGS_INVALID" and "`port`" in e.value.message
    assert "ssh" not in e.value.message
    assert e.value.hint == 'Give it: toft vault edit "my box" --settings port=N'


def test_a_port_of_an_address_is_held_to_the_same_range():
    port_in_range("box", 65535)
    with pytest.raises(HandlerError, match="1 to 65535"):
        port_in_range("box", 70000)


def test_a_profile_with_no_secret_says_how_to_give_one():
    error = no_secret("my box", "has no password to log in with")
    assert error.code == "NO_SECRET" and "'my box' has no password" in error.message
    assert error.hint == 'Give it one: toft vault edit "my box" --secret -'
