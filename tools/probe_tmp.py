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
    h = j["html"]
    ids = sorted(set(re.findall(r"match(?:/|%2F|\\/)(\d{6,})", h))); print("match ids", len(ids), ids[:3], ids[-3:])
    i = h.find("2893811"); print("ROW", re.sub(r"\s+", " ", h[max(0,i-3000):i+1200]))
    j2 = get("https://www.hks-cbf.hr/hks-statistika-podaci/49925/match/2893811/summary.json?lang=hr").json()
    t = txt(j2["html"])
    for k in ["Gledatelj", "gledatelj", "Attendance", "Publika", "Dvorana", "Lokacija"]:
        i = t.find(k); print(k, t[max(0,i-300):i+200] if i >= 0 else "-")
    print("livestats", sorted(set(re.findall(r"fibalivestats[^\"'\s<]+", j2["html"])))[:5])
    k = t.find("KK"); print("SUMTEXT", t[k:k+1200])
if "kls" in which:
    sec("KLS")
    for u in ["https://kss-live.com/s2627/ukkls/raspored.php", "https://kss-live.com/s2627/ukkls/kalendar.php", "https://kls.rs/kalendar/"]:
        r = get(u)
        if r and r.status_code == 200:
            print(txt(r.text)[:1200]); print("iframes", re.findall(r'<iframe[^>]+src="([^"]+)"', r.text))
    r = get("https://kss-live.com/s2627/ukkls/rezultati.php")
    i = r.text.find("box.php?id=1"); print("ROWHTML", re.sub(r"\s+", " ", r.text[max(0,i-1200):i+400]))
if "jp" in which:
    sec("JP")
    r = get("https://www.bleague.jp/schedule/?year=2026&event=2&mon=all&fb=2&club=&ha=")
    i = r.text.find("ScheduleKey=506379"); print("ROW", re.sub(r"\s+", " ", r.text[max(0,i-2000):i+300]))
    print("forms", re.findall(r'name="(setu[^"]*|date[^"]*|from[^"]*|to[^"]*)"', r.text)[:20])
    print("datelinks", sorted(set(re.findall(r'schedule/\?[^"\']*', r.text)))[:20])
    print("dates", sorted(set(re.findall(r'data-date="([^"]+)"', r.text)))[:40])
