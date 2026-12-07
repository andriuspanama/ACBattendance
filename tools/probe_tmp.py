import re, json, sys, requests
from bs4 import BeautifulSoup
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
S = requests.Session(); S.headers["User-Agent"] = UA
def txt(html): return re.sub(r"\s+", " ", BeautifulSoup(html, "html.parser").get_text(" "))
def sec(t): print("\n######## " + t, flush=True)
def get(u, **kw):
    try:
        r = S.get(u, timeout=40, **kw); print("GET", r.url[:200], r.status_code, len(r.text)); return r
    except Exception as e:
        print("GET", u, "ERR", e); return None
which = sys.argv[1:]
if "por" in which:
    sec("POR")
    r = get("https://www.fpb.pt/wp-admin/admin-ajax.php", params={"action": "get_results", "competicao": "11440", "period[time_option]": "fromInit", "period[from_date]": "2026-08-01", "period[to_date]": "2026-12-07"})
    j = json.loads(r.text); print("keys", list(j) if isinstance(j, dict) else type(j))
    h = j.get("result") if isinstance(j, dict) else ""
    h = h if isinstance(h, str) else json.dumps(h)[:3000]
    ids = sorted({int(x) for x in re.findall(r"internalID=(\d+)", h)}); print("ids", len(ids), ids[:3], ids[-3:])
    print(h[:1500])
if "rou" in which:
    sec("ROU widget")
    u = ("https://widgets.baskethotel.com/widget-service/show?&api=9c3622c013ca2f69e8c373ecbf5af38e180f6d7d&lang=en&nnav=1&nav_object=0"
         "&request[0][container]=game-widget&request[0][widget]=400&request[0][param][league_id]=8334&request[0][param][season_id]=133412"
         "&request[0][param][game_id]=6189520&request[0][param][template]=v2")
    r = get(u, headers={"Referer": "https://www.frbaschet.ro/"})
    if r:
        t = r.text; i = t.find("fa-users"); print(t[:300]); print("USERS", t[max(0,i-800):i+200])
    u2 = ("https://widgets.baskethotel.com/widget-service/show?&api=9c3622c013ca2f69e8c373ecbf5af38e180f6d7d&lang=en&nnav=1&nav_object=0"
          "&request[0][container]=x&request[0][widget]=200&request[0][part]=schedule_and_results&request[0][param][league_id]=8334"
          "&request[0][param][season_id]=133412&request[0][param][team_id]=21663&request[0][param][month]=all&request[0][param][template]=v2")
    r = get(u2, headers={"Referer": "https://www.frbaschet.ro/"})
    if r: print("TEAM ids", sorted({int(x) for x in re.findall(r"(?:game_id|gameId)\D{0,6}(\d{7})", r.text)})[:40]); print(r.text[:500])
if "hr" in which:
    sec("HR")
    r = get("https://www.hks-cbf.hr/hks-statistika-podaci/49925/schedule.json?lang=hr")
    j = r.json(); print(type(j), list(j)[:10] if isinstance(j, dict) else len(j))
    s = json.dumps(j, ensure_ascii=False); print(s[:2500])
    for path in ["match/2893811.json", "match/2893811/summary.json", "2893811/summary.json", "match/2893811/boxscore.json"]:
        r = get(f"https://www.hks-cbf.hr/hks-statistika-podaci/49925/{path}?lang=hr")
        if r and r.status_code == 200: print(path, r.text[:1500])
if "jp" in which:
    sec("JP")
    r = get("https://www.bleague.jp/schedule/")
    soup = BeautifulSoup(r.text, "html.parser")
    for s in soup.find_all("select"): print("SELECT", s.get("name"), s.get("id"), [(o.get("value"), o.get_text(strip=True)) for o in s.find_all("option")][:30])
    print(re.findall(r"schedule/\?[^\"' ]+", r.text)[:30])
    r = get("https://www.bleague.jp/game_detail/?ScheduleKey=506618&tab=1")
    m = re.search(r'\{[^{}]*"Attendance"[^{}]*\}', r.text); print("JSON", m.group(0)[:3000] if m else "")
if "kls" in which:
    sec("KLS")
    for u in ["https://kss-live.com/s2627/ukkls/utakmica.php?id=1", "https://kls.rs/utakmica/?id=1"]:
        r = get(u)
        if r: print(txt(r.text)[:2000]); print("iframes", re.findall(r'<iframe[^>]+src="([^"]+)"', r.text))
