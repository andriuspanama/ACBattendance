import re, json, sys, requests
from bs4 import BeautifulSoup
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
S = requests.Session(); S.headers["User-Agent"] = UA
def txt(html): return re.sub(r"\s+", " ", BeautifulSoup(html, "html.parser").get_text(" "))
def sec(t): print("\n######## " + t, flush=True)
def get(u, **kw):
    try:
        r = S.get(u, timeout=40, **kw); print("GET", u, r.status_code, len(r.text)); return r
    except Exception as e:
        print("GET", u, "ERR", e); return None
def anchors(html, pat, tpat=None):
    out = []
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        t = re.sub(r"\s+"," ",a.get_text(" ",strip=True))[:70]
        if re.search(pat, a["href"]) and (tpat is None or re.search(tpat, t)): out.append((a["href"].strip(), t))
    return out
which = sys.argv[1:]
if "cze" in which:
    sec("CZE")
    r = get("https://cz.basketball/soutez")
    print(anchors(r.text, r"/soutez/", r"NBL|Základní")[:20])
    i = r.text.find("Maxa NBL"); print(r.text[i-200:i+1500] if i >= 0 else "no Maxa NBL")
    r = get("https://cz.basketball/tym/421")
    i = r.text.find("/zapas/544546"); print("TEAMROW", re.sub(r"\s+"," ", r.text[i-1500:i+800]))
if "por" in which:
    sec("POR")
    base = "https://www.fpb.pt/wp-admin/admin-ajax.php"
    for params in [{"action": "get_results", "competicao": "11440", "period[time_option]": "fromInit", "period[from_date]": "2026-08-01", "period[to_date]": "2026-12-07"},
                   {"action": "get_results", "competicao": "11440"}]:
        r = get(base, params=params)
        if r:
            try:
                h = json.loads(r.text).get("result", "")
            except Exception:
                h = r.text
            ids = sorted({int(x) for x in re.findall(r"internalID=(\d+)", h)}); print(params, "ids", len(ids), ids[:3], ids[-3:])
            print("dates", re.findall(r'<h3 class="date">\s*([^<]+?)\s*</h3>', h)[:3], re.findall(r'<h3 class="date">\s*([^<]+?)\s*</h3>', h)[-3:])
            print(h[:300])
if "rou" in which:
    sec("ROU")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(user_agent=UA)
        pg.goto("https://www.frbaschet.ro/baschet/team/?teamId=21663&seasonId=133412", wait_until="networkidle", timeout=60000)
        pg.wait_for_timeout(1500)
        pg.click('[data-name="schedule_and_results"]'); pg.wait_for_timeout(4000)
        sels = pg.query_selector_all("select")
        for s in sels:
            print("SELECT", s.get_attribute("id"), s.get_attribute("name"), [o.inner_text() for o in s.query_selector_all("option")][:15])
        for s in sels:
            opts = [o.inner_text() for o in s.query_selector_all("option")]
            if "All months" in opts:
                s.select_option(label="All months"); pg.wait_for_timeout(4000)
        h = pg.content(); ids = sorted({int(x) for x in re.findall(r"gameId=(\d+)", h)}); print("team ids after all months", len(ids), ids)
        reqs = []
        pg.on("request", lambda rq: reqs.append(rq.url) if rq.resource_type in ("xhr", "fetch", "script") and "baskethotel" in rq.url else None)
        pg.goto("https://www.frbaschet.ro/baschet/game/?gameId=6189520&seasonId=133412", wait_until="networkidle", timeout=60000)
        print("WIDGET REQS", reqs[:10])
        b.close()
if "hr" in which:
    sec("HR")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(user_agent=UA)
        reqs = []
        pg.on("request", lambda rq: reqs.append(rq.url) if rq.resource_type in ("xhr", "fetch", "document") else None)
        pg.goto("https://www.hks-cbf.hr/statistika/?WHurl=%2Fcompetition%2F49925%2Fschedule%3F", wait_until="networkidle", timeout=90000)
        pg.wait_for_timeout(4000)
        h = pg.content()
        print("frames", [f.url for f in pg.frames][:5])
        hs = set()
        for f in pg.frames:
            try:
                hs |= set(re.findall(r'href="([^"]*(?:match|game)[^"]*)"', f.content()))
            except Exception: pass
        print("match links", sorted(hs)[:20], len(hs))
        t = re.sub(r"\s+", " ", " ".join((f.inner_text("body") if f.url != "about:blank" else "") for f in pg.frames[:3]))
        i = t.find("1. kolo"); print(t[max(i,0):max(i,0)+1200])
        print("REQS", [u for u in reqs if "hks-cbf.hr/slike" not in u][:30])
        ml = sorted(hs)
        if ml:
            u = ml[0] if ml[0].startswith("http") else "https://www.hks-cbf.hr/statistika/" + ml[0]
            pg.goto(u, wait_until="networkidle", timeout=90000); pg.wait_for_timeout(3000)
            t = re.sub(r"\s+", " ", " ".join(f.inner_text("body") for f in pg.frames if f.url != "about:blank"))
            for k in ["Gledatelj", "Attendance", "Dvorana", "Venue", "Gledalac", "Publika"]:
                i = t.find(k); print(k, t[max(0,i-300):i+200] if i >= 0 else "-")
            hh = " ".join(f.content() for f in pg.frames if f.url != "about:blank")
            print("livestats", re.findall(r"fibalivestats[^\"'\s]+", hh)[:5])
        b.close()
if "sk" in which:
    sec("SK")
    r = get("https://sbl.slovakbasket.sk/sk/stats/match-list/11641/tipos-slovenska-basketbalova-liga?month=2026-10&listtype=grid&tournamentpartid=0&competitorid=0")
    m = sorted({int(x) for x in re.findall(r"/match/(\d+)", r.text)}); print("oct matches", len(m))
    print("LIVE links", anchors(r.text, r".", r"LIVE")[:5])
    print("all links sample", [a for a in anchors(r.text, r"fibalivestats|geniussports|livestats")][:5])
    i = r.text.find("Stará jazdiareň"); print(re.sub(r"\s+", " ", r.text[i-1500:i+1500]) if i > 0 else "")
if "jp" in which:
    sec("JP")
    for u in ["http://b-league.s3.amazonaws.com/web_json/v2_genius_contexts/506618/latestid",
              "https://b-league.s3.amazonaws.com/web_json/v2_genius_contexts/506618/latestid"]:
        r = get(u)
        if r: print(r.text[:300])
    r = get("https://www.bleague.jp/game_detail/?ScheduleKey=506618&tab=1")
    h = r.text
    for k in ["Attendance", "attendance", "spectator", "入場", "観客数", "ARENA", "arena"]:
        for m in list(re.finditer(k, h))[:2]:
            print(k, re.sub(r"\s+", " ", h[m.start()-200:m.start()+200]))
    r = get("https://www.bleague.jp/annual_schedule/?tab=1&year=2026&event=2")
    if r:
        ks = sorted({int(x) for x in re.findall(r"ScheduleKey=(\d+)", r.text)}); print("annual keys", len(ks), ks[:3], ks[-3:])
        print(txt(r.text)[:800])
if "kls" in which:
    sec("KLS")
    r = get("https://kss-live.com/s2627/ukkls/rezultati.php")
    if r:
        print(txt(r.text)[:1500]); print(anchors(r.text, r".")[:30])
