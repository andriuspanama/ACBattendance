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
    j = get("https://www.hks-cbf.hr/hks-statistika-podaci/49925/schedule.json?lang=hr").json()
    h = j["html"]; soup = BeautifulSoup(h, "html.parser")
    ids = sorted({x for x in re.findall(r"/match/(\d+)", h)}); print("match ids", len(ids), ids[:3], ids[-3:])
    # first match row html
    i = h.find("/match/" + ids[0]); print("ROW", re.sub(r"\s+", " ", h[i-2500:i+1500]))
    j2 = get("https://www.hks-cbf.hr/hks-statistika-podaci/49925/match/2893811/summary.json?lang=hr").json()
    t = txt(j2["html"]); 
    for k in ["Gledatelj", "gledatelj", "Attendance", "Dvorana", "Mjesto", "Venue", "Publika"]:
        i = t.find(k); print(k, t[max(0,i-300):i+200] if i >= 0 else "-")
    print("livestats", re.findall(r"fibalivestats[^\"'\s<]+", j2["html"])[:5])
    print("SUMTEXT", t[t.find("KK"):t.find("KK")+1500])
if "jp" in which:
    sec("JP")
    for q in ["?tab=1&year=2026&event=2&mon=11&fb=2", "?year=2026&event=2&mon=all&fb=2&club=&ha="]:
        r = get("https://www.bleague.jp/schedule/" + q)
        ks = sorted({int(x) for x in re.findall(r"ScheduleKey=(\d+)", r.text)}); print(q, "keys", len(ks), ks[:3], ks[-3:])
    r = get("https://www.bleague.jp/schedule/?year=2026&event=2&mon=11&fb=2&club=713&ha=1")
    ks = sorted({int(x) for x in re.findall(r"ScheduleKey=(\d+)", r.text)}); print("club713 home nov", len(ks), ks)
if "kls" in which:
    sec("KLS")
    r = get("https://kss-live.com/s2627/ukkls/box.php?id=1")
    if r:
        t = txt(r.text); print(t[:2500])
        for k in ["Gledala", "gledala", "Dvorana", "dvorana", "Hala", "hala", "Publika"]:
            i = t.find(k); print(k, t[max(0,i-200):i+200] if i >= 0 else "-")
