import re, json, sys, requests
from bs4 import BeautifulSoup
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
S = requests.Session(); S.headers["User-Agent"] = UA
def txt(html): return re.sub(r"\s+", " ", BeautifulSoup(html, "html.parser").get_text(" "))
def links(html, base=""):
    return sorted({a.get("href").strip() for a in BeautifulSoup(html, "html.parser").find_all("a", href=True)})
def sec(t): print("\n######## " + t, flush=True)
def get(u, **kw):
    try:
        r = S.get(u, timeout=40, **kw); print("GET", u, r.status_code, len(r.text)); return r
    except Exception as e:
        print("GET", u, "ERR", e); return None
which = sys.argv[1:]
if "cze" in which:
    sec("CZE")
    r = get("https://cz.basketball/soutez")
    if r: print([h for h in links(r.text) if "soutez/" in h][:200]); print(txt(r.text)[:1500])
    for sid in range(5016, 5400, 1):
        pass
    r = get("https://cz.basketball/zapas/544546")
    if r: print("SOUTEZ in zapas", re.findall(r"/soutez/\d+", r.text)[:10])
if "por" in which:
    sec("POR")
    r = get("https://www.fpb.pt/resultados/11440")
    h = r.text
    print("scripts", re.findall(r'<script[^>]+src="([^"]+)"', h)[:40])
    print("wpjson/ajax", sorted(set(re.findall(r"(?:wp-json|admin-ajax)[^\"'\s]*", h)))[:20])
    i = h.find('class="day-wrapper'); j = h.rfind('class="day-wrapper')
    print("AFTER LAST DAY", re.sub(r"\s+", " ", h[j:j+6000])[-3000:])
    r = get("https://www.fpb.pt/ficha-de-jogo?internalID=414117")
    soup = BeautifulSoup(r.text, "html.parser")
    for el in soup.find_all(string=re.compile("Espectadores")):
        p = el.parent
        for _ in range(4): p = p.parent if p.parent else p
        print("ESP BLOCK", str(p)[:3000])
        break
    for pg in ["https://www.fpb.pt/competicao/11440", "https://www.fpb.pt/resultados/11440?page=2", "https://www.fpb.pt/resultados/11440/2"]:
        r = get(pg)
        if r: print(" ids", sorted({int(x) for x in re.findall(r"internalID=(\d+)", r.text)})[:40])
if "rou" in which:
    sec("ROU")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(user_agent=UA)
        pg.goto("https://www.frbaschet.ro/baschet/team/?teamId=21663&seasonId=133412", wait_until="networkidle", timeout=60000)
        pg.wait_for_timeout(2500)
        h = pg.content(); ids = sorted({int(x) for x in re.findall(r"gameId=(\d+)", h)}); print("team ids", len(ids), ids)
        t = re.sub(r"\s+", " ", pg.inner_text("body")); print(t[:200])
        tabs = re.findall(r'data-name="([^"]+)"', h); print("tabs", tabs)
        b.close()
if "hr" in which:
    sec("HR")
    r = get("https://www.hks-cbf.hr/")
    if r:
        L = links(r.text); print([x for x in L if re.search(r"liga|natjecanj|raspored|rezultat|kolo|utakmic", x, re.I)][:80])
if "sk" in which:
    sec("SK")
    for u in ["https://sbl.slovakbasket.sk/", "https://www.slovakbasket.sk/"]:
        r = get(u)
        if r:
            L = links(r.text); print([x for x in L if re.search(r"zapas|rozpis|vysledk|sutaz|match|game|livestats|kolo", x, re.I)][:80])
if "jp" in which:
    sec("JP")
    for u in ["https://www.bleague.jp/schedule/", "https://www.bleague.jp/"]:
        r = get(u)
        if r:
            L = links(r.text); print([x for x in L if re.search(r"schedule|game_detail|ScheduleKey|premier", x, re.I)][:60])
            print(re.findall(r'<script[^>]+src="([^"]+)"', r.text)[:20])
if "kls" in which:
    sec("KLS")
    r = get("https://kls.rs/utakmica/?id=1&t=1796600124")
    if r: print(txt(r.text)[:3000]); print([x for x in links(r.text) if re.search(r"utakmic|raspored|rezultat|kolo", x)][:50])
    r = get("https://kls.rs/")
    if r: print([x for x in links(r.text) if re.search(r"utakmic|raspored|rezultat|kolo", x)][:60])
