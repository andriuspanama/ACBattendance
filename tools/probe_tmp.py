import re, json, sys, csv, requests
from bs4 import BeautifulSoup
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
S = requests.Session(); S.headers["User-Agent"] = UA
def txt(html): return re.sub(r"\s+", " ", BeautifulSoup(html, "html.parser").get_text(" "))
def sec(t): print("\n######## " + t, flush=True)
def get(u, **kw):
    try:
        r = S.get(u, timeout=40, **kw); return r
    except Exception as e:
        print("GET", u, "ERR", e); return None
which = sys.argv[1:]
if "fs" in which:
    sec("FS")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(user_agent=UA)
        for u in ["https://www.flashscore.com/basketball/serbia/", "https://www.flashscore.com/basketball/japan/"]:
            try:
                pg.goto(u, wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(5000)
                hs = sorted(set(re.findall(r'href="(/basketball/(?:serbia|japan)/[^"/]+/)"', pg.content())))
                print(u, hs[:40])
            except Exception as e: print(u, e)
        b.close()
if "img" in which:
    sec("IMG")
    qs = ["Valby-Hallen", "Valbyhallen", "Centar Zamet", "Dvorana Zamet", "Sportska dvorana Samobor", "Komárno športová hala", "Stará jazdiareň Košice",
          "Vietnamská Bratislava", "Gospino polje", "Sportovní hala Folimanka", "Hala Tatran Ostrava"]
    for q in qs:
        r = get("https://commons.wikimedia.org/w/api.php", params={"action": "query", "list": "search", "srsearch": q, "srnamespace": 6, "srlimit": 6, "format": "json"})
        try: print(q, "=>", [x["title"] for x in r.json()["query"]["search"]])
        except Exception as e: print(q, "ERR", e, r.text[:200] if r else "")
if "jp" in which:
    sec("JP arenas")
    rows = list(csv.DictReader(open("data/jpn/matches.csv", encoding="utf-8")))
    seen = {}
    for r in rows:
        if r["arena"] not in seen: seen[r["arena"]] = r["source_url"]
    for ar, u in seen.items():
        h = get(u).text
        m = re.search(r'"StadiumCD":"(\d+)"', h); cd = m.group(1) if m else ""
        jn = re.search(r'"StadiumNameJ":"([^"]+)"', h)
        a = get(f"https://www.bleague.jp/arena_detail/?ArenaCD={cd}") if cd else None
        t = txt(a.text) if a is not None else ""
        cap = re.search(r"(収容[^0-9]{0,20}[0-9,]+[^ ]{0,4})", t)
        adr = re.search(r"(所在地|住所)\s*[:：]?\s*(\S+\s?\S*)", t)
        ll = re.search(r"([34]\d\.\d{4,})\s*,\s*(1[34]\d\.\d{4,})", a.text if a is not None else "")
        img = re.findall(r'(https://[^"\']+\.(?:jpg|jpeg|png|webp))', a.text if a is not None else "")
        img = [x for x in img if "arena" in x.lower() or "stadium" in x.lower()][:3]
        print(f"{ar} | CD {cd} | {json.loads(chr(34)+jn.group(1)+chr(34)) if jn else ''} | {cap.group(1) if cap else '-'} | {adr.group(0) if adr else '-'} | {ll.groups() if ll else '-'} | {img}")
