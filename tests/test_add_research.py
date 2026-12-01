import importlib.util, pathlib
spec = importlib.util.spec_from_file_location("add_research", pathlib.Path(__file__).parent.parent / "scripts" / "add_research.py")
ar = importlib.util.module_from_spec(spec); spec.loader.exec_module(ar)


def base():
    data = {"sites": {"uber": {"name": "Uber", "cats": ["Food & rides"], "color": ["#000000", "#111111"], "url": "https://uber.com"}},
            "deals": [{"site": "uber", "codes": ["OLD1"]}], "regions": {"hk": {"Food & rides": ["uber"]}}}
    return data, {"pages": [{"url": "https://a.hk/x", "site": "uber"}]}


def code(site, c, **k):
    return {"site": site, "code": c, "value": "HK$50 off", "title": "T", "title_zh": "題", "cond": "Min HK$100", "card": "", "new_users_only": False,
            "claim_link_required": False, "expires": "2026-12-31", "source_url": "https://s.hk/p", "official": False, "seen_on": 1, **k}


def test_adds_codes_shops_and_pages_once():
    data, src = base()
    r = {"shops": [{"key": "yoho", "name": "YOHO", "name_zh": "友和", "domain": "yohohongkong.com", "cat": "Shopping", "brand_colour": "#FF6600"},
                   {"key": "empty", "name": "Empty", "name_zh": "空", "domain": "e.hk", "cat": "Shopping", "brand_colour": "#112233"}],
         "codes": [code("uber", "NEW1", card="Mastercard", new_users_only=True), code("uber", "old1"), code("uber", "ENDED", expires="2026-11-30"),
                   code("yoho", "YOHO10"), code("nowhere", "ZZZ999"), code("uber", "two words")],
         "sources": [{"url": "https://a.hk/x", "sites": ["uber"], "plain_text_codes": True}, {"url": "https://b.hk/y", "sites": ["uber", "yoho"], "plain_text_codes": True, "official": True},
                     {"url": "https://c.hk/z", "sites": ["uber"], "plain_text_codes": False}]}
    shops, codes, pages = ar.merge(data, src, r, "2026-12-02")
    assert [d["codes"][0] for d in codes] == ["NEW1", "YOHO10"]
    new = codes[0]
    assert new["status"] == "unconfirmed" and new["big"] == "HK$50" and new["card"] == "Mastercard" and new["cond"].startswith("New users only.")
    assert "yoho" in data["sites"] and "empty" not in data["sites"] and data["regions"]["hk"]["Shopping"] == ["yoho"]
    assert pages == ["https://b.hk/y"] and src["pages"][-1]["sites"]["yoho"] == ["YOHO", "友和"]
    assert ar.merge(data, src, r, "2026-12-02") == ([], [], []) or not ar.merge(data, src, r, "2026-12-02")[1]
