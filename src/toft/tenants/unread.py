"""What a text holds that a scan for words can't read, and the owner has to look at: a picture, a
long text in base64, and a word with a letter of another alphabet in it that looks like a Latin
one."""

from __future__ import annotations

import re
from collections.abc import Iterator

PICTURE = "a picture"
ENCODED = "a long encoded text"
LOOK_ALIKE = "a letter that only looks like a Latin one"

_LONG = 100  # characters: a digest or a key of a table is shorter
_PICTURE = re.compile(
    r"data:image/[\w.+-]{1,40}[;,][\w=;,+/%-]*|<img\b|!\[[^\]\n]{0,300}\]\([^)\s]"
    r"|!\[\[[^\]\n]{1,300}\.(?:png|jpe?g|gif|svg|webp|bmp|pdf)(?=[\]|#])",
    re.IGNORECASE,
)
_RUN = re.compile(r"[\w+/-]+", re.ASCII)
_RUN_BEFORE = re.compile(r"[\w+/-]*\Z", re.ASCII)
# letters of Cyrillic and Greek that a reader takes for a Latin one, in either case
_CYRILLIC = "\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0456\u0458\u0455\u0501\u051b\u051d\u04bb"
_CYRILLIC += (
    "\u0410\u0412\u0415\u041a\u041c\u041d\u041e\u0420\u0421\u0422\u0423\u0425\u0406\u0408\u0405"
)
_GREEK = "\u0391\u0392\u0395\u0396\u0397\u0399\u039a\u039c\u039d\u039f\u03a1\u03a4\u03a5\u03a7"
_SAME = _CYRILLIC + _GREEK
_LOOK_ALIKE = re.compile(rf"[A-Za-z][{_SAME}]|[{_SAME}][A-Za-z]")


def unread(text: str) -> tuple[str, ...]:
    """What of these `text` holds, in words that go on `holds ...`."""
    without = _PICTURE.sub(" ", text)
    found = {
        PICTURE: without != text,
        ENCODED: any(map(_is_encoded, _long_words(without))),
        LOOK_ALIKE: not text.isascii() and _LOOK_ALIKE.search(text) is not None,
    }
    return tuple(what for what, there in found.items() if there)


def _long_words(text: str) -> Iterator[str]:
    """Each word that could be base64 and has `_LONG` characters. One of these is at a place that
    `_LONG` divides, so only those are looked at."""
    done = 0
    for at in range(0, len(text), _LONG):
        if at >= done and (after := _RUN.match(text, at)) is not None:
            before = _RUN_BEFORE.search(text, max(done, at - _LONG), at)
            start = before.start() if before is not None else at
            done = after.end()
            if done - start >= _LONG:
                yield text[start:done]


def _is_encoded(said: str) -> bool:
    """Whether a long word is no digest, no name and no path: base64 has all three of these."""
    return (
        any(map(str.isdigit, said)) and any(map(str.isupper, said)) and any(map(str.islower, said))
    )
