"""営業日カレンダー（Google カレンダー）を、iCal 形式の非公開アドレスから読む。

- 読むのは、Secrets の GCAL_ICS_URL に入った 1 つのカレンダーだけ（予約カレンダーは読まない）。
- アドレスは秘密なので、表示・保存・送信しない。失敗したときも、アドレスを含む文は出さない。
- 名前の頭が【予約】の予定（HP が書く予約の数）は読んだらすぐ捨てる。休み・☆・days.json・絵・知らせ・比べ・ログのどれにも出さない（HP発_069）。
- 予定の名前に「休」が入っていれば休み。それ以外はイベント（2026-12-05 HP発_067）。
- 時刻つきの予定は日本時間の日付で数える。翌朝6時までに終わる予定（例 21:00〜翌1:00）は始まった日だけ。
- 毎週の繰り返し・1 回だけ消した日（EXDATE）・動かした日（RECURRENCE-ID）は recurring_ical_events が正しく扱う。
"""
import datetime as dt
import os
from zoneinfo import ZoneInfo

import requests

JST = ZoneInfo("Asia/Tokyo")


class CalendarUnavailable(Exception):
    """読めなかった（アドレスが無い・通信の失敗・形が壊れている）。理由の文にアドレスは入れない。"""


def fetch_ics():
    url = (os.environ.get("GCAL_ICS_URL") or "").strip()
    if not url:
        raise CalendarUnavailable("GCAL_ICS_URL が設定されていません")
    try:
        r = requests.get(url, timeout=30)
    except requests.RequestException as e:
        raise CalendarUnavailable(f"通信に失敗しました（{type(e).__name__}）") from None
    if r.status_code != 200:
        raise CalendarUnavailable(f"HTTP {r.status_code}")
    if b"BEGIN:VCALENDAR" not in r.content[:2000]:
        raise CalendarUnavailable("カレンダーの形ではありませんでした")
    return r.content


RESERVATION_MARK = "【予約】"


def is_reservation(name):
    """HP が営業日カレンダーに書く予約の数の予定か。前後の空白を取ってから頭を比べる。"""
    return str(name or "").strip().startswith(RESERVATION_MARK)


def _to_jst_date(v, is_end=False):
    """予定の始まり・終わりを、日本時間の日付にする。終わりは「その時刻を含まない」側で扱う。"""
    if isinstance(v, dt.datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=JST)
        v = v.astimezone(JST)
        if is_end:
            # 夜の営業が日をまたぐ（例 21:00〜翌1:00）ことがあるので、翌朝6時までに終わる予定は前の日の予定として扱う
            if v.time() <= dt.time(6, 0):
                return v.date() - dt.timedelta(days=1)
            return v.date()
        return v.date()
    # 終日の予定（date）。終わりは翌日を指す決まりなので 1 日戻す
    return v - dt.timedelta(days=1) if is_end else v


def classify(ics_bytes, start, end):
    """start〜end（両端を含む、date）の各日について、休み・イベントの日の集合を返す。"""
    import icalendar
    import recurring_ical_events

    try:
        cal = icalendar.Calendar.from_ical(ics_bytes)
    except Exception:
        raise CalendarUnavailable("カレンダーの中身を読めませんでした") from None
    closed, event = set(), set()
    q_start = dt.datetime.combine(start, dt.time(0, 0), JST)
    q_end = dt.datetime.combine(end + dt.timedelta(days=1), dt.time(0, 0), JST)
    for ev in recurring_ical_events.of(cal).between(q_start, q_end):
        if str(ev.get("STATUS", "")).upper() == "CANCELLED":
            continue
        name = str(ev.get("SUMMARY", "")).strip()
        # HP が書く予約の数の予定（名前の頭が【予約】）は、休み・イベントの判断の前に捨てる（HP発_069）
        if is_reservation(name):
            continue
        s = ev.get("DTSTART")
        if s is None:
            continue
        s = s.dt
        e = ev.get("DTEND")
        if e is not None:
            e = e.dt
        elif ev.get("DURATION") is not None:
            e = s + ev.get("DURATION").dt
        else:
            e = s + (dt.timedelta(days=1) if not isinstance(s, dt.datetime) else dt.timedelta(0))
        d0 = _to_jst_date(s)
        d1 = _to_jst_date(e, is_end=True) if e != s else d0
        if d1 < d0:
            d1 = d0
        target = closed if "休" in name else event
        d = max(d0, start)
        while d <= min(d1, end):
            target.add(d)
            d += dt.timedelta(days=1)
    return closed, event


def read_range(start, end):
    return classify(fetch_ics(), start, end)
