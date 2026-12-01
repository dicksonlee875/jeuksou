import json
import re

import pytest

import build

TEMPLATE = """<html><script>
const DATA = /*__DATA__*/null;
const T = { hant: /*HANT*/{ hello: "優惠碼" }/*END_HANT*/ };
T.hans = Object.assign(/*__HANS__*/{}, {});
</script></html>"""


def deal(code, **kw):
    d = {"site": "trip", "cat": "Hotels", "big": "8%", "codes": [code], "kind": "code", "title": code, "title_zh": "",
         "desc": "", "desc_zh": "", "cond": "", "cond_zh": "", "expires": None, "status": "active", "found": "manual"}
    d.update(kw)
    return d


def data_with(*deals):
    return {"sites": {"trip": {"name": "Trip.com", "cats": ["Hotels"]}}, "deals": list(deals)}


def test_deal_id_matches_the_page():
    assert build.deal_id(deal("A1")) == "trip:A1"
    assert build.deal_id(deal("A1", codes=["A1", "B2"])) == "trip:A1|B2"
    assert build.deal_id(deal("A1", codes=None, title="Member rate")) == "trip:Member rate"


def test_stale_marks_hand_checked_deals_not_confirmed_in_30_days():
    data = data_with(
        deal("FRESH", checked="2026-11-15"), deal("OLD", checked="2026-10-01"), deal("NEVER"),
        deal("CARD", status="restricted"), deal("AUTO", found="auto"), deal("UNTESTED", status="unconfirmed"),
        deal("DEAD", status="expired"))
    build.add_stale(data, today="2026-12-01")
    stale = {d["codes"][0] for d in data["deals"] if d.get("stale")}
    assert stale == {"OLD", "NEVER", "CARD"}


def test_tips_without_a_code_never_go_stale():
    tip = deal("X", codes=None, title="Member rate"); tip["kind"] = "offer"
    data = data_with(tip, deal("NEVER"))
    build.add_stale(data, today="2026-12-01")
    assert not data["deals"][0].get("stale") and data["deals"][1]["stale"]


def test_votes_promote_and_demote():
    data = data_with(
        deal("UP", status="unconfirmed", found="auto"), deal("ONEYES", status="unconfirmed", found="auto"),
        deal("MIXED", status="unconfirmed", found="auto"), deal("DOWN", checked="2026-11-15"),
        deal("CARDDOWN", status="restricted"), deal("SPLIT", checked="2026-11-15"), deal("GONE", status="expired"))
    votes = {"trip:UP": [2, 0, "2026-11-29"], "trip:ONEYES": [1, 0, "2026-11-29"], "trip:MIXED": [3, 1, "2026-11-29"],
             "trip:DOWN": [1, 2, "2026-11-20"], "trip:CARDDOWN": [0, 2, None], "trip:SPLIT": [2, 2, "2026-11-20"],
             "trip:GONE": [5, 0, "2026-11-29"]}
    build.apply_votes(data, votes)
    by = {d["codes"][0]: d for d in data["deals"]}
    assert by["UP"]["status"] == "active" and by["UP"]["checked"] == "2026-11-29"
    assert by["ONEYES"]["status"] == "unconfirmed" and by["MIXED"]["status"] == "unconfirmed"
    assert by["DOWN"]["status"] == "unconfirmed" and by["CARDDOWN"]["status"] == "unconfirmed"
    assert by["SPLIT"]["status"] == "active" and by["GONE"]["status"] == "expired"


def test_bad_or_unknown_votes_are_dropped():
    raw = {"v": {"trip:A1": [2, 0, "2026-11-29"], "trip:NOPE": [9, 0, "2026-11-29"], "trip:B2": ["x", 0, None],
                 "trip:C3": [1, 0, "<script>"], "trip:D4": [1, 2]}}
    assert build.clean_votes(raw, {"trip:A1", "trip:B2", "trip:C3", "trip:D4"}) == {"trip:A1": [2, 0, "2026-11-29"]}
    assert build.clean_votes("nonsense", {"trip:A1"}) == {}


def test_fetch_votes_failure_means_no_votes(monkeypatch):
    def boom(url, timeout):
        assert timeout == 10
        raise build.requests.ConnectionError("offline")
    monkeypatch.setattr(build.requests, "get", boom)
    assert build.fetch_votes() == {}


def run(tmp_path, data, template=TEMPLATE, votes=None, **kw):
    (tmp_path / "deals.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "template.html").write_text(template, encoding="utf-8")
    out = tmp_path / "public" / "index.html"
    kw = {"min_live": 0, "min_kb": 0, **kw}
    build.build(tmp_path / "deals.json", out, template=tmp_path / "template.html", votes=votes or {}, today="2026-12-01", **kw)
    return out


def embedded(out):
    line = next(l for l in out.read_text(encoding="utf-8").splitlines() if l.startswith("const DATA = "))
    return json.loads(line[len("const DATA = "):-1])


def test_build_writes_page_votes_and_ids(tmp_path):
    data = data_with(deal("A1", checked="2026-11-15"), deal("B2", status="unconfirmed", found="auto"),
                     deal("C3", status="expired"), deal("D4", status="avoid"))
    data["pageLog"] = {"https://x": {"ok": "2026-12-01"}}
    out = run(tmp_path, data, votes={"v": {"trip:B2": [2, 0, "2026-11-30"], "trip:ZZ": [1, 0, None]}})
    page = embedded(out)
    assert page["votes"] == {"trip:B2": [2, 0, "2026-11-30"]}
    assert "pageLog" not in page
    assert [d["status"] for d in page["deals"]] == ["active", "active", "expired"]
    assert json.loads((tmp_path / "public" / "ids.json").read_text(encoding="utf-8")) == ["trip:A1", "trip:B2"]
    assert '"优惠码"' in out.read_text(encoding="utf-8")            # 简体 made from 繁體
    # the saved data file is never changed by a build
    assert json.loads((tmp_path / "deals.json").read_text(encoding="utf-8"))["deals"][1]["status"] == "unconfirmed"


@pytest.mark.parametrize("broken", [
    TEMPLATE.replace("/*__DATA__*/null", "null"),
    TEMPLATE.replace("/*__HANS__*/{}", "{}"),
    TEMPLATE.replace("/*HANT*/", ""),
])
def test_build_fails_when_a_marker_is_missing(tmp_path, broken):
    with pytest.raises(SystemExit) as e:
        run(tmp_path, data_with(deal("A1")), template=broken)
    assert "template.html" in str(e.value) and not (tmp_path / "public" / "index.html").exists()


def test_build_fails_with_too_few_live_deals(tmp_path):
    with pytest.raises(SystemExit) as e:
        run(tmp_path, data_with(deal("A1"), deal("B2", status="expired")), min_live=100)
    assert "1 live deals" in str(e.value) and not (tmp_path / "public" / "index.html").exists()


def test_build_fails_when_the_page_is_too_small(tmp_path):
    with pytest.raises(SystemExit) as e:
        run(tmp_path, data_with(deal("A1")), min_kb=150)
    assert "KB" in str(e.value) and not (tmp_path / "public" / "index.html").exists()


def test_share_qr_and_link_preview_files(tmp_path):
    out = run(tmp_path, data_with(deal("A1")), template=TEMPLATE + '<div class="qrbox"><!--__QR__--></div>')
    page = out.read_text(encoding="utf-8")
    assert "<!--__QR__-->" not in page and '<svg class="qr" viewBox="0 0 25 25"' in page
    assert 'role="img"' in page                                    # the page gives it a name in its own language
    pub = tmp_path / "public"
    assert (pub / "og.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"  # the link-preview picture is always there
    assert not (pub / "icons" / "og.png").exists() and (pub / "icons" / "icon-192.png").exists()
    manifest = json.loads((pub / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert manifest["theme_color"] == manifest["background_color"] == "#f2f3f6"
    assert manifest["color_scheme_dark"] == {"background_color": "#0b0d12", "theme_color": "#0b0d12"}


def test_page_colours_match_the_template():
    css = (build.ROOT / "template.html").read_text(encoding="utf-8")
    assert f"--bg: {build.BG_LIGHT};" in css and f"--bg: {build.BG_DARK};" in css


def test_old_expired_deals_are_left_out_of_the_page(tmp_path):
    data = data_with(deal("NEW", status="expired", expires="2026-11-20"),
                     deal("OLD", status="expired", expires="2026-10-01"),
                     deal("GONE", status="expired", found="auto", lastSeen="2026-10-15"),
                     deal("SEEN", status="expired", found="auto", lastSeen="2026-11-28"),
                     deal("PAST", expires="2026-09-30", checked="2026-11-30"),
                     deal("LIVE", expires="2027-01-31", checked="2026-11-30"))
    out = run(tmp_path, data)
    assert [d["codes"][0] for d in embedded(out)["deals"]] == ["NEW", "SEEN", "LIVE"]
    assert len(json.loads((tmp_path / "deals.json").read_text(encoding="utf-8"))["deals"]) == 6


def test_page_data_has_no_unused_fields(tmp_path):
    data = data_with(deal("A1", checked="2026-11-30", title_zh="優惠", src="https://x", lastSeen="2026-12-01",
                          retired="removed", prevStatus="active", sources=[{"url": "https://x", "official": True}]),
                     deal("B2", status="expired", src="https://x", desc="Same", desc_zh="Same"))
    a, b = embedded(run(tmp_path, data))["deals"]
    assert not {"lastSeen", "retired", "prevStatus", "sources", "kind", "expires", "desc_zh"} & set(a)
    assert (a["title"], a["title_zh"], a["title_sc"], a["src"]) == ("A1", "優惠", "优惠", "https://x")
    assert "src" not in b and "desc_zh" not in b and b["desc"] == "Same"


def test_build_writes_offline_script_and_keeps_other_files(tmp_path):
    pub = tmp_path / "public"
    (pub / "fonts").mkdir(parents=True)
    for name in ("fonts/a.woff2", "_headers", "og.png"):
        (pub / name).write_text("keep", encoding="utf-8")
    data = data_with(deal("A1"))
    data["updated"] = "2026-12-01"
    out = run(tmp_path, data)
    sw = (pub / "sw.js").read_text(encoding="utf-8")
    assert "__VERSION__" not in sw and 'const VERSION = "2026-12-01-' in sw
    assert (pub / "fonts" / "a.woff2").read_text(encoding="utf-8") == "keep"
    assert (pub / "_headers").read_text(encoding="utf-8") == "keep"
    assert (pub / "og.png").stat().st_size > 1000                     # the real picture, copied from icons/
    first = sw
    run(tmp_path, data_with(deal("A1"), deal("B2")) | {"updated": "2026-12-01"})
    assert (pub / "sw.js").read_text(encoding="utf-8") != first        # a changed page gets a new cache
    assert out.exists()


def test_real_page_is_self_hosted_and_ready_for_offline(tmp_path):
    """The real template and data: no outside fonts, and every file the offline script saves exists."""
    out = tmp_path / "public" / "index.html"
    build.build(build.ROOT / "data" / "deals.json", out, votes={}, today="2026-12-01")
    html = out.read_text(encoding="utf-8")
    assert "fonts.googleapis.com" not in html and "fonts.gstatic.com" not in html and "Google Fonts" not in html
    assert 'serviceWorker.register("sw.js")' in html
    sw = (tmp_path / "public" / "sw.js").read_text(encoding="utf-8")
    assert re.search(r'const VERSION = "\d{4}-\d\d-\d\d-[0-9a-f]{8}";', sw)
    ids = json.loads((tmp_path / "public" / "ids.json").read_text(encoding="utf-8"))
    assert len(ids) >= build.MIN_LIVE and len(set(ids)) == len(ids) and all(isinstance(i, str) and ":" in i for i in ids)
    shell = json.loads(re.search(r"const SHELL = (\[.*?\]);", sw, re.S).group(1).replace("PAGE", '"./"'))
    public = build.ROOT / "public"
    for path in shell[1:]:
        assert (tmp_path / "public" / path).exists() or (public / path).exists(), path
    for font in re.findall(r"url\((fonts/[^)]+)\)", html):
        assert (public / font).exists() and font in shell, font
    headers = (public / "_headers").read_text(encoding="utf-8")
    assert "Content-Security-Policy" in headers and "/sw.js\n  Cache-Control: no-cache" in headers
    assert (public / "fonts" / "LICENSE.txt").exists()


# ---------- review fixes ----------
def test_worked_votes_make_a_worth_a_try_deal_ready_again(tmp_path):
    data = data_with(deal("OLD", checked="2026-10-01"), deal("NEVER"), deal("ONEYES"), deal("MIXED"), deal("LONGAGO"))
    votes = {"v": {"trip:OLD": [2, 0, "2026-11-28"], "trip:NEVER": [3, 0, "2026-11-30"], "trip:ONEYES": [1, 0, "2026-11-30"],
                   "trip:MIXED": [2, 1, "2026-11-30"], "trip:LONGAGO": [2, 0, "2026-10-20"]}}
    by = {d["codes"][0]: d for d in embedded(run(tmp_path, data, votes=votes))["deals"]}
    assert not by["OLD"].get("stale") and by["OLD"]["checked"] == "2026-11-28"
    assert not by["NEVER"].get("stale") and by["NEVER"]["checked"] == "2026-11-30"
    assert by["ONEYES"]["stale"] and by["MIXED"]["stale"] and by["LONGAGO"]["stale"]
    saved = json.loads((tmp_path / "deals.json").read_text(encoding="utf-8"))["deals"]
    assert saved[0]["checked"] == "2026-10-01" and "checked" not in saved[1]        # only the page changes


def test_simplified_uses_mainland_words(tmp_path):
    hant = ('wIos: "按「分享」，再選「加至主畫面」", search: "搜尋網站", saved: "已儲存", settings: "設定", privacy: "私隱聲明", '
            'navL: "主選單", best: "現時最抵", soon: "快將結束", weekE: "本星期沒有", noVotes: "未有人回報", a: "甚麼 毋須 登記 寄存 載入", '
            'b: "本機儲存空間"')
    out = run(tmp_path, data_with(deal("A1")), template=TEMPLATE.replace('hello: "優惠碼"', hant))
    hans = re.search(r"T\.hans = Object\.assign\((.*?), \{\}\);", out.read_text(encoding="utf-8"), re.S).group(1)
    for hk in ("搜寻", "储存", "设定", "私隐", "加至主画面", "主选单", "现时最抵", "快将", "本星期", "回报", "甚么", "毋须", "登记", "寄存", "载入"):
        assert hk not in hans, hk
    assert "添加到主屏幕" in hans and "搜索" in hans and "已保存" in hans and "设置" in hans and "隐私" in hans and "本地存储" in hans


def test_real_simplified_block_has_no_hong_kong_wording(tmp_path):
    out = tmp_path / "public" / "index.html"
    build.build(build.ROOT / "data" / "deals.json", out, votes={}, today="2026-12-01")
    hans = re.search(r"T\.hans = Object\.assign\((.*?), \{ locale", out.read_text(encoding="utf-8"), re.S).group(1)
    for hk in ("搜寻", "储存", "设定", "私隐", "加至主画面"):
        assert hk not in hans, hk


@pytest.mark.parametrize("zh,en", [("95折", "5%"), ("8折", "20%"), ("75折", "25%"), ("7折", "30%"), ("85折", "15%")])
def test_zhe_discount_gets_an_english_form(tmp_path, zh, en):
    d = embedded(run(tmp_path, data_with(deal("A1", big=zh))))["deals"][0]
    assert (d["big"], d["big_zh"]) == (en, zh)


def test_zhe_discount_typed_with_its_own_english_is_left_alone(tmp_path):
    d = embedded(run(tmp_path, data_with(deal("A1", big="12% off", big_zh="88折"))))["deals"][0]
    assert (d["big"], d["big_zh"]) == ("12% off", "88折")


def test_card_text_is_readable_on_every_brand_colour(tmp_path):
    assert build.contrast("#ffffff", "#000000") == pytest.approx(21)
    assert build.readable(["#1a1a2e", "#101020"]) == ["#1a1a2e", "#101020"]          # white already works
    light = build.readable(["#ff7a1a", "#e2540a"])                                   # Klook orange: dark ink
    assert light[:2] == ["#ff7a1a", "#e2540a"] and light[2] == build.INK
    out = tmp_path / "public" / "index.html"
    build.build(build.ROOT / "data" / "deals.json", out, votes={}, today="2026-12-01")
    for key, site in embedded(out)["sites"].items():
        c = site["color"]
        worst = min(build.contrast(c[2] if len(c) > 2 else "#ffffff", stop) for stop in c[:2])
        assert worst >= 4.5, (key, c, round(worst, 2))


def test_page_leaves_out_site_notes_and_scraper_only_fields(tmp_path):
    data = data_with(deal("A1", expires="2026-12-31", expiresFrom="auto"))
    data["sites"]["trip"].update(note="A long paragraph.", note_zh="一段長文字。")
    page = embedded(run(tmp_path, data))
    assert "expiresFrom" not in page["deals"][0]
    assert not {"note", "note_zh", "note_sc"} & set(page["sites"]["trip"])


def test_qr_label_is_set_by_the_page_in_its_own_language(tmp_path):
    out = run(tmp_path, data_with(deal("A1")), template=TEMPLATE + '<div class="qrbox"><!--__QR__--></div>')
    assert "QR code:" not in out.read_text(encoding="utf-8")
    real = (build.ROOT / "template.html").read_text(encoding="utf-8")
    assert 'qr: "QR code"' in real and 'qr: "QR 碼"' in real
