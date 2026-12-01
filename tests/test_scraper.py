import copy
import datetime as dt

import pytest

import scraper

D = dt.date


# ---------- dates ----------
@pytest.mark.parametrize("text,want", [
    ("Valid until 31 Dec 2026", D(2026, 12, 31)),
    ("Offer ends 15/01/2027", D(2027, 1, 15)),
    ("Expires 2026-12-31", D(2026, 12, 31)),
    ("valid to 5 Jan 2027", D(2027, 1, 5)),
    ("優惠期至2026年12月31日", D(2026, 12, 31)),
    ("2026年12月31日止", D(2026, 12, 31)),
    ("到期日：2026/12/31", D(2026, 12, 31)),
    ("有效期：2027年1月15日", D(2027, 1, 15)),
    ("截止日期 31/12/2026", D(2026, 12, 31)),
    ("Book 1 Oct 2026 - 28 Feb 2027", D(2027, 2, 28)),
    ("Book by 31 Dec 2026", D(2026, 12, 31)),
    ("Stay from 1 Dec 2026 to 31 Jan 2027", D(2027, 1, 31)),
    ("有效期 1/12/2026-5/1/2027", D(2027, 1, 5)),          # a range with no spaces
    ("Valid 1/11/2026-1/12/2026", D(2026, 12, 1)),
    ("優惠期：1/10/2026-5/1/2027", D(2027, 1, 5)),
])
def test_end_words_make_an_end_date(text, want):
    assert scraper.pick_expiry(text) == want


@pytest.mark.parametrize("text", [
    "Posted on 30 Nov 2026",
    "Last updated: 1 Dec 2026",
    "Published 2026-11-20",
    "更新日期：2026年11月20日",
    "發佈於 2026年11月20日",
    "12 Dec 2026",                       # a bare date says nothing about the end
    "Sale starts 5 Dec 2026",
    "Posted by John on 1 Dec 2026",
    "Updated by admin 30 Nov 2026",
    "Written by Amy, 30 Nov 2026",
    "Up to 10% off 30/11/2026",
    "Added to site 3 Nov 2026",
    "get up to 10% off hotels. Added 30/11/2026",
    "valid from 1 Dec 2026",
    "Verified 30 Nov 2026",
])
def test_posted_and_bare_dates_are_not_end_dates(text):
    assert scraper.pick_expiry(text) is None


def test_ambiguous_numeric_date_is_day_first_outside_the_us():
    assert scraper.pick_expiry("valid until 05/01/2027") == D(2027, 1, 5)
    assert scraper.pick_expiry("valid until 05/01/2027", day_first=False) == D(2027, 5, 1)
    # 12/31 can only be month first, whatever the page
    assert scraper.pick_expiry("valid until 12/31/2026") == D(2026, 12, 31)


# ---------- cards ----------
@pytest.mark.parametrize("text,card", [
    ("滙豐信用卡酒店減 HK$300", "HSBC"),
    ("Pay with PayMe for 8% off", "PayMe"),
    ("【WeWa/ EarnMORE卡】全線產品滿 HKD500 減 HKD50", "WeWa"),
    ("HSBC Visa Signature cardholders", "HSBC"),
    ("VISA8 with a Visa issued in HK, MCHK8 with a Mastercard", "Visa / Mastercard"),
    ("【彰化銀行信用卡】全站商品9 折", "彰化銀行"),
    ("pandapro members, monthly codes", "pandapro"),
    ("10% off all hotels", None),
    ("Check visa requirements before you fly", None),
])
def test_find_card(text, card):
    assert scraper.find_card(text) == card


# ---------- page layouts (hand-made samples of the real ones) ----------
def test_trip_hk_table_reads_code_card_and_end_date_from_the_row(fixture_html):
    found = scraper.extract(fixture_html("trip_hk_table.html"), {"url": "x", "site": "trip", "cat": "Hotels"})
    assert set(found) == {"HSBC300H", "CITIPH09", "HSBCOLDF", "TRIPHOTELHK"}
    a = found["HSBC300H"]
    assert a["expires"] == D(2026, 12, 23) and a["card"] == "HSBC" and a["big"] == "HK$300"
    assert "酒店滿 HK$3,000 減 HK$300" in a["snippet"]
    assert found["CITIPH09"]["expires"] == D(2027, 2, 28) and found["CITIPH09"]["card"] == "Citi"
    assert found["HSBCOLDF"]["expires"] == D(2026, 10, 31)          # kept on the page after it ended
    assert found["TRIPHOTELHK"]["card"] is None                      # all-letter code, known from its column


def test_table_with_code_in_first_column_and_day_first_dates(fixture_html):
    found = scraper.extract(fixture_html("trip_en_table.html"), {"url": "x", "site": "trip", "cat": "Hotels", "region": "uk"})
    assert found["PM26H"]["expires"] == D(2027, 1, 5) and found["PM26H"]["card"] == "PayMe"
    assert found["TRAIN10"]["expires"] == D(2026, 12, 31) and found["TRAIN10"]["card"] is None
    assert found["TRAIN10"]["snippet"].startswith("10% off Korea trains")


def test_funliday_code_line_with_a_date_line(fixture_html):
    found = scraper.extract(fixture_html("funliday.html"), {"url": "x", "site": "klook", "cat": "Activities"})
    assert set(found) == {"FUNLIDAYHK26K", "BOCTB26HT", "SCBCX26JUL200"}
    assert found["FUNLIDAYHK26K"]["expires"] == D(2026, 12, 31)
    assert found["FUNLIDAYHK26K"]["snippet"] == "Klook 香港用戶全站 95 折"
    assert found["BOCTB26HT"]["expires"] == D(2027, 1, 15) and found["BOCTB26HT"]["card"] == "BOC"
    assert found["SCBCX26JUL200"]["expires"] == D(2026, 7, 31)


def test_expedia_code_in_brackets(fixture_html):
    found = scraper.extract(fixture_html("expedia_inline.html"), {"url": "x", "site": "expedia", "cat": "Hotels"})
    assert set(found) == {"VISAHK8", "MASTERHK", "TRAVO15"}
    assert found["VISAHK8"]["expires"] == D(2026, 12, 31) and found["VISAHK8"]["card"] == "Visa"
    assert found["MASTERHK"]["expires"] == D(2027, 1, 31) and found["MASTERHK"]["card"] == "Mastercard"
    assert found["TRAVO15"]["card"] is None and found["TRAVO15"]["big"] == "85折"


def test_coupon_hub_stats_never_become_the_text(fixture_html):
    found = scraper.extract(fixture_html("coupon_hub.html"), {"url": "x", "site": "asos", "cat": "Shopping"})
    assert found["SAVE20NOW"]["snippet"].startswith("Save 20%")
    assert found["EXTRA15B"]["snippet"] == "" and found["FREESHIP9"]["snippet"] == ""
    for s in ("38 shoppers tried it at checkout", "▸", "used 214 times", "code check worked", "How We Verify This Code"):
        assert scraper.STATS.search(s), s


# ---------- merge ----------
def base():
    return {"sites": {"trip": {"name": "Trip.com"}, "klook": {"name": "Klook"}}, "deals": []}


def auto(code, **kw):
    d = {"site": "trip", "cat": "Hotels", "big": "New", "codes": [code], "kind": "code", "title": "", "title_zh": "",
         "desc": "", "desc_zh": "", "cond": "", "cond_zh": "", "expires": None, "status": "unconfirmed",
         "src": "https://a.example/p", "found": "auto", "firstSeen": "2026-10-01", "lastSeen": "2026-11-01"}
    d.update(kw)
    return d


PAGE_A = {"url": "https://a.example/p", "site": "trip", "cat": "Hotels"}
PAGE_B = {"url": "https://b.example/official", "site": "trip", "cat": "Hotels", "official": True}


def hit(code="NEW26H", **kw):
    f = {"site": "trip", "big": "8%", "expires": None, "snippet": "8% off hotels in Hong Kong", "card": None}
    f.update(kw)
    return {code: f}


def test_stale_code_is_kept_when_its_page_did_not_load():
    data = base(); data["deals"] = [auto("OLD1A")]
    scraper.merge(data, [], loaded=set())
    assert data["deals"][0]["status"] == "unconfirmed"


def test_stale_code_expires_when_its_page_loaded_without_it():
    data = base(); data["deals"] = [auto("OLD1A")]
    scraper.merge(data, [(PAGE_A, hit())], loaded={PAGE_A["url"]})
    old = data["deals"][0]
    assert old["status"] == "expired" and old["retired"] == "stale" and old["prevStatus"] == "unconfirmed"


def test_code_expired_for_staleness_comes_back_when_seen_again():
    data = base(); data["deals"] = [auto("OLD1A")]
    scraper.merge(data, [(PAGE_A, hit())], loaded={PAGE_A["url"]})
    scraper.merge(data, [(PAGE_A, hit("OLD1A"))], loaded={PAGE_A["url"]})
    old = data["deals"][0]
    assert old["status"] == "unconfirmed" and "retired" not in old and old["cond"] == ""
    assert old["lastSeen"] == "2026-12-01"


def test_old_style_stale_code_also_comes_back():
    data = base()
    data["deals"] = [auto("OLD1A", status="expired", cond="No source has listed this code since 2026-11-01.")]
    scraper.merge(data, [(PAGE_A, hit("OLD1A"))], loaded={PAGE_A["url"]})
    assert data["deals"][0]["status"] == "unconfirmed"


def test_code_a_person_marked_expired_stays_expired():
    data = base(); data["deals"] = [auto("OLD1A", status="expired")]
    scraper.merge(data, [(PAGE_A, hit("OLD1A"))], loaded={PAGE_A["url"]})
    assert data["deals"][0]["status"] == "expired"


def test_new_code_that_already_ended_is_not_added():
    data = base()
    added, _ = scraper.merge(data, [(PAGE_A, hit(expires=D(2026, 10, 31)))], loaded={PAGE_A["url"]})
    assert added == [] and data["deals"] == []


def test_end_date_before_first_seen_is_ignored():
    data = base(); data["deals"] = [auto("OLD1A", lastSeen="2026-11-28")]
    scraper.merge(data, [(PAGE_A, hit("OLD1A", expires=D(2026, 9, 1)))], loaded={PAGE_A["url"]})
    assert data["deals"][0]["expires"] is None and data["deals"][0]["status"] == "unconfirmed"


def test_sources_list_keeps_every_page_official_first():
    data = base()
    scraper.merge(data, [(PAGE_A, hit()), (PAGE_B, hit())], loaded={PAGE_A["url"], PAGE_B["url"]})
    d = data["deals"][0]
    assert d["sources"] == [{"url": PAGE_B["url"], "official": True}, {"url": PAGE_A["url"], "official": False}]
    assert d["src"] == PAGE_B["url"]
    scraper.merge(data, [(PAGE_A, hit()), (PAGE_B, hit())], loaded={PAGE_A["url"], PAGE_B["url"]})
    assert len(d["sources"]) == 2                      # running again adds nothing


def test_hand_entered_deal_keeps_its_text_and_src():
    data = base()
    manual = auto("HSBC26H", found="manual", status="restricted", title="Mine", src="https://hand.example")
    data["deals"] = [copy.deepcopy(manual)]
    scraper.merge(data, [(PAGE_B, hit("HSBC26H", snippet="HSBC cards 8% off"))], loaded={PAGE_B["url"]})
    d = data["deals"][0]
    assert (d["title"], d["src"], d["status"]) == ("Mine", "https://hand.example", "restricted")
    assert d["sources"][0]["url"] == "https://hand.example" and d["lastSeen"] == "2026-12-01"


def test_code_that_names_a_card_is_card_only():
    data = base()
    scraper.merge(data, [(PAGE_A, hit(snippet="HSBC 信用卡酒店 92 折", card="HSBC"))], loaded={PAGE_A["url"]})
    assert data["deals"][0]["status"] == "restricted" and data["deals"][0]["card"] == "HSBC"


def test_existing_auto_codes_get_cleaned_up():
    data = base()
    data["deals"] = [auto("AAA111", title="shoppers tried it at checkout", title_zh="shoppers tried it at checkout", lastSeen="2026-12-01"),
                     auto("BBB222", title="【銀聯卡】滿 HKD100 減 HKD40", lastSeen="2026-12-01")]
    scraper.merge(data, [], loaded=set())
    assert data["deals"][0]["title"] == "" and data["deals"][0]["title_zh"] == ""
    assert data["deals"][1]["status"] == "restricted" and data["deals"][1]["card"] == "UnionPay"


def test_codes_from_pages_no_longer_read_are_retired_and_it_can_run_twice():
    data = base()
    data["deals"] = [auto("GONE11", src="https://www.travelclassroom.net/x", lastSeen="2026-12-01"),
                     auto("KEEP11", lastSeen="2026-12-01"),
                     auto("HAND11", found="manual", src="https://www.travelclassroom.net/x")]
    assert scraper.retire_removed(data, [PAGE_A]) == 1
    assert scraper.retire_removed(data, [PAGE_A]) == 0
    gone, keep, hand = data["deals"]
    assert gone["status"] == "expired" and gone["retired"] == "removed"
    assert keep["status"] == "unconfirmed" and hand["status"] == "unconfirmed"


def test_date_added_column_is_not_an_end_date():
    html = ("<table><tr><th>Code</th><th>Offer</th><th>Date added</th></tr>"
            "<tr><td>SAVE10NOW</td><td>10% off hotels in Hong Kong</td><td>30/11/2026</td></tr></table>")
    assert scraper.extract(html, PAGE_A)["SAVE10NOW"]["expires"] is None


def test_a_posting_date_never_expires_a_code():
    data = base(); data["deals"] = [auto("SAVE10NOW", firstSeen="2026-11-01", lastSeen="2026-11-28")]
    html = "<p>Use promo code SAVE10NOW for 10% off hotels</p><p>Posted by Amy on 30 Nov 2026</p>"
    scraper.merge(data, [(PAGE_A, scraper.extract(html, PAGE_A))], loaded={PAGE_A["url"]})
    assert data["deals"][0]["status"] == "unconfirmed" and data["deals"][0]["expires"] is None


def test_code_comes_back_when_the_page_drops_the_date_that_expired_it():
    data = base(); data["deals"] = [auto("OLD1A", lastSeen="2026-11-28")]
    scraper.merge(data, [(PAGE_A, hit("OLD1A", expires=D(2026, 11, 30)))], loaded={PAGE_A["url"]})
    old = data["deals"][0]
    assert old["status"] == "expired" and old["expires"] == "2026-11-30" and old["expiresFrom"] == "auto"
    scraper.merge(data, [(PAGE_A, hit("OLD1A"))], loaded={PAGE_A["url"]})
    assert old["status"] == "unconfirmed" and old["expires"] is None and "expiresFrom" not in old


def test_page_date_is_kept_when_another_page_of_the_code_did_not_load():
    data = base()
    data["deals"] = [auto("OLD1A", lastSeen="2026-11-28", expires="2026-12-31", expiresFrom="auto",
                          sources=[{"url": PAGE_A["url"], "official": False}, {"url": PAGE_B["url"], "official": True}])]
    scraper.merge(data, [(PAGE_A, hit("OLD1A"))], loaded={PAGE_A["url"]})
    assert data["deals"][0]["expires"] == "2026-12-31"


# ---------- run report ----------
def test_run_fails_when_more_than_a_quarter_of_pages_fail():
    assert scraper.too_many_failed(3, 10) and scraper.too_many_failed(26, 100)
    assert not scraper.too_many_failed(2, 10) and not scraper.too_many_failed(25, 100) and not scraper.too_many_failed(0, 0)


def test_main_exits_non_zero_and_reports_each_page(monkeypatch, tmp_path, capsys):
    import json
    data = base()
    (tmp_path / "deals.json").write_text(json.dumps(data), encoding="utf-8")
    pages = [{"url": f"https://p{i}.example/", "site": "trip", "cat": "Hotels"} for i in range(4)]
    (tmp_path / "sources.json").write_text(json.dumps({"pages": pages}), encoding="utf-8")
    monkeypatch.setattr(scraper, "DATA", tmp_path / "deals.json")
    monkeypatch.setattr(scraper, "SOURCES", tmp_path / "sources.json")
    monkeypatch.setattr(scraper.time, "sleep", lambda s: None)

    def fake_fetch(url):
        if "p0" in url or "p1" in url:
            raise RuntimeError("HTTP 503")
        return "<p>Use promo code NEW26H for 8% off hotels until 31 Dec 2026</p>"
    monkeypatch.setattr(scraper, "fetch", fake_fetch)
    assert scraper.main([]) == 1
    out = capsys.readouterr().out
    assert "https://p0.example/" in out and "HTTP 503" in out and "2 of 4" in out
    saved = json.loads((tmp_path / "deals.json").read_text(encoding="utf-8"))
    assert saved["pageLog"]["https://p0.example/"]["error"] == "HTTP 503"
    assert saved["pageLog"]["https://p2.example/"]["ok"] == "2026-12-01"
    assert saved["deals"][0]["codes"] == ["NEW26H"] and saved["deals"][0]["expires"] == "2026-12-31"


def run_main(monkeypatch, tmp_path, data, pages, fetch, argv=()):
    import json
    (tmp_path / "deals.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "sources.json").write_text(json.dumps({"pages": pages}), encoding="utf-8")
    monkeypatch.setattr(scraper, "DATA", tmp_path / "deals.json")
    monkeypatch.setattr(scraper, "SOURCES", tmp_path / "sources.json")
    monkeypatch.setattr(scraper.time, "sleep", lambda s: None)
    monkeypatch.setattr(scraper, "fetch", fetch)
    code = scraper.main(list(argv))
    return code, json.loads((tmp_path / "deals.json").read_text(encoding="utf-8"))


def test_main_runs_the_real_sources_list_end_to_end(monkeypatch, tmp_path):
    """Every page in sources.json, with the network replaced by one saved line of text."""
    import json
    data = json.loads(scraper.DATA.read_text(encoding="utf-8"))
    pages = json.loads(scraper.SOURCES.read_text(encoding="utf-8"))["pages"]
    assert any("_other" in p.get("sites", {}) for p in pages)
    code, saved = run_main(monkeypatch, tmp_path, data, pages, lambda url: "<p>Royal Caribbean promo code SEA26NOW 10% off</p>")
    assert code == 0 and "_other" not in saved["sites"]
    assert saved["sites"]["expedia"]["checked"] == "2026-12-01"


def test_pages_that_never_loaded_do_not_count_as_an_outage(monkeypatch, tmp_path, capsys):
    data = base()
    pages = [{"url": f"https://p{i}.example/", "site": "trip", "cat": "Hotels"} for i in range(4)]
    data["pageLog"] = {"https://p2.example/": {"ok": "2026-11-28", "codes": 1}, "https://p3.example/": {"ok": "2026-11-28", "codes": 1},
                       "https://p0.example/": {"error": "HTTP 403"}}

    def fetch(url):
        if "p0" in url or "p1" in url:
            raise RuntimeError("HTTP 403")
        return "<p>Use promo code NEW26H for 8% off hotels until 31 Dec 2026</p>"
    code, _ = run_main(monkeypatch, tmp_path, data, pages, fetch)
    out = capsys.readouterr().out
    assert code == 0 and "never loaded" in out and "https://p0.example/" in out


def test_a_page_that_used_to_load_counts_as_an_outage(monkeypatch, tmp_path):
    data = base()
    pages = [{"url": f"https://p{i}.example/", "site": "trip", "cat": "Hotels"} for i in range(4)]
    data["pageLog"] = {p["url"]: {"ok": "2026-11-28", "codes": 1} for p in pages}

    def fetch(url):
        if "p0" in url or "p1" in url:
            raise RuntimeError("HTTP 503")
        return "<p>Use promo code NEW26H for 8% off hotels until 31 Dec 2026</p>"
    assert run_main(monkeypatch, tmp_path, data, pages, fetch)[0] == 1


# ---------- triage ----------
def test_triage_puts_official_well_sourced_dated_codes_first():
    data = base()
    data["regions"] = {"hk": {"Hotels": ["trip"]}}
    data["deals"] = [
        auto("PLAIN1", lastSeen="2026-12-01"),
        auto("DATED1", lastSeen="2026-12-01", expires="2026-12-31"),
        auto("TWOSRC", lastSeen="2026-11-20", sources=[{"url": "a", "official": False}, {"url": "b", "official": False}]),
        auto("OFFIC1", lastSeen="2026-11-10", sources=[{"url": "a", "official": True}]),
        auto("NOTHK1", site="klook", lastSeen="2026-12-01", sources=[{"url": "a", "official": True}]),
        auto("DONE11", status="expired"),
    ]
    assert [d["codes"][0] for d in scraper.triage(data)] == ["OFFIC1", "TWOSRC", "DATED1", "PLAIN1"]


def test_shop_we_do_not_track_on_a_shared_page_is_skipped():
    html = """<h2>Trip.com</h2><p>Enter promo code HSBC350F for HK$350 off flights until 31 Dec 2026</p>
              <h2>Royal Caribbean</h2><p>Enter promo code HSBCRC26 for 5% off cruises until 31 Dec 2026</p>"""
    page = {"url": "https://bank.example/offers", "cat": "Flights", "official": True,
            "sites": {"trip": ["trip.com"], "_other": ["royal caribbean"]}}
    found = scraper.extract(html, page)
    assert found["HSBC350F"]["site"] == "trip" and found["HSBCRC26"]["site"] == "_other"
    data = base()
    added, _ = scraper.merge(data, [(page, found)])
    assert [d["codes"] for d in added] == [["HSBC350F"]]


def test_sources_json_only_uses_known_sites_and_has_no_removed_pages():
    import json
    pages = json.loads(scraper.SOURCES.read_text(encoding="utf-8"))["pages"]
    sites = json.loads(scraper.DATA.read_text(encoding="utf-8"))["sites"]
    urls = [p["url"] for p in pages]
    assert len(urls) == len(set(urls))
    for p in pages:
        keys = [p["site"]] if "site" in p else list(p["sites"])
        assert all(k in sites or k.startswith("_") for k in keys), p["url"]
        assert "travelclassroom.net" not in p["url"]
        assert not any(p["url"] == f"https://dealhack.com/coupons/{s}" for s in
                       ("macys", "doordash", "instacart", "target", "walmart", "grubhub", "stubhub", "seatgeek", "best-buy"))


def test_a_banks_own_page_gives_its_card_to_every_code():
    html = "<p>Enter promo code TRIP350F for HK$350 off flights until 31 Dec 2026</p>"
    found = scraper.extract(html, {"url": "x", "site": "trip", "cat": "Flights", "card": "HSBC"})
    assert found["TRIP350F"]["card"] == "HSBC"


def test_the_codes_own_letters_do_not_name_a_card():
    html = "<p>Enter promo code HSBC800 for HK$800 off flights until 31 Dec 2026</p>"
    assert scraper.extract(html, {"url": "x", "site": "trip", "cat": "Flights"})["HSBC800"]["card"] is None
