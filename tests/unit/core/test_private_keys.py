"""`toft.core.private_keys`: a key's text told from a password's, and what of a text is the key.
(What each text does to a login is `plugins/transfer/tests/test_credentials.py`.)"""

from __future__ import annotations

import pytest

from toft.core.private_keys import NotAPrivateKey, begins, ends, ends_private_key, key_in

FIRST, LAST = "-----BEGIN EC PRIVATE KEY-----", "-----END EC PRIVATE KEY-----"
KEY = f"{FIRST}\nProc-Type: 4,ENCRYPTED\n\nAAAA\n{LAST}\n"


def test_the_key_is_taken_out_of_what_surrounds_it():
    found = key_in(f"\ufeff# a comment\r\n{KEY} the phrase \r\n")
    assert found is not None
    assert (found.text, found.passphrase) == (KEY, " the phrase ")
    assert "AAAA" not in repr(found) and "phrase " not in repr(found)
    assert key_in("a password") is None and key_in("") is None and key_in("one\n") is None


@pytest.mark.parametrize("text", [KEY[:40], KEY[31:], "x" + KEY, "one\ntwo", f"{KEY}one\ntwo"])
def test_a_text_with_part_of_a_key_is_no_password(text):
    with pytest.raises(NotAPrivateKey) as refused:
        key_in(text)
    assert "AAAA" not in str(refused.value)


def test_which_lines_a_paste_goes_on_after():
    before = ("Bag Attributes", "PuTTY-User-Key-File-3: ssh-rsa")
    for line in (FIRST, "\ufeff" + FIRST, '"' + FIRST, *before):
        assert begins(line) and not ends(line)
    for line in (LAST, LAST + '"', "Private-MAC: 00", "-----END CERTIFICATE-----"):
        assert ends(line) and not begins(line)
    assert ends_private_key(LAST + '"') and not ends_private_key("-----END CERTIFICATE-----")
    assert not begins("a password") and not ends("a password")
