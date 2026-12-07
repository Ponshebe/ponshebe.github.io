"""営業日カレンダーを作る（GitHub Actions から動く）。

動き方（MODE）
- month（毎月20日）：翌々月の画像を作り、Discord に送る。できた画像/ に同じ月があれば作らない。
- daily（毎日）：今月〜再来月の休み・イベントを読み、
    ① 公開の日付の一覧 days.json を新しくする（HP が読む。日付だけ。HP発_067 の 6）
    ② すでに画像がある月で、休み・イベントが変わったら、その月の画像を作り直して Discord に送る
- compare（切り替えの前に 1 回）：Google カレンダーから読んだ休みと、今の決まりの休みを、今月〜再来月で比べて Discord に送る。
    見本の画像も送る（保存はしない）。

休み・イベントの正本（SOURCE）
- rules（今まで）：毎週日曜は休み／月曜が祝日の週は日曜に営業して月曜を休む／臨時の休み.md で上書き。イベントは無し。
- gcal（切り替えたあと）：m のアカウントの Google カレンダー「営業日カレンダー」。予定の名前に「休」が入れば休み、それ以外はイベント。
  カレンダーが正本なので、今の決まり・臨時の休み.md は使わない。読めなかったときは、何も変えずに知らせる。
  切り替えは、リポジトリの変数 CALENDAR_SOURCE を gcal にする（オーナーの OK のあと）。

背景は 背景/ の写真をファイル名の順に、1 か月に 1 枚ずつ使う（2027年1月 = 最初の 1 枚）。
秘密（Discord の Webhook・カレンダーの非公開アドレス）は、表示・保存・送信しない。
"""
import calendar
import datetime as dt
import glob
import json
import os
import re
import sys
from zoneinfo import ZoneInfo

import holidays
import requests

from render import render

JST = ZoneInfo("Asia/Tokyo")
DAYS_JSON = "days.json"
STATE = "状態/state.json"
WEEK = "月火水木金土日"


# ---------- 日付 ----------
def today():
    t = (os.environ.get("TODAY") or "").strip()  # 試しに動かすとき用
    return dt.date.fromisoformat(t) if t else dt.datetime.now(JST).date()


def add_months(y, m, k):
    n = y * 12 + (m - 1) + k
    return n // 12, n % 12 + 1


def month_end(y, m):
    return dt.date(y, m, calendar.monthrange(y, m)[1])


def window():
    """今月の1日〜「今日＋60日」を含む月の末日。ただし再来月の末日より短くしない。
    HP は今日から50日先まで予約を受けるので、days.json の to は今日＋60日以上にする（HP発_072）。"""
    t = today()
    y2, m2 = add_months(t.year, t.month, 2)
    far = t + dt.timedelta(days=60)
    end = max(month_end(y2, m2), month_end(far.year, far.month))
    return dt.date(t.year, t.month, 1), end


def months_in(start, end):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        y, m = add_months(y, m, 1)


def jp(d):
    return f"{d.month}/{d.day}（{WEEK[d.weekday()]}）"


def image_path(y, m):
    return f"できた画像/{y:04d}-{m:02d}_ポンシェビ営業日.png"


# ---------- 休み・イベントの正本 ----------
def source():
    return "gcal" if (os.environ.get("CALENDAR_SOURCE") or "").strip().lower() == "gcal" else "rules"


def rules_closed(y, m):
    """今までの決まり。日付（date）の集合を返す。"""
    hol = holidays.Japan(years=[y - 1, y, y + 1])
    closed = set()
    for d in range(1, calendar.monthrange(y, m)[1] + 1):
        date = dt.date(y, m, d)
        if date.weekday() == 6:  # 日曜
            if (date + dt.timedelta(days=1)) in hol:
                continue  # 翌日の月曜が祝日 → 日曜は営業
            closed.add(date)
        elif date.weekday() == 0 and date in hol:  # 祝日の月曜は休み
            closed.add(date)
    with open("臨時の休み.md", encoding="utf-8") as f:
        for line in f:
            mm = re.match(r"\|\s*(\d{4})-(\d{2})-(\d{2})\s*\|\s*(休み|営業)", line)
            if mm and int(mm[1]) == y and int(mm[2]) == m:
                date = dt.date(y, m, int(mm[3]))
                if mm[4] == "休み":
                    closed.add(date)
                else:
                    closed.discard(date)
    return closed


def read_rules(start, end):
    closed = set()
    for y, m in months_in(start, end):
        closed |= {d for d in rules_closed(y, m) if start <= d <= end}
    return closed, set()


def read_gcal(start, end):
    import gcal
    return gcal.read_range(start, end)  # 読めないときは gcal.CalendarUnavailable


def read_days(start, end, src=None):
    return read_gcal(start, end) if (src or source()) == "gcal" else read_rules(start, end)


def in_month(dates, y, m):
    return sorted(d for d in dates if d.year == y and d.month == m)


# ---------- 画像 ----------
def background(y, m):
    photos = sorted(p for p in glob.glob("背景/*") if p.lower().endswith((".jpg", ".jpeg", ".png")))
    if not photos:
        return None
    k = (y * 12 + m) - (2027 * 12 + 1)
    return photos[k % len(photos)]


def make_image(y, m, closed, event, out):
    render(y, m, {d.day for d in in_month(closed, y, m)}, background(y, m), out,
           {d.day for d in in_month(event, y, m)})
    return out


# ---------- Discord ----------
def discord(text, files=()):
    hook = os.environ.get("DISCORD_WEBHOOK")
    if not hook:
        print("DISCORD_WEBHOOK が無いので、送信はしません。\n" + text)
        return True
    for attempt in range(2):
        opened = [open(p, "rb") for p in files]
        try:
            r = requests.post(hook, data={"payload_json": json.dumps({"content": text[:1900]}, ensure_ascii=False)},
                              files={f"files[{i}]": (os.path.basename(p), fh, "image/png")
                                     for i, (p, fh) in enumerate(zip(files, opened))},
                              timeout=60)
        finally:
            for fh in opened:
                fh.close()
        if r.status_code in (200, 204):
            return True
        print("Discord への送信に失敗:", r.status_code)
    return False


# ---------- 状態（公開してよい物だけ：日付と、どちらの正本か） ----------
def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")


def write_days_json(start, end, closed, event):
    new = {"v": 1, "updated": dt.datetime.now(JST).isoformat(timespec="seconds"),
           "from": start.isoformat(), "to": end.isoformat(),
           "closed": [d.isoformat() for d in sorted(closed)],
           "event": [d.isoformat() for d in sorted(event)]}
    old = load_json(DAYS_JSON, {})
    same = all(old.get(k) == new[k] for k in ("v", "from", "to", "closed", "event"))
    if not same:
        with open(DAYS_JSON, "w", encoding="utf-8") as f:
            json.dump(new, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
        print("days.json を新しくしました。")
    return not same


def describe_change(y, m, old, new):
    lines = []
    for kind, label in (("closed", "休み"), ("event", "イベント")):
        o, n = set(old.get(kind, [])), set(new[kind])
        add = sorted(n - o)
        rem = sorted(o - n)
        if add:
            lines.append(f"{label}に足した日：" + "・".join(jp(dt.date.fromisoformat(d)) for d in add))
        if rem:
            lines.append(f"{label}から外した日：" + "・".join(jp(dt.date.fromisoformat(d)) for d in rem))
    return f"{y}年{m}月　" + "／".join(lines)


# ---------- 動き方 ----------
def run_month():
    t = (os.environ.get("TARGET") or "").strip()
    if t:
        y, m = (int(x) for x in t.split("-"))
    else:
        d = today()
        y, m = add_months(d.year, d.month, 2)
    out = image_path(y, m)
    force = (os.environ.get("FORCE") or "").lower() == "true"
    if os.path.exists(out) and not force:
        print(f"{out} はすでにあるので、作り直しも送信もしません。")
        return 0
    start, end = dt.date(y, m, 1), month_end(y, m)
    try:
        closed, event = read_days(start, end)
    except Exception as e:  # gcal.CalendarUnavailable など。理由の文にアドレスは入らない
        discord(f"【営業日カレンダー】{y}年{m}月分を作れませんでした。Google カレンダーを読めませんでした（{e}）。"
                "Mのチャットで「営業日カレンダー」と伝えてください。")
        return 1
    make_image(y, m, closed, event, out)
    st = load_json(STATE, {"months": {}})
    st.setdefault("months", {})[f"{y:04d}-{m:02d}"] = {
        "closed": [d.isoformat() for d in in_month(closed, y, m)],
        "event": [d.isoformat() for d in in_month(event, y, m)]}
    st["src"] = source()
    save_json(STATE, st)
    days = "・".join(f"{d.day}日" for d in in_month(closed, y, m)) or "なし"
    ev = in_month(event, y, m)
    msg = (f"【営業日カレンダー】{y}年{m}月分ができました（M・自動）。休み：{days}。"
           + (f"イベント（☆）：{'・'.join(f'{d.day}日' for d in ev)}。" if ev else "")
           + "営業日のページ（https://ponshebe.github.io/）にも載りました。SNS・ブログでの告知は、来月15日以降の最初の投稿です。"
           + ("休み・イベントを変えるときは、Google カレンダー「営業日カレンダー」を直してください。毎日読み直し、画像も作り直します。"
              if source() == "gcal" else "臨時の休みや振替の変更があれば、Mのチャットで伝えてください。直して送り直します。"))
    return 0 if discord(msg, [out]) else 1


def run_daily():
    start, end = window()
    src = source()
    st = load_json(STATE, {"months": {}})
    try:
        closed, event = read_days(start, end, src)
    except Exception as e:
        print("読めませんでした:", e)
        if st.get("ok", True):  # 前の回は読めていた → 1 回だけ知らせる
            discord(f"【営業日カレンダー】Google カレンダーを読めませんでした（{e}）。"
                    "公開の日付の一覧と画像は、前のままにしています。直るまで毎日読み直します。")
        st["ok"] = False
        save_json(STATE, st)
        return 0
    if not st.get("ok", True):
        discord("【営業日カレンダー】Google カレンダーをまた読めるようになりました。")
    st["ok"] = True

    write_days_json(start, end, closed, event)

    changed_msgs, files = [], []
    switched = st.get("src") != src
    for y, m in months_in(start, end):
        key = f"{y:04d}-{m:02d}"
        new = {"closed": [d.isoformat() for d in in_month(closed, y, m)],
               "event": [d.isoformat() for d in in_month(event, y, m)]}
        old = st.setdefault("months", {}).get(key)
        st["months"][key] = new
        path = image_path(y, m)
        if not os.path.exists(path):
            continue  # まだ作っていない月（20日に作る）
        if old is None and not switched:
            continue  # 初めて記録する月は、今の画像を正しいものとして扱う
        if old is not None and old == new:
            continue
        if old is None and switched:
            # 正本を切り替えた直後：今の画像を作ったときの決まりで比べる
            rc, _ = read_rules(dt.date(y, m, 1), month_end(y, m))
            old = {"closed": [d.isoformat() for d in sorted(rc)], "event": []}
            if old == new:
                continue
        make_image(y, m, closed, event, path)
        changed_msgs.append(describe_change(y, m, old, new))
        files.append(path)
    st["src"] = src
    # 期間の外に出た古い月の記録は消す（大きくしない）
    keep = {f"{y:04d}-{m:02d}" for y, m in months_in(start, end)}
    st["months"] = {k: v for k, v in st["months"].items() if k in keep}
    save_json(STATE, st)

    if changed_msgs:
        discord("【営業日カレンダー】Google カレンダーが変わったので、画像を作り直しました（M・自動）。\n"
                + "\n".join(changed_msgs)
                + "\n営業日のページ（https://ponshebe.github.io/）も新しくなりました。SNS に貼ってある画像は、必要なら貼り直してください。",
                files)
    return 0


def run_compare():
    start, end = window()
    try:
        gc, ge = read_gcal(start, end)
    except Exception as e:
        discord(f"【営業日カレンダー・比べ】Google カレンダーを読めませんでした（{e}）。非公開アドレスの入れ方を確かめてください。")
        return 1
    rc, _ = read_rules(start, end)
    lines = []
    for y, m in months_in(start, end):
        only_g = in_month(gc - rc, y, m)
        only_r = in_month(rc - gc, y, m)
        ev = in_month(ge, y, m)
        part = [f"■{y}年{m}月"]
        part.append("　休みが同じ" if not only_g and not only_r else "")
        if only_g:
            part.append("　カレンダーでは休み・今の決まりでは営業：" + "・".join(jp(d) for d in only_g))
        if only_r:
            part.append("　今の決まりでは休み・カレンダーでは営業：" + "・".join(jp(d) for d in only_r))
        part.append("　イベント（☆）：" + ("・".join(jp(d) for d in ev) if ev else "なし"))
        lines.append("\n".join(p for p in part if p))
    os.makedirs("/tmp/preview", exist_ok=True)
    files = [make_image(y, m, gc, ge, f"/tmp/preview/{y:04d}-{m:02d}_見本.png") for y, m in months_in(start, end)]
    discord("【営業日カレンダー・切り替えの前の比べ】Google カレンダー「営業日カレンダー」から読んだ休みと、今の決まり（日曜休み・月曜祝日の振替・臨時の休み.md）を比べました。"
            "画像は見本で、まだページには載せていません。\n" + "\n".join(lines)
            + "\nこれでよければ、Mのチャットに「切り替えOK」と送ってください。", files)
    return 0


def main():
    mode = (os.environ.get("MODE") or "month").strip()
    return {"month": run_month, "daily": run_daily, "compare": run_compare}[mode]()


if __name__ == "__main__":
    sys.exit(main())
