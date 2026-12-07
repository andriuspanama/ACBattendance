import re, json, sys, csv, time, requests
from bs4 import BeautifulSoup
UA = "ACBattendance-probe/1.0 (github.com/andriuspanama/ACBattendance)"
S = requests.Session(); S.headers["User-Agent"] = UA
WANT = ["Saga Arena", "Happiness Arena", "Bandai Namco Arena Matsue", "Okinawa Suntory Arena", "Hiroshima Green Arena", "Hiroshima Sun Plaza Hall", "Fpco Arena Fukuyama"]
rows = list(csv.DictReader(open("data/jpn/matches.csv", encoding="utf-8")))
seen = {}
for r in rows:
    if r["arena"] in WANT and r["arena"] not in seen: seen[r["arena"]] = (r["source_url"], r["home"])
print("######## GEO2")
for ar, (u, home) in seen.items():
    h = S.get(u, timeout=40).text
    cd = (re.search(r'"StadiumCD":"(\d+)"', h) or [None, ""])[1]
    jn = re.search(r'"StadiumNameJ":"([^"]+)"', h); jn = json.loads('"' + jn.group(1) + '"') if jn else ""
    a = S.get(f"https://www.bleague.jp/arena_detail/?ArenaCD={cd}", timeout=40)
    t = re.sub(r"\s+", " ", BeautifulSoup(a.text, "html.parser").get_text(" "))
    adr = re.search(r"住所\s*(\S+)", t); adr = adr.group(1) if adr else ""
    img = [x for x in re.findall(r'(https://[^"\']+\.(?:jpg|jpeg|png|webp))', a.text) if "arena" in x.lower()][:1]
    lat = lon = ""
    for q in (adr, jn):
        if not q: continue
        try:
            j = S.get("https://nominatim.openstreetmap.org/search", params={"q": q, "format": "json", "limit": 1, "countrycodes": "jp"}, timeout=30).json()
            if j: lat, lon = j[0]["lat"], j[0]["lon"]; break
        except Exception as e: print("geo err", e)
        time.sleep(1.2)
    cap, title = "", ""
    for q in (jn, re.sub(r"\(.*?\)", "", jn)):
        try:
            r = S.get("https://ja.wikipedia.org/w/api.php", params={"action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main", "titles": q, "redirects": 1, "format": "json"}, timeout=30)
            pages = r.json()["query"]["pages"]; pg = next(iter(pages.values()))
            txt = pg.get("revisions", [{}])[0].get("slots", {}).get("main", {}).get("*", "")
            m = re.findall(r"収容人(?:員|数)\s*=\s*([^\n|]{1,120})", txt)
            if txt: cap = " / ".join(x.strip() for x in m)[:200]; title = pg.get("title"); break
        except Exception as e: title = f"ERR {e}"
        time.sleep(1)
    print(f"{ar} | home {home} | CD {cd} | {jn} | {adr} | {lat} | {lon} | wiki:{title} | {cap} | {img}")
