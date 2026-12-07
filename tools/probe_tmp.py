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
def anchors(html, pat):
    out = []
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        if re.search(pat, a["href"]): out.append((a["href"].strip(), re.sub(r"\s+"," ",a.get_text(" ",strip=True))[:60]))
    return out
which = sys.argv[1:]
if "cze" in which:
    sec("CZE")
    r = get("https://cz.basketball/soutez")
    soup = BeautifulSoup(r.text, "html.parser")
    for a in soup.find_all("a", href=True):
        if "/soutez/" in a["href"]:
            par = a.find_parent(["li","div","tr"]); pt = re.sub(r"\s+"," ",par.get_text(" ",strip=True))[:120] if par else ""
            if "NBL" in pt or "NBL" in a.get_text(): print(a["href"], "|", a.get_text(" ",strip=True), "|", pt)
if "por" in which:
    sec("POR")
    r = get("https://www.fpb.pt/wp-content/themes/fpbasquetebol/assets/js/resultados.js")
    if r: print(r.text[:6000])
    r = get("https://www.fpb.pt/ficha-de-jogo?internalID=414117")
    t = txt(r.text); i = t.find("Fase Regular"); print("FICHA", t[i-300:i+400])
    soup = BeautifulSoup(r.text, "html.parser")
    for el in soup.find_all(string=re.compile(r"Espectadores")):
        print("ESP PARENT", str(el.parent)[:300], "||", str(el.parent.parent)[:1500]); break
if "rou" in which:
    sec("ROU")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(user_agent=UA)
        pg.goto("https://www.frbaschet.ro/baschet/team/?teamId=21663&seasonId=133412", wait_until="networkidle", timeout=60000)
        pg.wait_for_timeout(1500)
        pg.click('[data-name="schedule_and_results"]'); pg.wait_for_timeout(4000)
        h = pg.content(); ids = sorted({int(x) for x in re.findall(r"gameId=(\d+)", h)}); print("team ids", len(ids), ids)
        t = re.sub(r"\s+", " ", pg.inner_text("body")); i = t.find("Schedule"); print(t[i:i+1500])
        print("URL", pg.url)
        b.close()
if "hr" in which:
    sec("HR")
    for u in ["https://www.hks-cbf.hr/statistika/supersport-premijer-liga/", "https://www.hks-cbf.hr/supersport-premijer-liga/"]:
        r = get(u)
        if r:
            print(txt(r.text)[:1500])
            print(anchors(r.text, r"utakmic|zapisnik|statistik|game|match|kolo|raspored|fibalivestats|geniussports")[:60])
            print("iframes", re.findall(r'<iframe[^>]+src="([^"]+)"', r.text)[:10])
            print("scripts", [s for s in re.findall(r'<script[^>]+src="([^"]+)"', r.text) if "wp-includes" not in s][:30])
if "sk" in which:
    sec("SK")
    r = get("https://sbl.slovakbasket.sk/sk/stats/match-list/11641/tipos-slovenska-basketbalova-liga")
    if r:
        m = sorted({int(x) for x in re.findall(r"/match/(\d+)", r.text)}); print("matches", len(m), m[:5], m[-5:])
        print(txt(r.text)[:1500])
    for tab in ["overview", "report", "stats"]:
        r = get(f"https://sbl.slovakbasket.sk/sk/stats/matches/11641/tipos-slovenska-basketbalova-liga/match/134470/{tab}")
        if r:
            t = txt(r.text); i = max(t.find("Div"), 0); print(tab, t[:200], "...", t[i-800:i+300])
if "jp" in which:
    sec("JP")
    r = get("https://www.bleague.jp/game_detail/?ScheduleKey=506618&tab=1")
    if r:
        t = txt(r.text)
        for k in ["入場者数", "会場", "観客"]:
            i = t.find(k); print(k, t[max(0,i-300):i+300] if i >= 0 else "-")
    r = get("https://www.bleague.jp/schedule/?tab=1&year=2026&event=2&club=&setuFrom=1")
    if r: print(anchors(r.text, r"ScheduleKey")[:10]); print(re.findall(r"setu[A-Za-z]*=\d+", r.text)[:20])
    r = get("https://bleague.bl.kuroco-img.app/v=1790306790/files/js/front/user/genius_schedule.js")
    if r: print(r.text[:3000])
if "kls" in which:
    sec("KLS")
    r = get("https://kls.rs/rezultati/")
    if r:
        print(txt(r.text)[:2500]); print(anchors(r.text, r"utakmic|id=")[:40])
        print("iframes", re.findall(r'<iframe[^>]+src="([^"]+)"', r.text)[:10])
        print("scripts", [s for s in re.findall(r'<script[^>]+src="([^"]+)"', r.text) if "wp-includes" not in s][:30])
