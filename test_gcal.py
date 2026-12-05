"""gcal.py の試験。python test_gcal.py で動く（ネットにはつながない）。"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gcal  # noqa: E402

D = dt.date


def ics(*events):
    body = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//test//EN"]
    for i, (summary, start, end) in enumerate(events):
        body += ["BEGIN:VEVENT", f"UID:t{i}@test", "DTSTAMP:20261201T000000Z",
                 f"DTSTART;VALUE=DATE:{start}", f"DTEND;VALUE=DATE:{end}",
                 f"SUMMARY:{summary}", "END:VEVENT"]
    body.append("END:VCALENDAR")
    return "\r\n".join(body).encode("utf-8")


def run(*events):
    return gcal.classify(ics(*events), D(2026, 12, 1), D(2027, 2, 28))


def test_reservation_dropped():
    closed, event = run(("【予約】3組 8名 空き2", "20261207", "20261208"),
                        ("【予約】3組 8名 空き2／T 1組 4名", "20261222", "20261223"),
                        ("  【予約】1組 2名", "20261216", "20261217"))
    assert closed == set() and event == set(), (closed, event)


def test_reservation_does_not_hide_others():
    closed, event = run(("【予約】2組 5名", "20261208", "20261209"),
                        ("休み", "20261208", "20261209"),
                        ("【予約】1組 2名", "20261223", "20261224"),
                        ("五夜の日本酒", "20261223", "20261224"))
    assert closed == {D(2026, 12, 8)}, closed
    assert event == {D(2026, 12, 23)}, event


def test_normal_event_still_star():
    closed, event = run(("ひれ酒の夜", "20261209", "20261210"),
                        ("予約の多い日", "20261210", "20261211"))
    assert closed == set()
    assert event == {D(2026, 12, 9), D(2026, 12, 10)}, event


def test_unchanged_when_reservation_changes():
    base = ("休み", "20261213", "20261214")
    a = run(base, ("【予約】1組 2名", "20261207", "20261208"))
    b = run(base, ("【予約】4組 10名 満席", "20261207", "20261208"),
            ("【予約】2組 4名", "20261218", "20261219"))
    assert a == b == ({D(2026, 12, 13)}, set())


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
