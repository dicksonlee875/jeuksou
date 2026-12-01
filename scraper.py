#!/usr/bin/env python3
"""著數碼 scraper: reads the promo pages in sources.json, finds codes and dates,
and merges them into data/deals.json. No AI, no accounts, just HTTP + regex.

    python scraper.py            # scrape every page, update data/deals.json
    python scraper.py --dry-run  # show what it would add, change nothing
    python scraper.py --file page.html --site klook   # test the parser on a saved page
    python scraper.py --cleanup  # tidy data/deals.json without reading any page
    python scraper.py --triage   # the 20 untested Hong Kong codes most worth trying

Rules it follows:
  * Codes you entered by hand (found: "manual") are never rewritten. Only their
    "lastSeen" date and "sources" list move when the code shows up again on a page.
  * New codes come in as "unconfirmed" with found: "auto", because nobody has
    tried them at checkout yet. A code whose text names a bank, card, wallet or
    membership comes in as "restricted" with that name in "card".
  * Any deal whose end date has passed becomes "expired".
  * An auto-found code that no page has shown for STALE_DAYS becomes "expired", but
    only when one of its pages loaded this run. If it shows up again it comes back.
  * Auto-found codes from pages taken out of sources.json become "expired".
  * The run fails (exit code 1) when more than a quarter of the pages don't load.
"""
import argparse
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "deals.json"
SOURCES = ROOT / "sources.json"
STALE_DAYS = 21
MAX_FAILED = 0.25          # the run fails when more than this share of pages don't load
TODAY = dt.date.today()
BOT = "JeuksouBot"
# An honest name, so site owners can see who is reading and block it in robots.txt if they want.
UA = f"Mozilla/5.0 (compatible; {BOT}/1.0; promo code wallet, reads public pages every few days)"

# ---------- code detection ----------
# A code is 5-20 capital letters/digits (dashes allowed inside).
CODE_RE = re.compile(r"(?<![A-Za-z0-9$¥£€-])([A-Z0-9](?:[A-Z0-9-]{3,18})[A-Z0-9])(?![A-Za-z0-9-])")
# Words near a code that say "this is a promo code".
CODE_WORDS = re.compile(r"code|coupon|promo|voucher|claim|輸入|優惠碼|折扣碼|代碼|優惠代碼|促銷碼|序號|券|領取|複製", re.I)
# Capitalised words that look like codes but are not.
STOP = set("""
HKD USD EUR GBP RMB CNY JPY TWD MOP AUD SGD HTTPS HTTP HTML WWW COM APP IOS ANDROID FAQ
VISA MASTERCARD UNIONPAY AMEX HSBC CITI DBS BEA BOC SCB AEON PAYME ALIPAYHK ALIPAY OCTOPUS WECHAT
KLOOK AGODA EXPEDIA TRIP BOOKING HERTZ AVIS SIXT EUROPCAR IHERB HKTVMALL TAOBAO ZALORA DYSON CROCS
WATSONS AIRALO TRAINLINE KEETA FOODPANDA PANDAMART PANDAPRO OPODO EDREAMS KIWI SKYSCANNER RENTALCARS
GENIUS PRIME PREMIER CHEERS ESIM VIP SALE FLASH FREE NEW OFF GET SHOP DEAL DEALS BEST UPDATE UPDATED
COPY CODE CODES PROMO COUPON VOUCHER TERMS EXPIRES EXPIRED VERIFIED MONDAY TUESDAY WEDNESDAY THURSDAY
FRIDAY SATURDAY SUNDAY JANUARY FEBRUARY MARCH APRIL JUNE JULY AUGUST SEPTEMBER OCTOBER NOVEMBER DECEMBER
COVID19 ISO9001 MP4 JPEG PNG WEBP UTF8 HK01 4K 5G 3D BLACK FRIDAY CYBER DOUBLE SINGLES 88VIP CASHBACK
""".split())


UNIT_RE = re.compile(r"(HKD|USD|NTD|TWD|RMB|CNY|JPY|KRW|SGD|MYR|THB|EUR|GBP|AUD|MOP)\d[\d,]*|\d+(MB|GB|TB|KM|KG|ML|MM|CM|HZ|MAH|W|K|P|G)")
# All-letter words (HALLOWEEN, CASHBACK) only count when the page labels them, e.g. "code: X" or "優惠碼【X】".
LABEL_BEFORE = re.compile(r"(code|coupon|promo|voucher|碼|代碼)\W{0,4}$", re.I)
# Text about insurance or other side offers that blogs place next to their articles.
OFF_TOPIC = re.compile(r"投保|保費|保險|保障|insur|policy holder|卓健|信用卡申請|開戶", re.I)


def looks_like_code(tok):
    if tok in STOP or tok.replace("-", "") in STOP:
        return False
    if UNIT_RE.fullmatch(tok):
        return False
    core = tok.replace("-", "")
    if core.isdigit():                       # phone numbers, prices, years
        return False
    if re.fullmatch(r"(19|20)\d\d\w*", core) and len(core) <= 6:
        return False
    letters = sum(c.isalpha() for c in core)
    digits = sum(c.isdigit() for c in core)
    if letters and digits:
        return True
    return letters >= 6                      # all-letter codes like WELCOMEHK


# ---------- dates ----------
MONTHS = {m: i for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
MONTH_RX = "|".join(MONTHS)
# (pattern, how to read it). "dmy" is a numeric date that could be day-first or month-first.
DATE_PATTERNS = [
    # Year first. It must not start inside a day-first date ("1/12/2026-5/1/2027" is two dates).
    (re.compile(r"(?<![\d/.-])(20\d\d)[-/.](\d{1,2})[-/.](\d{1,2})(?![/\d])"), lambda m: (m[1], m[2], m[3])),
    (re.compile(r"(20\d\d)\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"), lambda m: (m[1], m[2], m[3])),
    (re.compile(r"(\d{1,2})/(\d{1,2})/(20\d\d)"), "dmy"),
    (re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(20\d\d)"), lambda m: (m[3], m[2], m[1])),
    (re.compile(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d\d)"), lambda m: (m[3], m[1], m[2])),
    (re.compile(r"(?<![\d年])(\d{1,2})\s*月\s*(\d{1,2})\s*日"), lambda m: (None, m[1], m[2])),  # 10月31日, no year
]
# A date only counts as an end date when one of these sits just before it...
# Bare "by" and "to" are not here: "Posted by Amy on 30 Nov" and "up to 10% off" are not about an end.
END_WORDS = re.compile(r"until|till|through|expir|\bends?\b|\bending\b|valid|\bbefore\b|deadline|"
                       r"\b(?:book|use|redeem|travel|stay|order|apply|purchase|pay|buy)\s+by\b|"
                       r"至|截止|到期|有效|期限|為止|止於", re.I)
# ...or just after it ("31/12 前", "12月31日止")...
END_AFTER = re.compile(r"\s*(或之前|之前|前|為止|止|截止|到期)")
# ...or when it closes a range ("1 Oct - 31 Dec 2026").
RANGE_BEFORE = re.compile(r"(?:\d|日|" + MONTH_RX + r")[a-z]*\.?\s*(?:[-–—~〜]|\s(?:to|till)\s)\s*$", re.I)
# The day a page was written, or a code was added or tested, is never an end date.
POSTED = re.compile(r"post|updat|publish|modified|written|\badded\b|verified|\bchecked\b|\btested\b|"
                    r"更新|發佈|發布|刊登|發表|出版|新增", re.I)
# Nor is the day an offer starts ("valid from 1 Dec", "由 12月1日").
START_BEFORE = re.compile(r"(?:\bfrom|\bstarts?|\bstarting|\bbegins?|\bsince|由|自)\s*(?:on\s+)?[:：]?\s*$", re.I)


def to_date(y, mo, d):
    try:
        if not str(mo).isdigit():
            mo = MONTHS.get(str(mo)[:3].lower())
            if not mo:
                return None
        mo, d = int(mo), int(d)
        if y is None:                         # no year: pick the nearest future-ish one
            y = TODAY.year
            cand = dt.date(y, mo, d)
            if (TODAY - cand).days > 60:
                cand = dt.date(y + 1, mo, d)
            return cand
        return dt.date(int(y), mo, d)
    except (ValueError, TypeError):
        return None


def find_dates(text, day_first=True):
    """Return [(date, is_end_date)] found in text. 05/01/2027 is 5 January unless day_first is False
    (pages for the United States); 12/31/2026 can only be read one way, so it is read that way."""
    out, taken = [], []
    for rx, parts in DATE_PATTERNS:
        for m in rx.finditer(text):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            if parts == "dmy":
                dmy, mdy = to_date(m[3], m[2], m[1]), to_date(m[3], m[1], m[2])
                d = (dmy or mdy) if day_first else (mdy or dmy)
            else:
                d = to_date(*parts(m))
            if not d or not (TODAY - dt.timedelta(days=400) <= d <= TODAY + dt.timedelta(days=900)):
                continue
            taken.append((m.start(), m.end()))
            if re.match(r"\s*(\d{1,2}:\d\d)?\s*(開搶|開賣|開始|起|starts?)", text[m.end():m.end() + 12], re.I):
                continue                          # when a sale opens, not when it ends
            before = text[max(0, m.start() - 25):m.start()]
            ends = [e.start() for e in END_WORDS.finditer(before)]
            posted = [e.end() for e in POSTED.finditer(before)]
            if START_BEFORE.search(before):
                is_end = False                    # "valid from 1 Dec 2026"
            elif posted and not (ends and ends[-1] >= posted[-1]):
                is_end = False                    # "Updated 1 Dec 2026"
            else:
                is_end = bool(ends or RANGE_BEFORE.search(before) or END_AFTER.match(text[m.end():m.end() + 6]))
            out.append((d, is_end))
    return out


def pick_expiry(text, day_first=True, any_date=False):
    """The end date in text, or None. A date with no end word beside it is ignored, unless any_date is
    set (for a table cell under an "Expiry" heading, where every date is about the offer period)."""
    ends = [d for d, e in find_dates(text or "", day_first) if e or any_date]
    return max(ends) if ends else None


# ---------- cards ----------
# Banks, wallets and memberships a code can be tied to: (name saved in "card", how pages write it).
_CASE = re.I
BANKS = [(n, re.compile(rx, f)) for n, rx, f in [
    ("HSBC", r"HSBC|滙豐|匯豐", _CASE), ("Hang Seng", r"Hang Seng|恒生|恆生", _CASE),
    ("Citi", r"\bCiti(?:bank)?\b|花旗", _CASE), ("DBS", r"\bDBS\b|星展", _CASE),
    ("BOC", r"\bBOC\b|Bank of China|中銀|中國銀行", _CASE), ("BEA", r"\bBEA\b|東亞", _CASE),
    ("Standard Chartered", r"Standard Chartered|\bSCB\b|渣打", _CASE), ("AEON", r"\bAEON\b", _CASE),
    ("Amex", r"\bAmex\b|American Express|美國運通", _CASE), ("CCB", r"\bCCB\b|建行|建設銀行", _CASE),
    ("ICBC", r"\bICBC\b|工銀|工商銀行", _CASE), ("Dah Sing", r"Dah Sing|大新", _CASE),
    ("Fubon", r"\bFubon\b|富邦", _CASE), ("CNCBI", r"\bCNCBI\b|信銀國際", _CASE),
    ("WeWa", r"\bWeWa\b|EarnMORE", _CASE), ("Mox", r"\bMox\b", 0), ("ZA Bank", r"\bZA (?:Bank|Card)\b|眾安", _CASE),
    ("livi", r"\blivi\b", _CASE), ("PrimeCredit", r"PrimeCredit|安信", _CASE),
    ("UOB", r"\bUOB\b|大華銀行", 0), ("OCBC", r"\bOCBC\b|華僑銀行", 0), ("Maybank", r"\bMaybank\b", _CASE),
    ("Chase", r"\bChase\b", 0), ("Capital One", r"\bCapital One\b", 0), ("Revolut", r"\bRevolut\b", _CASE),
    ("PayMe", r"\bPayMe\b", _CASE), ("AlipayHK", r"Alipay\s?HK|支付寶|\bAlipay\b", _CASE),
    ("WeChat Pay", r"WeChat Pay|微信支付", _CASE), ("Octopus", r"\bOctopus\b|八達通", _CASE),
    ("Tap & Go", r"Tap ?& ?Go|拍住賞", _CASE), ("PayPal", r"\bPayPal\b", _CASE),
    ("Apple Pay", r"Apple Pay", _CASE), ("Google Pay", r"Google Pay", _CASE),
    ("Atome", r"\bAtome\b", _CASE), ("Klarna", r"\bKlarna\b", _CASE),
    ("Amazon Prime", r"Amazon Prime|\bPrime members?\b", _CASE), ("Asia Miles", r"Asia Miles|亞洲萬里通", _CASE),
    ("pandapro", r"pandapro", _CASE), ("yuu", r"\byuu\b", _CASE), ("MoneyBack", r"MoneyBack|易賞錢", _CASE),
]]
# Card networks count only when no bank or wallet is named ("HSBC Visa" is an HSBC code).
NETWORKS = [(n, re.compile(rx, f)) for n, rx, f in [
    ("Visa", r"\bV(?:isa|ISA)\b(?![ -](?:application|on arrival|free|requirements?|waiver|exempt))", 0),
    ("Mastercard", r"Master\s?card|萬事達", _CASE), ("UnionPay", r"Union\s?Pay|銀聯", _CASE),
    ("JCB", r"\bJCB\b", 0),
]]
OTHER_BANK = re.compile(r"([一-鿿]{2,4}銀行)")       # banks not in the list, e.g. 玉山銀行


def find_card(text):
    """The card, wallet or membership the text names, or None. Several names are joined with " / "."""
    text = text or ""
    hits = [n for n, rx in BANKS if rx.search(text)] or [n for n, rx in NETWORKS if rx.search(text)]
    if not hits:
        hits = list(dict.fromkeys(OTHER_BANK.findall(text)))
    return " / ".join(hits) or None


# Coupon hubs print stats beside each code ("31% of the cart", "$2,598.42" saved, "4 days ago").
STATS = re.compile(r"of the cart|median discount|website showed|verification details|days? ago|yesterday|in the last \d+ days|"
                   r"across every cart|before this offer applies|cart has to reach|same checks as|still worth a try|published this code|"
                   r"code checks?|saved in total|recalculated|seen on the store|^\d+ of \d+$|^" + r"(?:US\$|\$|£|€)\s?[\d,]+\.\d\d$|"
                   r"shoppers?|▸|✕|\bused \d[\d,]* times?|\d[\d,]* (?:uses|used|people)\b|success rate|code confidence|likely to work|"
                   r"^worth a try$|how we verify|offer evidence|real cart totals|only a few checks|small count mostly|"
                   r"^saves? ~|^community$|last (?:used|worked|verified)|worked for|^verified$|^[\W\d]*$", re.I)

# ---------- discount ----------
MONEY = r"(?:HK\$|HKD|US\$|USD|NT\$|NTD|RMB|S\$|A\$|\$|¥|£|€)\s?\d[\d,]*(?:\.\d+)?"
BIG_RE = [
    re.compile(r"(\d{1,2}(?:\.\d)?\s?%)"),
    re.compile(r"(?<![\d.,])(\d{1,2}(?:\.\d)?\s?折)(?!扣)"),
    re.compile(r"(買一送一|buy one get one|1\s?\+\s?1)", re.I),
    re.compile(r"(?:減|off\s)\s*(" + MONEY + ")", re.I),
    re.compile(r"(" + MONEY + r")\s*off", re.I),
    # Any amount that isn't a minimum spend ("滿 HK$500", "over $500", "min. $500").
    re.compile(r"(?<!滿)(?<!滿 )(?<!over )(?<!min\. )(?<!minimum )(" + MONEY + ")", re.I),
]


def pick_big(text):
    for rx in BIG_RE:
        m = rx.search(text)
        if m:
            v = re.sub(r"\s+", "", m.group(1))
            if v.lower() in ("買一送一", "buyonegetone"):
                return "1+1"
            return v.replace("HKD", "HK$").replace("USD", "US$").replace("NTD", "NT$")
    return "New"


# ---------- page parsing ----------
# Table headings that say what a column holds.
HEAD_CODE = re.compile(r"code|coupon|voucher|優惠碼|折扣碼|代碼|促銷碼|序號", re.I)
HEAD_END = re.compile(r"expir|valid|until|deadline|period|\bends?\b|\bdates?\b|有效|到期|截止|期限|優惠期|預訂期|日期", re.I)
# ...unless the column is about when the code was posted or when the offer starts ("Date added").
HEAD_NOT_END = re.compile(POSTED.pattern + r"|start|開始|起始", re.I)
HEAD_CARD = re.compile(r"card|bank|payment|wallet|信用卡|銀行|付款|支付|適用卡", re.I)
# A code shown in brackets, e.g. 【VISAHK8】, on a line about an offer.
OFFER_WORDS = re.compile(r"優惠|折|減|off\b|%|save|discount", re.I)
CLAIM = re.compile(r"先領取|須領取|需領取|領取後|領取優惠碼|claim (?:it|the code|your code|first)|must be claimed", re.I)


def page_lines(html):
    """Return (lines of text, codes in copy buttons, bold words, table rows).
    Each table row becomes one line, "cell | cell | cell", so a code, its card and its end date stay together.
    rows maps that line to {"cells": [...], "heads": [...]} (heads is empty when the table has no heading row)."""
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "noscript", "svg", "nav", "footer", "header", "form", "aside", "iframe"]):
        t.decompose()
    junk = re.compile(r"sidebar|widget|related|popup|modal|banner|advert|\bads?\b|newsletter|subscribe|cookie|comment|share|recommend", re.I)
    for t in soup.find_all(True):
        if getattr(t, "decomposed", False) or t.attrs is None:   # inside something already removed
            continue
        attrs = " ".join([t.get("id") or ""] + (t.get("class") or []))
        if junk.search(attrs) and t.name not in ("html", "body", "main", "article"):
            t.decompose()
    # Codes hidden in copy-to-clipboard buttons or data attributes.
    attr_codes = set()
    for el in soup.find_all(True):
        for a in ("data-code", "data-clipboard-text", "data-coupon", "data-promo"):
            v = el.get(a)
            if v and CODE_RE.fullmatch(v.strip().upper()):
                attr_codes.add(v.strip().upper())
    strong = {t.get_text(strip=True).upper() for t in soup.find_all(["code", "strong", "b", "kbd", "mark"])}
    clean = lambda el: re.sub(r"\s+", " ", el.get_text(" ")).strip()
    rows = {}
    for table in soup.find_all("table"):
        if table.find("table"):                    # a layout table: its inner tables hold the rows
            continue
        heads = []
        for n, tr in enumerate(table.find_all("tr")):
            cells = [clean(c) for c in tr.find_all(["th", "td"])]
            if not any(cells):
                continue
            if n == 0 and (tr.find("th") or any(HEAD_CODE.search(c) for c in cells)) \
                    and not any(looks_like_code(m) for c in cells for m in CODE_RE.findall(c)):
                heads = cells
                tr.replace_with("\n")
                continue
            line = " | ".join(c for c in cells if c)
            rows[line] = {"cells": cells, "heads": heads if len(heads) == len(cells) else []}
            tr.replace_with("\n" + line + "\n")
    text = soup.get_text("\n")
    lines = [re.sub(r"\s+", " ", l).strip() for l in text.split("\n")]
    return [l for l in lines if l], attr_codes, strong, rows


def read_row(row, tok, day_first):
    """What a table row says about the code tok: which cell is the offer, the card and the end date."""
    cells, heads = row["cells"], row["heads"]
    role = lambda i, rx: bool(heads) and rx.search(heads[i]) is not None
    in_code_col = any(role(i, HEAD_CODE) and tok in c for i, c in enumerate(cells))
    end_cells = [c for i, c in enumerate(cells)
                 if role(i, HEAD_END) and not role(i, HEAD_CODE) and not role(i, HEAD_NOT_END)]
    card_cells = [c for i, c in enumerate(cells) if role(i, HEAD_CARD) and not role(i, HEAD_CODE)]
    offer = [c for i, c in enumerate(cells)
             if c and c not in end_cells and c not in card_cells
             and not (role(i, HEAD_CODE) or CODE_RE.sub("", c).strip(" -:：") == "")]
    expires = max((d for d in (pick_expiry(c, day_first, any_date=True) for c in end_cells) if d), default=None)
    return {
        "in_code_col": in_code_col,
        "offer": " · ".join(offer),
        "expires": expires or pick_expiry(" ".join(cells), day_first),
        "card": find_card(CODE_RE.sub(" ", " ".join(card_cells + offer))),
    }


def extract(html, page):
    """Return {code: {site, big, expires, card, claim, snippet}} for one page."""
    lines, attr_codes, strong, rows = page_lines(html)
    multi = page.get("sites")
    day_first = page.get("region") != "us"
    expiry = lambda text: pick_expiry(text, day_first)
    found = {}
    current_site = page.get("site")
    seen_count = {}
    for l in lines:
        seen_count[l] = seen_count.get(l, 0) + 1

    def filler(l):
        """Lines that can't describe an offer: repeated boilerplate, bare dates/times, short fragments."""
        bare = CODE_RE.sub("", l).strip()
        return (seen_count.get(l, 0) >= 3 or len(bare) < 8
                or re.fullmatch(r"[\d年月日:/\-\s.]*(開搶|開賣|開始)?", bare) is not None)

    def has_code(l):
        return any(looks_like_code(t) for t in CODE_RE.findall(l))

    for i, line in enumerate(lines):
        if multi:                                 # track which shop this part of the page is about
            low = line.lower()
            for key, words in multi.items():
                if any(w.lower() in low for w in words):
                    current_site = key
                    break
        row = rows.get(line)
        window = " ".join(lines[max(0, i - 1):i + 2] + (row["heads"] if row else []))   # this line and its neighbours
        for m in CODE_RE.finditer(line):
            tok = m.group(1)
            if not looks_like_code(tok):
                continue
            cell = read_row(row, tok, day_first) if row else None
            bracketed = line[:m.start()].endswith(("【", "「", "[")) and line[m.end():m.end() + 1] in ("】", "」", "]") \
                and OFFER_WORDS.search(line) is not None
            in_col = bool(cell and cell["in_code_col"])
            sure = tok in attr_codes or tok in strong or in_col or bracketed
            if not sure and not CODE_WORDS.search(window):
                continue
            if tok.replace("-", "").isalpha() and tok not in attr_codes and not in_col and not bracketed \
                    and not LABEL_BEFORE.search(line[:m.start()]):
                continue
            if not current_site or tok in found:
                continue
            rest = line.replace(tok, "").strip()
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            between = []                          # lines between the offer text and the code
            if cell and len(cell["offer"]) >= 8:
                context = cell["offer"]
            # A short line ("CODE 領取", "優惠碼：CODE") has its description on a line above.
            # Walk up past other code rows to find it.
            elif len(rest) < 15 or seen_count.get(line, 0) >= 3:
                j = i - 1
                while j >= 0 and i - j < 15 and filler(lines[j]):
                    j -= 1
                context = lines[j] if j >= 0 else ""
                between = [l for l in lines[max(j, 0) + 1:i] if not has_code(l)]
            else:
                context = line
            if OFF_TOPIC.search(context + " " + line):
                continue
            if STATS.search(CODE_RE.sub("", context).strip()):   # a coupon-site stat, not the offer
                context = ""
            if STATS.search(nxt):
                nxt = ""
            big = pick_big(context.replace(tok, ""))
            if big == "New" and context is line:
                big = pick_big(nxt)
            after = "" if has_code(nxt) else nxt     # the next line, unless it belongs to another code
            near = [context, line, *between, after]
            found[tok] = {
                "site": current_site,
                "big": big,
                "expires": (cell and cell["expires"]) or next((d for d in map(expiry, near) if d), None),
                # The code's own letters (HSBC800) don't count as naming a card; a bank's own page does.
                "card": (cell["card"] if cell else find_card(CODE_RE.sub(" ", " ".join(near)))) or page.get("card"),
                "claim": CLAIM.search(" ".join(near)) is not None,
                "snippet": context[:200],
            }
    for tok in attr_codes - set(found):           # attribute codes with no text around them
        if looks_like_code(tok) and current_site:
            found[tok] = {"site": page.get("site") or current_site, "big": "New", "expires": None,
                          "card": page.get("card"), "claim": False, "snippet": ""}
    return found


_robots = {}


def allowed(url):
    """Follow each site's robots.txt. If it can't be read, assume reading is allowed."""
    host = urlparse(url)
    base = f"{host.scheme}://{host.netloc}"
    if base not in _robots:
        rp = RobotFileParser()
        try:
            r = requests.get(base + "/robots.txt", headers={"User-Agent": UA}, timeout=15)
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except requests.RequestException:
            rp.parse([])
        _robots[base] = rp
    return _robots[base].can_fetch(BOT, url)


def fetch(url, tries=3):
    if not allowed(url):
        raise RuntimeError("blocked by robots.txt, skipped")
    last = None
    for n in range(tries):
        try:
            r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "en-HK,en;q=0.9,zh-HK;q=0.8"}, timeout=25)
            if r.status_code == 200:
                r.encoding = r.apparent_encoding if not r.encoding or r.encoding.lower() == "iso-8859-1" else r.encoding
                return r.text
            last = f"HTTP {r.status_code}"
            if r.status_code in (403, 404, 410):
                break
        except requests.RequestException as e:
            last = type(e).__name__
        time.sleep(2 * (n + 1))
    raise RuntimeError(last)


# ---------- merge ----------
def auto_text(snippet, host):
    """Title and description for an auto-found code: a short offer line is the title, a long one the
    description, and nothing at all when the page gave no usable text (the card then shows just the code)."""
    clean = snippet.strip(" :：-")
    if 8 <= len(clean) <= 70:
        return {"title": clean, "title_zh": clean, "desc": "", "desc_zh": ""}
    return {"title": "", "title_zh": "", "desc": clean, "desc_zh": clean}


def deal_sources(d):
    """Every page that lists this deal, as [{"url", "official"}]. Older deals only have "src"."""
    return d.get("sources") or ([{"url": d["src"], "official": False}] if d.get("src") else [])


def add_source(d, page):
    sources = deal_sources(d)
    if not any(s["url"] == page["url"] for s in sources):
        sources.append({"url": page["url"], "official": bool(page.get("official"))})
    if d.get("found") == "auto":                  # official pages first; "src" is always the first one
        sources.sort(key=lambda s: not s["official"])
        d["src"] = sources[0]["url"]
    d["sources"] = sources


RETIRED = {
    "stale": ("No source has listed this code since {}.", "自 {} 起再沒有來源列出這個優惠碼。"),
    "removed": ("Its source page is no longer read (last seen {}).", "已不再讀取它的來源頁面（最後見於 {}）。"),
}


def retire(d, why):
    """Expire an auto-found code in a way that can be undone when a page lists it again."""
    d["prevStatus"], d["status"], d["retired"] = d["status"], "expired", why
    d["cond"], d["cond_zh"] = (t.format(d.get("lastSeen") or "?") for t in RETIRED[why])


def revive(d, today):
    """A retired code that a page lists again goes back to the status it had."""
    old_style = d.get("cond", "").startswith("No source has listed this code")
    if d["status"] != "expired" or not (d.get("retired") or old_style) or (d.get("expires") or today) < today:
        return
    d["status"] = d.pop("prevStatus", "unconfirmed")
    d.pop("retired", None)
    d["cond"] = d["cond_zh"] = ""


def retire_removed(data, pages):
    """Expire auto-found codes whose pages are all gone from sources.json. Safe to run again and again."""
    urls = {p["url"] for p in pages}
    n = 0
    for d in data["deals"]:
        if d.get("found") == "auto" and d["status"] not in ("expired", "avoid") \
                and not any(s["url"] in urls for s in deal_sources(d)):
            retire(d, "removed")
            n += 1
    return n


def tidy_auto(deals):
    """Fix auto-found codes saved by older versions: drop coupon-site stat text used as a title,
    and mark codes that name a card as card-only."""
    for d in deals:
        if d.get("found") != "auto":
            continue
        for f in ("title", "desc"):
            if d.get(f) and STATS.search(d[f]):
                d[f] = d[f + "_zh"] = ""
        if d["status"] == "unconfirmed" and not d.get("card"):
            card = find_card(CODE_RE.sub(" ", f"{d.get('title', '')} {d.get('desc', '')}"))
            if card:
                d["status"], d["card"] = "restricted", card


def merge(data, found_by_page, loaded=None):
    """Add what the pages showed to data. loaded is the set of page urls that loaded and showed codes this
    run: an auto-found code is only retired for not being listed when one of its own pages is in it."""
    if loaded is None:
        loaded = {page["url"] for page, found in found_by_page if found}
    today = TODAY.isoformat()
    deals = data["deals"]
    known = {}
    for d in deals:
        for c in d.get("codes") or []:
            known[(d["site"], c)] = d
    added, seen = [], set()
    fetched = {page["url"] for page, found in found_by_page}
    dated = set()                                 # codes a page gave an end date for on this run
    # The same code on pages about different shops is the blog's own promotion, not the shop's.
    shops_per_code = {}
    for page, found in found_by_page:
        for code, f in found.items():
            shops_per_code.setdefault(code, set()).add(f["site"])
    shared = {c for c, shops in shops_per_code.items() if len(shops) > 1}
    # Coupon hubs list other brands' codes on a shop's page. Skip a code whose text names another
    # brand and not this shop.
    names = {k: v["name"].lower().split(" /")[0].split(".")[0] for k, v in data["sites"].items()}
    # Brand names that are also everyday words ("your next trip", "budget") don't count.
    generic = {"trip", "next", "target", "national", "united", "american", "delta", "boots", "budget", "grab", "bolt", "chope", "scoot", "ana", "peach"}
    others = (set(names.values()) | {"kayak", "priceline", "cheapflights", "momondo", "hotwire", "orbitz", "travelocity", "farfetch", "tahiti"}) - generic
    named = lambda n, low: re.search(r"(?<![a-z])" + re.escape(n) + r"(?![a-z])", low) is not None

    def other_brand(site, text):
        low = text.lower()
        own = names.get(site, "")
        return not named(own, low) and any(named(o, low) for o in others - {own})

    groups = {}
    for page, found in found_by_page:
        host = urlparse(page["url"]).netloc.replace("www.", "")
        for code, f in found.items():
            site = f["site"]
            if site not in data["sites"] or code in shared or other_brand(site, f["snippet"]):
                continue
            key = (site, code)
            exp = f["expires"].isoformat() if f["expires"] else None
            if key in known:
                d = known[key]
                d["lastSeen"] = today
                seen.add(id(d))
                add_source(d, page)
                if d.get("found") == "auto":
                    if exp:
                        dated.add(id(d))
                    # Take the page's end date when the code has none or the page now shows a later one.
                    # A date before the day the code was first seen is a misread, not an end date.
                    if exp and exp >= d.get("firstSeen", today) and exp > (d.get("expires") or ""):
                        if d["status"] == "expired" and d.get("expires") and exp >= today and not d.get("retired"):
                            d["status"] = "unconfirmed"       # the shop extended a code that had run out
                        d["expires"], d["expiresFrom"] = exp, "auto"
                    revive(d, today)
                    if f.get("card") and not d.get("card") and d["status"] == "unconfirmed":
                        d["status"], d["card"] = "restricted", f["card"]
                continue
            if exp and exp < today:               # the page still lists a code that has already ended
                continue
            snippet = f["snippet"] or code
            gkey = (site, page["url"], snippet)
            if f["snippet"] and gkey in groups:          # same offer, another code (e.g. one per card)
                g = groups[gkey]
                g["codes"].append(code)
                known[key] = g
                continue
            card = f.get("card")
            d = {
                "site": site, "cat": page.get("cat", "Shopping"), "big": f["big"],
                "codes": [code], "kind": "code",
                **auto_text(snippet, host),
                "cond": "", "cond_zh": "",                # the page shows "Found <firstSeen>" instead
                "expires": exp, "status": "restricted" if card else "unconfirmed", "src": page["url"],
                "sources": [{"url": page["url"], "official": bool(page.get("official"))}],
                "found": "auto", "firstSeen": today, "lastSeen": today,
            }
            if exp:
                d["expiresFrom"] = "auto"
            if card:
                d["card"] = card
            if f.get("claim"):
                d["claim"] = True
            if f["big"] == "New":
                d["big_zh"] = "新"
            deals.append(d)
            known[key] = d
            groups[gkey] = d
            added.append(d)
    # An end date read from a page goes away when every page of the code loaded and none shows a date
    # any more: it was a misread (a posting date), or the shop took the limit off. The code comes back.
    for d in deals:
        if d.get("expiresFrom") == "auto" and id(d) in seen and id(d) not in dated \
                and all(s["url"] in fetched for s in deal_sources(d)):
            d["expires"] = None
            del d["expiresFrom"]
            if d["status"] == "expired" and not d.get("retired"):
                d["status"] = "restricted" if d.get("card") else "unconfirmed"
    tidy_auto(deals)
    # Expire by date, and retire auto codes nobody has listed for a while.
    expired = 0
    for d in deals:
        if d["status"] in ("expired", "avoid"):
            continue
        if d.get("expires") and d["expires"] < today:
            d["status"] = "expired"; expired += 1
        elif d.get("found") == "auto" and d.get("lastSeen") and \
                (TODAY - dt.date.fromisoformat(d["lastSeen"])).days > STALE_DAYS and \
                any(s["url"] in loaded for s in deal_sources(d)):
            retire(d, "stale")
            expired += 1
    return added, expired


# ---------- triage ----------
def triage(data, limit=20):
    """The untested codes for Hong Kong shops most worth trying by hand: listed by an official page first,
    then by more pages, then with a known end date, then most recently seen."""
    hk = {k for keys in data.get("regions", {}).get("hk", {}).values() for k in keys}
    untested = [d for d in data["deals"] if d["site"] in hk and d.get("codes") and not d.get("checked")
                and (d["status"] == "unconfirmed" or (d["status"] == "restricted" and d.get("found") == "auto"))]
    rank = lambda d: (any(s["official"] for s in deal_sources(d)), len(deal_sources(d)),
                      bool(d.get("expires")), d.get("lastSeen") or "")
    return sorted(untested, key=rank, reverse=True)[:limit]


def print_triage(data):
    picks = triage(data)
    print(f"Untested Hong Kong codes most worth trying ({len(picks)}):\n")
    for n, d in enumerate(picks, 1):
        src = deal_sources(d)
        official = "official page" if any(s["official"] for s in src) else "not official"
        print(f"{n:>2}. {data['sites'][d['site']]['name']:<14} {' / '.join(d['codes'])}")
        print(f"    {d.get('big') or '?'} · {d.get('card') or 'any payment'} · ends {d.get('expires') or '?'} · "
              f"{len(src)} page{'s' * (len(src) != 1)}, {official} · last seen {d.get('lastSeen') or '?'}")
        print(f"    {d.get('title') or d.get('desc') or ''}"[:110])
        print(f"    {src[0]['url'] if src else ''}")
    print('\nAfter you try one at checkout, open data/deals.json, set its "status" to "active" (or "restricted" if it '
          'needs a card) and add "checked": "' + TODAY.isoformat() + '".')


def too_many_failed(failed, total):
    return total > 0 and failed / total > MAX_FAILED


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="show changes, don't save")
    ap.add_argument("--file", help="parse a saved HTML file instead of fetching")
    ap.add_argument("--site", help="site key for --file")
    ap.add_argument("--region", help="region for --file (us reads 05/01/2027 as 1 May)")
    ap.add_argument("--cleanup", action="store_true", help="tidy data/deals.json without reading any page")
    ap.add_argument("--triage", action="store_true", help="print the 20 untested Hong Kong codes most worth trying")
    args = ap.parse_args(argv)

    data = json.loads(DATA.read_text(encoding="utf-8"))
    pages = json.loads(SOURCES.read_text(encoding="utf-8"))["pages"]
    if args.triage:
        print_triage(data)
        return 0

    results, ok_sites, failed, loaded = [], set(), [], set()
    log = data.get("pageLog", {})                 # per page: the last day it loaded, or why it didn't
    # Pages that have loaded before. Only these count toward "too many failed": a page that is always
    # blocked is a page to remove, not an outage. On the very first run every page counts.
    worked = {p["url"] for p in pages if log.get(p["url"], {}).get("ok")} or {p["url"] for p in pages}
    if args.file:
        page = {"url": "file://" + args.file, "site": args.site, "cat": "Shopping", "region": args.region}
        found = extract(Path(args.file).read_text(encoding="utf-8", errors="replace"), page)
        results.append((page, found))
        for code, f in found.items():
            print(f"  {code:<18} {f['big']:<8} ends {f['expires'] or '?'}  card {f['card'] or '-'}  {f['snippet'][:60]}")
    elif not args.cleanup:
        for page in pages:
            entry = log.setdefault(page["url"], {})
            try:
                html = fetch(page["url"])
            except RuntimeError as e:
                failed.append((page["url"], str(e)))
                entry["error"] = str(e)
                print(f"  ✗ {page['url']}  ({e})")
                continue
            found = extract(html, page)
            results.append((page, found))
            entry.pop("error", None)
            entry.update(ok=TODAY.isoformat(), codes=len(found))
            if found:                             # a page that loads but shows nothing may be a blocked or empty shell
                loaded.add(page["url"])
            # A key that starts with "_" means "ignore this shop": it is not a site.
            ok_sites.update([page["site"]] if page.get("site") else [k for k in page["sites"] if not k.startswith("_")])
            print(f"  {'✓' if found else '?'} {page['url']}  {len(found)} codes")
            time.sleep(1.5)                       # be polite
        data["pageLog"] = {p["url"]: log[p["url"]] for p in pages}

    added, expired = merge(data, results, loaded)
    removed = 0 if args.file else retire_removed(data, pages)
    for k in ok_sites:
        data["sites"][k]["checked"] = TODAY.isoformat()
    total = 1 if args.file else 0 if args.cleanup else len(pages)
    if total and not args.file:
        data["updated"] = TODAY.isoformat()

    empty = [p["url"] for p, found in results if not found]
    print(f"\nNew codes: {len(added)}   Newly expired: {expired}   From removed pages: {removed}")
    print(f"Pages: {total - len(failed)} loaded, {len(failed)} of {total} failed, {len(empty)} loaded with no codes")
    for d in added:
        print(f"  + {data['sites'][d['site']]['name']:<16} {d['codes'][0]:<18} {d['big']:<8} ends {d['expires'] or '?'}  {d.get('card') or ''}")
    if failed:
        print("\nPages that did not load (their codes are left as they were):")
        for url, why in failed:
            print(f"  ✗ {url}  ({why})")
    never = [(url, why) for url, why in failed if url not in worked]
    if never:
        print("\nPages that have never loaded (remove these from sources.json if this keeps happening):")
        for url, why in never:
            print(f"  ✗ {url}  ({why})")
    if empty and not args.file:
        print("\nPages that loaded but showed no codes (open them in a browser to check):")
        for url in empty:
            print(f"  ? {url}")
    if args.dry_run or args.file:
        print("\n(dry run, nothing saved)")
        return 0
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nSaved {DATA.name}")
    down = sum(url in worked for url, why in failed)
    if not args.file and too_many_failed(down, len(worked)):
        print(f"\nFAILED: {down} of the {len(worked)} pages that loaded before did not load, more than the {MAX_FAILED:.0%} allowed. "
              "Check the list above; if it's a network problem, run again later.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
