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
if "hr" in which:
    sec("HR")
    for gid in ["2893811", "2893764"]:
        r = get(f"https://fibalivestats.dcd.shared.geniussports.com/data/{gid}/data.json")
        if r and r.status_code == 200:
            j = r.json(); print(gid, "att", j.get("attendance"), "teams", [t.get("name") for t in (j.get("tm") or {}).values()], "venue", j.get("venue") or j.get("venueName"))
if "sk" in which:
    sec("SK")
    r = get("https://sbl.slovakbasket.sk/sk/stats/match-list/11641/tipos-slovenska-basketbalova-liga?month=2026-10&listtype=grid&tournamentpartid=0&competitorid=0")
    i = r.text.find("webcast/SBA/"); print("BLOCK", re.sub(r"\s+", " ", r.text[max(0,i-3500):i+300]))
    fid = re.search(r"webcast/SBA/(\d+)", r.text).group(1)
    r = get(f"https://fibalivestats.dcd.shared.geniussports.com/data/{fid}/data.json")
    if r and r.status_code == 200: print("att", r.json().get("attendance"))
if "kls" in which:
    sec("KLS")
    r = get("https://kss-live.com/s2627/ukkls/kalendar.php")
    i = r.text.find("METALAC - CACAK"); i = i if i > 0 else r.text.find("METALAC"); print("KAL", re.sub(r"\s+", " ", r.text[max(0,i-800):i+800]))
    r = get("https://kss-live.com/s2627/ukkls/rezultati.php")
    i = r.text.find("box.php"); print("REZ", re.sub(r"\s+", " ", r.text[max(0,i-1200):i+600]))
if "jp" in which:
    sec("JP")
    for u in ["https://www.bleague.jp/annual_schedule/?year=2026&event=2", "https://www.bleague.jp/schedule/?year=2026&event=2&mon=10&fb=2&setu=1",
              "https://www.bleague.jp/schedule/?year=2026&event=2&club=713&ha=1&mon=all&fb=2"]:
        r = get(u)
        if r:
            ks = sorted({int(x) for x in re.findall(r"ScheduleKey=(\d+)", r.text)}); print("keys", len(ks), ks[:3], ks[-3:])
            print("links", sorted(set(re.findall(r'href="([^"]*(?:csv|download|setu|annual)[^"]*)"', r.text)))[:20])
            print("ids", re.findall(r'class="list-item" id="(\d+)"', r.text)[:5])
