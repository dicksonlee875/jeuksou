"""Add shops, codes and source pages found by a research pass to data/deals.json and sources.json.

    python scripts/add_research.py research.json [--today 2026-12-02]

research.json holds {"shops": [...], "codes": [...], "sources": [...]}. Codes go in as Untested, with the page
they were seen on. Running it twice adds nothing the second time."""
import argparse, colorsys, datetime as dt, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ALIAS = {"sephorahk": "sephora"}
BLOCKED = ("travelclassroom.net",)        # pages removed for being out of date
CODE_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-%]{2,29}$")


def darker(hex_colour, by=0.22):
    h = hex_colour.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    hh, l, s = colorsys.rgb_to_hls(r, g, b)
    r, g, b = colorsys.hls_to_rgb(hh, max(0, l - by * l - 0.04), s)
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def big(value):
    """The short headline: 'HK$50', '15%', or 'New' when the value has no clear amount."""
    m = re.search(r"(?:HK|US|MOP|NT|S)?\$\s?[\d,]+|¥\s?[\d,]+|\d+(?:\.\d+)?\s?%", value or "")
    return m.group(0).replace(" ", "") if m else "New"


def merge(data, sources, research, today):
    sites, added_shops, added_codes, added_pages = data["sites"], [], [], []
    for s in research.get("shops", []):
        key = ALIAS.get(s["key"], s["key"])
        if key in sites or not re.fullmatch(r"#[0-9a-fA-F]{6}", s.get("brand_colour", "")):
            continue
        sites[key] = {"name": s["name"], "name_zh": s.get("name_zh") or s["name"], "color": [s["brand_colour"].lower(), darker(s["brand_colour"])],
                      "cats": [s["cat"]], "url": "https://" + re.sub(r"^https?://", "", s["domain"]).strip("/"), "note": "", "note_zh": ""}
        added_shops.append(key)
    have = {(d["site"], c.upper()) for d in data["deals"] for c in d.get("codes") or []}
    for c in research.get("codes", []):
        site, code = ALIAS.get(c["site"], c["site"]), c["code"].strip()
        if site not in sites or not CODE_OK.match(code) or (site, code.upper()) in have:
            continue
        if c.get("expires") and c["expires"] < today:
            continue
        have.add((site, code.upper()))
        cond = ("New users only. " if c.get("new_users_only") else "") + (c.get("cond") or "")
        d = {"site": site, "cat": sites[site]["cats"][0], "big": big(c.get("value")), "title": c["title"], "codes": [code], "desc": "",
             "cond": cond.strip(), "expires": c.get("expires") or None, "status": "unconfirmed", "src": c["source_url"],
             "sources": [{"url": c["source_url"], "official": bool(c.get("official"))}], "kind": "code", "found": "manual",
             "title_zh": c.get("title_zh") or c["title"], "desc_zh": "", "cond_zh": "", "firstSeen": today}
        if c.get("card"):
            d["card"] = c["card"][:60]
        if c.get("claim_link_required"):
            d["claim"] = True
        data["deals"].append(d)
        added_codes.append(d)
    hk = data["regions"]["hk"]
    for key in added_shops:                       # a new shop shows only if it ended up with a code
        if any(d["site"] == key for d in added_codes):
            hk.setdefault(sites[key]["cats"][0], []).append(key)
        else:
            del sites[key]
    for key in {d["site"] for d in added_codes}:  # an existing shop that had no Hong Kong listing yet
        cat = sites[key]["cats"][0]
        if not any(key in v for v in hk.values()):
            hk.setdefault(cat, []).append(key)
    urls = {p["url"] for p in sources["pages"]}
    for s in research.get("sources", []):
        keys = [k for k in dict.fromkeys(ALIAS.get(k, k) for k in s.get("sites", [])) if k in sites]
        if s["url"] in urls or not s.get("plain_text_codes") or not keys or not s["url"].startswith("https://") \
                or any(b in s["url"] for b in BLOCKED):
            continue
        urls.add(s["url"])
        page = {"url": s["url"], "cat": sites[keys[0]]["cats"][0], "region": "hk"}
        if len(keys) == 1:
            page["site"] = keys[0]
        else:
            page["sites"] = {k: sorted({sites[k]["name"], sites[k].get("name_zh") or sites[k]["name"]}) for k in keys}
        if s.get("official"):
            page["official"] = True
        sources["pages"].append(page)
        added_pages.append(page["url"])
    return added_shops, added_codes, added_pages


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("research"); ap.add_argument("--today", default=dt.date.today().isoformat())
    a = ap.parse_args()
    dp, sp = ROOT / "data" / "deals.json", ROOT / "sources.json"
    data, sources = json.loads(dp.read_text("utf-8")), json.loads(sp.read_text("utf-8"))
    shops, codes, pages = merge(data, sources, json.loads(Path(a.research).read_text("utf-8")), a.today)
    dp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    sp.write_text(json.dumps(sources, ensure_ascii=False, indent=2), "utf-8")
    kept = [k for k in shops if k in data["sites"]]
    print(f"Added {len(kept)} shops, {len(codes)} codes, {len(pages)} source pages")
