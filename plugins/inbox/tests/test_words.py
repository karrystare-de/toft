"""What a line is suggested to be filed as, against what a person would say of it: rather no
suggestion than a wrong one, as `Sort all` files by them."""

from __future__ import annotations

from datetime import date

import pytest

from toft_inbox.words import suggested

MONDAY = date(2026, 12, 21)

# what a person files each line as; None: it is a note, or could be several things
ENGLISH: dict[str, str | None] = {
    "Postgres keeps WAL for a dead slot": None,
    "Ask Anna about the lock": "task",
    "Error budget for Q1 looks fine": None,
    "Call from the bank about the invoice": None,
    "Test results of the Oracle move are good": None,
    "Test results are good": None,
    "Book: Designing Data-Intensive Applications": None,
    "How to restart the replication slot": "runbook",
    "We decided to partition by load date": "decision",
    "Decision on Monday": None,
    "What if we load by SCN?": "idea",
    "Why does the load take 40 minutes?": "research",
    "ORA-01555 on orders_daily": "problem",
    "The load failed again at 02:00": "problem",
    "Meeting notes 28 Dec": None,
    "Notes of the meeting on fri": None,
    "Budget 2027 mar": None,
    "Slides for the review jan": None,
    "Look at this strange plan": "task",
    "Set of rules for naming": None,
    "Order status codes: 1 open, 2 paid": None,
    "Report from Anna: numbers are wrong": None,
    "Schedule of the DBA team": None,
    "Email address of the vendor: x at y": None,
    "Release 4.12": None,
    "Review of the design went well": None,
    "Run time was 40 min": None,
    "Clean code, chapter 3": None,
    "Update statistics are stale after the load": None,
    "Fix the bug in DWH export": "task",
    "no errors tonight": None,
    "fail-over works": None,
    "We may be late on mon": None,
    "Password rotation policy today": None,
    "Nothing broken so far": None,
    "steps to rebuild the index": "runbook",
    "idea: a cache for lookups": "idea",
    "Start of the project was 3 Jan": None,
    "Send Anna the numbers tomorrow !high": "task",
}
VIETNAMESE: dict[str, str | None] = {
    "Gọi cho anh Tuấn về lỗi ORA-01555": "task",
    "Hỏi chị Lan về bảng orders mai": "task",
    "Lỗi khi nạp dữ liệu vào Kho dữ liệu": "problem",
    "Tại sao job chạy chậm?": "research",
    "Mua vé về quê": "task",
    "Nhớ gửi báo cáo cho sếp thứ 6": "task",
    "Cách khởi động lại slot": "runbook",
    "Ghi chú cuộc họp 28/12": None,
    "Ý tưởng: lưu cache cho lookup": "idea",
    "Bảng sales có 3 triệu dòng mỗi ngày": None,
    "Set lại mật khẩu cho anh Bo": "task",
    "Test xong rồi, chạy tốt": None,
    "Report tháng 12 đã gửi": None,
    "Load dữ liệu failed lúc 2 giờ": "problem",
    "Chị Lan nghỉ thứ hai, thứ ba": None,
}
# what the README and the design say of these words, and those that are beside a rule's edge
MORE: dict[str, str | None] = {
    "Call Anna": "task",
    "call the bank": "task",
    "Email Bo the numbers": "task",
    "Test the restore": "task",
    "Test restore fri": "task",
    "Review budget !high": "task",
    "Plan B if the move fails": None,
    "Plan the move": "task",
    "Report the DBA wrote is wrong": None,
    "Finish the report by fri": "task",
    "Numbers for Bo by fri": "task",
    "Dentist tomorrow": "task",
    "Dentist fri": "task",
    "Notes for fri": None,
    "Pay invoice 4711 28 Dec": "task",
    "Slow load today": None,
    "Pay the rent today": "task",
    "The load is slow since fri": None,
    "Bo will be out tomorrow": None,
    "Fix for the lock": None,
    "Reply from Bo": None,
    "Reply to Bo": "task",
    "Ask Bo what is wrong": "task",
    "Errors in the export since fri": "problem",
    "Error: no space left on device": "problem",
    "Load failed, fixed by a restart": None,
    "The export failed and works again now": None,
    "The broken link is gone": None,
    "Error handling in the export": None,
    "Load is broken": "problem",
    "Read replicas lag": None,
    "Wait events on prod": None,
    "Wait for Anna": "task",
    "Write amplification of LSM trees": None,
    "How to restart the slot?": "research",
    "Decision: no triggers": "decision",
    "Decided to keep 18": "decision",
    "Ideally the load takes 5 minutes": None,
}


def as_(line):
    says = suggested("document", "note", line, MONDAY)
    return None if says is None else says.kind


@pytest.mark.parametrize("lines", [ENGLISH, VIETNAMESE], ids=["english", "vietnamese"])
def test_what_is_suggested_for_plain_lines_is_right_or_nothing(lines):
    wrong = {line: as_(line) for line, right in lines.items() if as_(line) not in (right, None)}
    assert wrong == {}


@pytest.mark.parametrize(
    ("line", "right"), [*MORE.items(), *((line, as_) for line, as_ in ENGLISH.items() if as_)]
)
def test_a_line_that_says_it_is_suggested(line, right):
    assert as_(line) == right
