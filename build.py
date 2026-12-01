#!/usr/bin/env python3
"""Build the Jeuksou 著數碼 wallet page from data/deals.json.

    python build.py                 # writes public/index.html
    python build.py --out wallet.html
    python build.py --no-votes      # skip reading the Worked / Didn't work votes

The page is one self-contained HTML file (English / 繁體 / 简体). Open it
in a browser, or host the public/ folder anywhere (GitHub Pages, Netlify...).
简体 text is converted from 繁體 with OpenCC, so you only maintain two languages.

The build stops with an error, and leaves the old page in place, when something looks
badly wrong: a data marker missing from template.html, fewer than MIN_LIVE live deals,
or a page smaller than MIN_KB.
"""
import argparse
import datetime as dt
import hashlib
import json
import re
import shutil
from pathlib import Path

import qrcode
import requests
from opencc import OpenCC

ROOT = Path(__file__).resolve().parent
SITE_URL = "https://jeuksou.pages.dev"
VOTES_URL = SITE_URL + "/api/votes"
# Page and status-bar colours. Keep them the same as --bg in template.html (light, dark).
BG_LIGHT, BG_DARK = "#f2f3f6", "#0b0d12"
MIN_LIVE = 100            # fewer live deals than this means the data is broken
MIN_KB = 150              # a smaller page than this means the build is broken
STALE_DAYS = 30           # a hand-checked deal needs a fresh "checked" date this often
EXPIRED_DAYS = 30         # expired deals stay on the page (under "Show expired") this long
# Deal fields the page never reads. They stay in data/deals.json but are not put in the page.
NOT_FOR_PAGE = ("prevStatus", "lastSeen", "retired", "sources", "expiresFrom")
_hk2s = OpenCC("hk2s").convert
# Mainland wording OpenCC doesn't change on its own. Add more pairs here if you spot them.
PHRASES = {"程式": "程序", "帐户": "账户", "结帐": "结账", "菲林相机": "胶片相机", "电邮": "电子邮件", "拣选": "挑选", "连系": "联系", "连结": "链接"}
# The same, for the interface words only (in offer text "登記" can mean check-in and "回報" a reward).
# Longer phrases come first, so "本机储存空间" is changed before "储存".
UI_PHRASES = {"加至主画面": "添加到主屏幕", "本机储存空间": "本地存储", "现时最抵": "现在最划算", "未有人回报": "暂无人反馈",
           "搜寻": "搜索", "储存": "保存", "设定": "设置", "私隐": "隐私", "主选单": "主菜单", "快将": "即将", "本星期": "本周",
           "回报": "反馈", "甚么": "什么", "毋须": "无需", "登记": "注册", "寄存": "托管", "载入": "加载"}
INK = "#0e1116"           # the dark text colour for light brand cards (--ink in template.html)
MIN_CONTRAST = 4.5        # small text needs this much contrast against its background


def t2s(text, ui=False):
    text = _hk2s(text)
    for a, b in {**PHRASES, **(UI_PHRASES if ui else {})}.items():
        text = text.replace(a, b)
    return text


# Words that say what a code is for. A site in several categories (Trip.com, Klook) only shows a code
# under the categories its text names; a code that names none keeps the category it was saved with.
CAT_WORDS = {
    "Hotels": r"hotel|酒店|住宿|旅館|民宿|resort|ryokan|accommodation|\bstays?\b",
    "Flights": r"flight|機票|航班|機位|airfare|\bfly\b",
    "Car rental": r"car (?:rental|hire)|rental car|租車|自駕",
    "Travel extras": r"esim|\bsim\b|wi-?fi|上網|rail|train|火車|鐵路|高鐵|transfer|接送|機場快綫|lounge|貴賓室|insurance|保險|巴士|\bbus\b|ferry|船票",
    "Activities": r"ticket|門票|\btours?\b|activit|attraction|景點|theme park|樂園|體驗|演出",
    "Shopping": r"shopping|購物|網購",
    "Food & rides": r"food|外賣|delivery|送餐|\brides?\b|taxi|的士|叫車",
}


def add_cats(data):
    for d in data["deals"]:
        site_cats = data["sites"].get(d["site"], {}).get("cats") or [d["cat"]]
        if len(site_cats) < 2:
            continue
        text = " ".join(str(d.get(f) or "") for f in ("title", "title_zh", "desc", "desc_zh", "big", "big_zh")).lower()
        if re.search(r"everything|sitewide|site-wide|全站|全單|all products|any booking", text):
            hits = site_cats                      # good on the whole site: show it everywhere
        else:
            hits = [c for c in site_cats if re.search(CAT_WORDS.get(c, r"$^"), text)]
        if hits:
            d["_cats"] = hits


def _lum(colour):
    r, g, b = (int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))
    lin = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(a, b):
    """How well colour a reads on colour b, from 1 (the same) to 21 (black on white). Colours are "#rrggbb"."""
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def readable(colour):
    """A site's card colours [start, end, text (optional, white)] made readable. The brand colours stay when
    the text already reads on both. A light card gets dark text. A card that suits neither (a mid-tone, or
    one light and one dark colour) has its colours darkened step by step until its text reads."""
    stops, text = list(colour[:2]), colour[2] if len(colour) > 2 else "#ffffff"
    reads = lambda t, ss: all(contrast(t, c) >= MIN_CONTRAST for c in ss)
    if reads(text, stops):
        return list(colour)
    if reads(INK, stops):
        return stops + [INK]
    if _lum(text) < 0.4:
        text = "#ffffff"
    for i, c in enumerate(stops):
        while contrast(text, c) < MIN_CONTRAST:
            c = "#" + "".join(f"{int(int(c[j:j + 2], 16) * 0.96):02x}" for j in (1, 3, 5))
        stops[i] = c
    return stops + ([text] if text != "#ffffff" else [])


def add_english_discount(data):
    """A discount found as "95折" (pay 95%) keeps that for Chinese and gets "5%" for English."""
    for d in data["deals"]:
        m = re.fullmatch(r"(\d{1,2})(\.\d)?\s?折", d.get("big") or "")
        if not m or d.get("big_zh"):
            continue
        off = 100 - float(m.group(1) + (m.group(2) or "")) * (10 if len(m.group(1)) == 1 else 1)
        if 0 < off < 100:
            d["big_zh"], d["big"] = d["big"], f"{off:g}%"


def add_simplified(data):
    for d in data["deals"]:
        for f in ("title", "desc", "cond", "big"):
            if d.get(f + "_zh"):
                d[f + "_sc"] = t2s(d[f + "_zh"])
    for c in data.get("perks", {}).get("cards", []):
        for o in [c, *c["perks"], *c.get("scope_by", {}).values()]:
            for f in ("scope", "title", "what"):
                if o.get(f + "_zh"):
                    o[f + "_sc"] = t2s(o[f + "_zh"])
    for c in data.get("perks", {}).get("lounges", {}).get("cards", []):
        for f in ("card", "visits"):
            c[f + "_sc"] = t2s(c[f + "_zh"])
    for g in data.get("programs", {}).get("programs", []):
        for r in [*g.get("rows", []), *g.get("map", [])]:
            if r.get("label_zh"):
                r["label_sc"] = t2s(r["label_zh"])
            if r.get("vals_zh"):
                r["vals_sc"] = [t2s(v) for v in r["vals_zh"]]
        for o in [g, *g["tiers"], *g["links"]]:
            for f in ("note", "need", "perks", "title", "what"):
                if o.get(f + "_zh"):
                    o[f + "_sc"] = t2s(o[f + "_zh"])


def deal_id(d):
    """The same id the page computes: site + ":" + codes joined with "|", or the title when there are no codes."""
    return d["site"] + ":" + ("|".join(d["codes"]) if d.get("codes") is not None else d["title"])


def fetch_votes(url=VOTES_URL):
    """The Worked / Didn't work counts from the live site. Any problem means "no votes"; the build carries on."""
    try:
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        return r.json()
    except (requests.RequestException, ValueError) as e:
        print(f"No votes this time ({type(e).__name__}); building without them.")
        return {}


def clean_votes(raw, ids):
    """Keep only well-formed [yes, no, lastYesDay] entries for deals we know. Anyone can post votes,
    so nothing from the vote service goes into the page unchecked."""
    v = raw.get("v") if isinstance(raw, dict) else None
    good = {}
    for key, val in (v.items() if isinstance(v, dict) else []):
        if key not in ids or not isinstance(val, list) or len(val) != 3:
            continue
        yes, no, day = val
        if all(type(n) is int and n >= 0 for n in (yes, no)) and \
                (day is None or (isinstance(day, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", day))):
            good[key] = [yes, no, day]
    return good


def apply_votes(data, votes):
    """Untested + 2 people say it worked and nobody says it didn't -> Ready, checked on the last "worked" day.
    Ready or Card only + 2 or more say it didn't work, and they outnumber "worked" -> Untested."""
    for d in data["deals"]:
        yes, no, day = votes.get(deal_id(d), (0, 0, None))
        if d["status"] == "unconfirmed" and yes >= 2 and no == 0 and day:
            d["status"], d["checked"] = "active", day
        elif d["status"] in ("active", "restricted") and no >= 2 and no > yes:
            d["status"] = "unconfirmed"


def add_stale(data, today, votes=None):
    """Hand-entered Ready / Card only deals nobody has confirmed in STALE_DAYS get "stale": true.
    The page then shows them as Untested ("Worth a try"). Two "worked" votes and no "didn't work" in that
    time count as a check: the page shows the last "worked" day as the checked date."""
    limit = (dt.date.fromisoformat(today) - dt.timedelta(days=STALE_DAYS)).isoformat()
    for d in data["deals"]:
        yes, no, day = (votes or {}).get(deal_id(d), (0, 0, None))
        if d["status"] in ("active", "restricted") and yes >= 2 and no == 0 and day and day >= limit:
            d["checked"] = max(day, d.get("checked") or "")
        if d["status"] in ("active", "restricted") and d.get("found", "manual") == "manual" \
                and d.get("codes") and (d.get("checked") or "") < limit:   # tips and member rates have no code to go stale
            d["stale"] = True


def drop_old_expired(data, today):
    """Leave out deals that ended more than EXPIRED_DAYS ago. They stay in data/deals.json.
    "Ended" is the end date or the last day the scraper saw the code, whichever is earlier."""
    limit = (dt.date.fromisoformat(today) - dt.timedelta(days=EXPIRED_DAYS)).isoformat()

    def old(d):
        ended = d["status"] == "expired" or (d.get("expires") or today) < today
        days = [x for x in (d.get("expires"), d.get("lastSeen") or d.get("checked") or d.get("firstSeen")) if x]
        return ended and bool(days) and min(days) < limit
    data["deals"] = [d for d in data["deals"] if not old(d)]


def slim(data):
    """Make the page lighter: drop what it never reads, and text that only repeats another language
    (the page falls back 简体 -> 繁體 -> English by itself)."""
    for s in data["sites"].values():              # the page shows no site notes
        for f in ("note", "note_zh", "note_sc"):
            s.pop(f, None)
    for d in data["deals"]:
        for f in NOT_FOR_PAGE:
            d.pop(f, None)
        if d.get("kind") == "code":               # the page assumes "code"
            del d["kind"]
        if d["status"] == "expired":              # expired deals show no link
            d.pop("src", None)
        for f in ("title", "desc", "cond", "big"):
            if d.get(f + "_sc") == d.get(f + "_zh"):
                d.pop(f + "_sc", None)
            if d.get(f + "_zh") in ("", d.get(f)):
                d.pop(f + "_zh", None)
        for f in ("expires", "src", "card", "checked", "firstSeen"):
            if d.get(f) is None:
                d.pop(f, None)


def qr_svg(url):
    """A QR code for the Share sheet, as a small inline picture (no image file, no outside service)."""
    q = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M)
    q.add_data(url)
    q.make(fit=True)
    rows = q.get_matrix()
    path = "".join(f"M{x} {y}h1v1h-1z" for y, row in enumerate(rows) for x, on in enumerate(row) if on)
    # The page names the picture in the reader's language (see renderText in template.html).
    return (f'<svg class="qr" viewBox="0 0 {len(rows)} {len(rows)}" role="img" aria-label="QR" '
            f'shape-rendering="crispEdges"><path d="{path}"/></svg>')


def fill(html, marker, text, what):
    if marker not in html:
        raise SystemExit(f"BUILD FAILED: template.html has no {marker} marker ({what}). The page was not changed.")
    return html.replace(marker, text, 1)


def build(data_path, out, template=ROOT / "template.html", votes=None, keep_avoid=False,
          today=None, min_live=MIN_LIVE, min_kb=MIN_KB):
    today = today or dt.date.today().isoformat()
    data = json.loads(Path(data_path).read_text(encoding="utf-8"))
    data.pop("pageLog", None)                     # the scraper's own notes, not for the page
    # "avoid" entries are notes to yourself (fake codes, company-only rate numbers).
    # They stay in deals.json so the scraper won't re-add them, but the public page leaves them out.
    if not keep_avoid:
        data["deals"] = [d for d in data["deals"] if d["status"] != "avoid"]
    drop_old_expired(data, today)
    data["votes"] = clean_votes(votes, {deal_id(d) for d in data["deals"]})
    apply_votes(data, data["votes"])
    add_stale(data, today, data["votes"])
    ids = [deal_id(d) for d in data["deals"] if d["status"] != "expired"]
    live = sum(d["status"] not in ("expired", "avoid") for d in data["deals"])
    if live < min_live:
        raise SystemExit(f"BUILD FAILED: only {live} live deals (expected at least {min_live}). "
                         "data/deals.json looks damaged. The page was not changed.")
    # Card perks for the Perks tab, kept by hand in data/perks.json.
    for name in ("perks", "programs"):
        extra = Path(data_path).parent / f"{name}.json"
        if extra.exists():
            data[name] = json.loads(extra.read_text(encoding="utf-8"))
            data[name].pop("_help", None)
    for s in data["sites"].values():
        if s.get("color"):
            s["color"] = readable(s["color"])
    add_english_discount(data)
    add_simplified(data)
    add_cats(data)
    slim(data)
    html = Path(template).read_text(encoding="utf-8")

    # Interface words: copy the 繁體 block and convert it to 简体.
    hant = re.search(r"/\*HANT\*/(.*?)/\*END_HANT\*/", html, re.S)
    if not hant:
        raise SystemExit("BUILD FAILED: template.html has no /*HANT*/ ... /*END_HANT*/ block (the 繁體 words). "
                         "The page was not changed.")
    html = fill(html, "/*__HANS__*/{}", t2s(hant.group(1), ui=True), "where the 简体 words go")

    # "</" inside a JSON string would close the <script> tag early.
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = fill(html, "/*__DATA__*/null", payload, "where the deals go")
    if "<!--__QR__-->" in html:                   # the Share sheet's QR code
        html = html.replace("<!--__QR__-->", qr_svg(SITE_URL), 1)
    kb = len(html.encode("utf-8")) // 1024
    if kb < min_kb:
        raise SystemExit(f"BUILD FAILED: the page came out at {kb} KB (expected at least {min_kb} KB). "
                         "The page was not changed.")

    # Offline support: the cache is named after the data date and the page itself, so any new page refreshes it.
    version = f"{data.get('updated') or today}-{hashlib.sha1(html.encode('utf-8')).hexdigest()[:8]}"
    sw = (ROOT / "sw.js").read_text(encoding="utf-8")
    if "__VERSION__" not in sw:
        raise SystemExit("BUILD FAILED: sw.js has no __VERSION__ marker. The page was not changed.")
    sw = sw.replace("__VERSION__", version)

    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    # Ids of every deal that is not expired, for the vote service to check votes against.
    (out.parent / "ids.json").write_text(json.dumps(ids, ensure_ascii=False), encoding="utf-8")
    (out.parent / "sw.js").write_text(sw, encoding="utf-8")
    # Home-screen icon and app name for "Add to Home Screen".
    shutil.copytree(ROOT / "icons", out.parent / "icons", dirs_exist_ok=True, ignore=shutil.ignore_patterns("og.*"))
    # The picture chat apps show beside a shared link. Made once from icons/og.html (see README).
    shutil.copyfile(ROOT / "icons" / "og.png", out.parent / "og.png")
    manifest = {
        "name": "Jeuksou 著數碼", "short_name": "Jeuksou", "start_url": "./", "scope": "./",
        "description": "Promo codes that work in Hong Kong",
        "display": "standalone", "background_color": BG_LIGHT, "theme_color": BG_LIGHT,
        # Phones that know this key use the dark colours in dark mode; the others ignore it.
        "color_scheme_dark": {"background_color": BG_DARK, "theme_color": BG_DARK},
        "icons": [{"src": f"icons/icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png", "purpose": "any maskable"} for n in (192, 512)],
    }
    (out.parent / "manifest.webmanifest").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    stale = sum(bool(d.get("stale")) for d in data["deals"])
    print(f"Built {out} ({len(data['deals'])} deals, {live} not expired, {stale} need re-checking, "
          f"{len(data['votes'])} with votes, {kb} KB)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=ROOT / "data" / "deals.json")
    ap.add_argument("--out", default=ROOT / "public" / "index.html")
    ap.add_argument("--keep-avoid", action="store_true", help='also show "avoid" entries (corporate numbers, fake codes)')
    ap.add_argument("--no-votes", action="store_true", help="don't read the votes from the live site")
    args = ap.parse_args()
    build(args.data, args.out, votes={} if args.no_votes else fetch_votes(), keep_avoid=args.keep_avoid)


if __name__ == "__main__":
    main()
