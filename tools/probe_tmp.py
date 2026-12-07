import re, json, sys, requests
from bs4 import BeautifulSoup
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
S = requests.Session(); S.headers["User-Agent"] = UA
def txt(html): return re.sub(r"\s+", " ", BeautifulSoup(html, "html.parser").get_text(" "))
def hrefs(html, pat):
    return sorted({a.get("href").strip() for a in BeautifulSoup(html, "html.parser").find_all("a", href=True) if re.search(pat, a["href"])})
def sec(t): print("\n######## " + t, flush=True)
which = sys.argv[1:]
if "cze" in which:
    for u in ["https://cz.basketball/soutez/5015", "https://cz.basketball/soutez/4647"]:
        sec("CZE " + u)
        r = S.get(u, timeout=30); print(r.status_code, len(r.text))
        t = txt(r.text); print(t[:1500])
        z = sorted({int(x) for x in re.findall(r"/zapas/(\d+)", r.text)}); print("zapas", len(z), z[:5], z[-5:])
        print("links", [h for h in hrefs(r.text, r"soutez|rozpis|zapas|faze|kolo") if "/zapas/" not in h][:60])
if "por" in which:
    for u in ["https://www.fpb.pt/calendario/11440", "https://www.fpb.pt/resultados/11440"]:
        sec("POR " + u)
        r = S.get(u, timeout=30); print(r.status_code, len(r.text))
        ids = sorted({int(x) for x in re.findall(r"internalID=(\d+)", r.text)}); print("ids", len(ids), ids[:5], ids[-5:])
        dates = re.findall(r'<h3 class="date">\s*([^<]+?)\s*</h3>', r.text); print("dates", dates[:3], dates[-3:], len(dates))
        print("forms/ajax", re.findall(r"(?:url|ajax|fetch)\s*[:(]\s*['\"]([^'\"]+)", r.text)[:20])
        print("buttons", re.findall(r"<(?:button|a)[^>]*(?:mais|more|load|jornada|fase)[^>]*>", r.text, re.I)[:20])
        print("selects", [str(s)[:600] for s in BeautifulSoup(r.text,"html.parser").find_all("select")][:5])
    r = S.get("https://www.fpb.pt/ficha-de-jogo?internalID=414117", timeout=30)
    soup = BeautifulSoup(r.text, "html.parser"); i = r.text.find("Espectadores")
    print("FICHA HTML", r.text[max(0, i-3000):i+200])
if "rou" in which:
    sec("ROU")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(user_agent=UA)
        pg.goto("https://www.frbaschet.ro/campionat-masculin/liga-nationala-de-baschet-masculin", wait_until="networkidle", timeout=60000)
        html = pg.content()
        print("all links", [h for h in hrefs(html, r"baschet|campionat|program|rezultat|clasament") if "gameId" not in h][:80])
        ids = sorted({int(x) for x in re.findall(r"gameId=(\d+)", html)}); print("ids", len(ids), ids)
        for gid in (6189480, 6189520):
            pg.goto(f"https://www.frbaschet.ro/baschet/game/?gameId={gid}&seasonId=133412", wait_until="networkidle", timeout=60000)
            pg.wait_for_timeout(2500)
            t = re.sub(r"\s+"," ", pg.inner_text("body")); i = t.find("STATISTICI MECI"); print(gid, "TEXT", t[i:i+500])
            h = pg.content(); j = h.find("Referees")
            print(gid, "HTML", h[max(0, j-2500):j+100])
        b.close()
if "img" in which:
    sec("IMG")
    for u in ["https://www.rijeka.hr/en/wp-content/uploads/sites/2/2023/06/Centar-Zamet.jpg",
              "https://www.rijeka.hr/en/wp-content/uploads/sites/2/2023/06/Centar-Zamet-1.jpg",
              "https://www.rijeka.hr/en/wp-content/uploads/sites/2/2023/06/Centar-Zamet-2.jpg",
              "https://www.rijeka.hr/en/wp-content/uploads/sites/2/2023/06/Centar-Zamet-3.jpg"]:
        try:
            r = S.get(u, timeout=30); print(u, r.status_code, r.headers.get("content-type"), len(r.content))
        except Exception as e: print(u, e)
