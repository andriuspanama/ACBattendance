import re, json, sys, requests
from bs4 import BeautifulSoup
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
S = requests.Session(); S.headers["User-Agent"] = UA
def txt(html): return re.sub(r"\s+", " ", BeautifulSoup(html, "html.parser").get_text(" "))
def hrefs(html, pat):
    return sorted({a.get("href") for a in BeautifulSoup(html, "html.parser").find_all("a", href=True) if re.search(pat, a["href"])})
def sec(t): print("\n######## " + t, flush=True)
which = sys.argv[1:]
if "cze" in which:
    sec("CZE team page")
    r = S.get("https://cz.basketball/tym/421", timeout=30); print(r.status_code, len(r.text))
    hs = hrefs(r.text, r"zapas|soutez|rozpis|vysledky|competition")
    print(len(hs), hs[:60])
    ids = [re.search(r"zapas/(\d+)", h).group(1) for h in hs if re.search(r"zapas/(\d+)", h)]
    if ids:
        r2 = S.get(f"https://cz.basketball/zapas/{ids[0]}", timeout=30)
        t = txt(r2.text); print(r2.status_code, t[:2500])
        print("SOUTEZ LINKS", hrefs(r2.text, r"soutez|competition|rozpis")[:30])
if "por" in which:
    sec("POR results")
    r = S.get("https://www.fpb.pt/resultados/11440", timeout=30); print(r.status_code, len(r.text))
    soup = BeautifulSoup(r.text, "html.parser")
    links = [a for a in soup.find_all("a", href=True) if "ficha-de-jogo" in a["href"]]
    print("ficha links", len(links))
    for a in links[:4]:
        par = a.find_parent(["div","li","tr"])
        for _ in range(3):
            if par is not None and len(par.get_text(" ", strip=True)) < 80: par = par.find_parent(["div","li","tr"])
        print("HREF", a["href"], "|", re.sub(r"\s+"," ", par.get_text(" ", strip=True))[:400] if par else "")
        print("HTML", str(par)[:1500] if par else "")
    if links:
        u = links[-1]["href"]; u = u if u.startswith("http") else "https://www.fpb.pt" + u
        r2 = S.get(u, timeout=30); print(u, r2.status_code); t = txt(r2.text)
        i = t.find("Espectadores"); print(t[:1500]); print("...ESP:", t[max(0,i-600):i+100])
    print("other pages", hrefs(r.text, r"resultados|calendario|jornada|fase")[:40])
if "sport" in which:
    for host, q in [("https://www.basketligaen.dk", "seasonUuid=fg7gxxmm0w&seriesUuid=m1ay3mpa4t&gameTypeUuid=aprlbjgxlp"),
                    ("https://www.sblherr.se", "seasonUuid=dgdk3vuh01&seriesUuid=qZn-4Xda9zkK3&gameTypeUuid=qZn-4XtW2vrrT")]:
        sec("SPORTALITY " + host)
        r = S.get(f"{host}/api/sports-v2/game-schedule?{q}&gamePlace=all&played=all", timeout=30); print(r.status_code)
        j = r.json(); print("top keys", list(j)[:20])
        gi = j.get("gameInfo") or []
        print("games", len(gi)); print(json.dumps(gi[0], ensure_ascii=False)[:2500])
        played = [g for g in gi if json.dumps(g).find('"homeTeamScore"') >= 0]
        g = gi[0]
        uid = g.get("gameUuid") or g.get("uuid") or g.get("id")
        r2 = S.get(f"{host}/api/sports-v2/game-info/{uid}", timeout=30); print("gameinfo", r2.status_code, json.dumps(r2.json(), ensure_ascii=False)[:2500])
        ext = (r2.json().get("gameInfo") or {}).get("extId")
        if ext:
            r3 = S.get(f"https://fibalivestats.dcd.shared.geniussports.com/data/{ext}/data.json", timeout=30)
            print("livestats", r3.status_code, r3.json().get("attendance") if r3.status_code == 200 else r3.text[:200])
if "rou" in which:
    sec("ROU")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(user_agent=UA)
        reqs = []
        pg.on("request", lambda rq: reqs.append(rq.url) if rq.resource_type in ("xhr","fetch","document","script") else None)
        pg.goto("https://www.frbaschet.ro/campionat-masculin/liga-nationala-de-baschet-masculin", wait_until="networkidle", timeout=60000)
        html = pg.content(); print("landing links", hrefs(html, r"gameId|program|calendar|rezultate|schedule|meci")[:60])
        fr = [f.url for f in pg.frames]; print("frames", fr)
        print("REQS", [u for u in reqs if "frbaschet" not in u or "api" in u][:60])
        ids = re.findall(r"gameId=(\d+)", html)
        print("ids", ids[:20])
        reqs.clear()
        gid = ids[0] if ids else "6189000"
        pg.goto(f"https://www.frbaschet.ro/baschet/game/?gameId={gid}&seasonId=133412", wait_until="networkidle", timeout=60000)
        pg.wait_for_timeout(3000)
        t = re.sub(r"\s+"," ", pg.inner_text("body")); i = t.find("MECI"); print("GAME TEXT", t[max(0,i-300):i+800])
        print("GAME REQS", reqs[:80])
        b.close()
