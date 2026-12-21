#!/usr/bin/env python3
"""
Namų rungtynių lankomumas iš OFICIALIŲ lygų svetainių (be Flashscore).

Lygos:
  aus   NBL (Australija)            schedule.nbl.com.au duomenų srautas
  fin   Korisliiga (Suomija)        basket.fi (Sportradar) duomenų srautas
  lvee  Latvijos–Estijos lyga       estlatbl.com + FIBA LiveStats
  bbl   BBL (Vokietija)             easycredit-bbl.de rungtynių puslapiai
  aba   ABA lyga                    aba-liga.com
  ita   LBA (Italija)               legabasket.it duomenų srautas
  pol   PLK (Lenkija)               plk.pl (arena) + Flashscore (lankomumas)
  gre   GBL (Graikija)              esake.gr (arena) + Flashscore (lankomumas)
  isr   Winner League (Izraelis)    basket.co.il (tvarkaraštis, arena, „Viewers“ rungtynių puslapyje)
  vtb   VTB United League           api.vtb-league.com (lankomumas ir arena)
  slo   Liga OTP banka (Slovėnija)  api.kzs.si (lankomumas ir arena)
  nor   BLNO (Norvegija)            NIF terminlister (basket.no) – spectators, salė
  isl   Bónus deild (Islandija)     kki.is rungtynių puslapiai (Playwright) – Áhorfendur, Leikvöllur
  aut   Superliga (Austrija)        basketballaustria.at (Sportradar, embed 260) – attendance, venue
  kbl   KBL (Pietų Korėja)          kbl.or.kr – 팀 관중현황 (kbl-api.sports2i.com) + tvarkaraštis (Playwright)

Kiekvienai lygai rašomi tie patys failai ir tas pats formatas kaip LKL/BBL:
  data/<aplankas>/matches.csv               (+ papildomas stulpelis „arena“ gale)
  data/<aplankas>/attendance_averages.json  ({league, season, updated, clubs:[...]})
  data/<aplankas>/attendance_averages.csv
  data/<aplankas>/unresolved_teams.txt      (klubai, kurių namų rungtynėse dar nėra lankomumo)

Naudojimas:
  pip install requests beautifulsoup4
  python official_attendance.py --league aus
  python official_attendance.py --league all
  python official_attendance.py --league ita --recompute-only
"""
from __future__ import annotations

import argparse
import base64
import csv
import json
import re
import sys
import time
import unicodedata
import zlib
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import os

import requests
from bs4 import BeautifulSoup

from run_status import write_status
from regular_season import playoff_ids

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

MATCH_FIELDS = [
    "league", "season", "match_id", "date", "home", "away",
    "attendance", "source_url", "checked_at", "attempts", "arena", "capacity",
]

# Jei lankomumo dar nėra – bandome kelis kartus, paskui tik kelias dienas po rungtynių.
MAX_ATTEMPTS = 4
RECHECK_DAYS = 3
# Vienkartinis „atgalinis“ patikrinimas: --recheck-days N padidina langą, kiek dienų po rungtynių
# dar bandome gauti trūkstamą lankomumą (pvz. 365 = visos sezono rungtynės be skaičiaus).
# Be šio parametro nieko nesikeičia.
OVERRIDE = {"recheck_days": None}


# --------------------------------------------------------------------------- bendra

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def season_start(season: str) -> str:
    m = re.match(r"(\d{4})", season or "")
    y = int(m.group(1)) if m else datetime.now(timezone.utc).year
    return f"{y:04d}-08-01"


def season_year(season: str) -> int:
    return int(season_start(season)[:4])


def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("ł", "l").replace("Ł", "L").replace("ı", "i").replace("ø", "o").replace("đ", "d")
    s = re.sub(r"[^a-z0-9 ]+", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def clean(s) -> str:
    """Tekstas be kablelių/naujų eilučių (ACBattendance puslapis CSV skaido paprastai per kablelius)."""
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s.replace(", ", " ").replace(",", " ").replace('"', "")


def to_int(v):
    if v in (None, ""):
        return None
    try:
        n = int(re.sub(r"[^\d]", "", str(v)) or "x")
    except ValueError:
        return None
    return n if n > 0 else None


def make_session(referer: str | None = None) -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    if referer:
        s.headers["Referer"] = referer
    return s


STATUS = {"written": False}
BLOCK = {"hits": 0, "last": ""}   # kiek kartų svetainė atsakė „uždrausta“ / patikra prieš robotus
CHALLENGE = re.compile(r"cf-chl|challenge-platform|Just a moment\.\.\.|captcha|Access Denied|turnstile|Turvakontroll", re.I)


def _note_block(r) -> None:
    head = r.text[:3000] if "html" in (r.headers.get("Content-Type") or "") else ""
    if r.status_code in (403, 429, 503) or (head and CHALLENGE.search(head)):
        BLOCK["hits"] += 1
        BLOCK["last"] = f"HTTP {r.status_code} {r.url.split('?')[0]}"


def get(sess: requests.Session, url: str, *, expect_json=False, tries=3, timeout=30, **kw):
    last = None
    for i in range(tries):
        try:
            r = sess.get(url, timeout=timeout, **kw)
            if "charset" not in (r.headers.get("Content-Type") or "").lower() and \
                    (r.encoding or "").lower() in ("", "iso-8859-1", "latin-1"):
                r.encoding = "utf-8"        # be nurodytos koduotės requests spėja Latin-1 (sugadina graikų raides)
            _note_block(r)
            if r.status_code in (400, 403, 404):
                return r
            r.raise_for_status()
            if expect_json:
                r.json()
            return r
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"{url}: {last}")


def load_matches(path: Path) -> dict:
    out = {}
    if path.exists():
        with path.open(newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                mid = (r.get("match_id") or "").strip()
                if mid:
                    out[mid] = r
    return out


def _name_key(name: str) -> str:
    """Klubo pavadinimo raktas be didžiųjų/mažųjų raidžių, diakritikų ir dvigubų tarpų."""
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(s.casefold().split())


def load_club_renames(path: Path) -> dict:
    """data/<lyga>/club_renames.csv (old_name,new_name): klubas sezono viduryje pakeitė pavadinimą
    (pvz. naujas rėmėjas: „FMP MrBit“ → „FMP“) – visos jo rungtynės skaičiuojamos kaip vieno klubo."""
    out = {}
    if path.exists():
        with path.open(newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                a, b = (r.get("old_name") or "").strip(), (r.get("new_name") or "").strip()
                if a and b:
                    out[_name_key(a)] = b
    return out


def merge_club_names(matches: dict, renames: dict | None = None) -> None:
    """Tas pats klubas, bet kitaip parašytas (pvz. „ALBA BERLIN“ ir „ALBA Berlin“), skaičiuojamas kaip vienas.
    Visur paliekamas dažniausiai pasitaikantis rašymas (lygiųjų atveju – abėcėlės tvarka, kad būtų stabilu).
    renames – pakeisti pavadinimai iš club_renames.csv (pritaikomi pirmiausia)."""
    if renames:
        for m in matches.values():
            for f in ("home", "away"):
                n = (m.get(f) or "").strip()
                if n and _name_key(n) in renames:
                    m[f] = renames[_name_key(n)]
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for m in matches.values():
        for f in ("home", "away"):
            n = (m.get(f) or "").strip()
            if n:
                counts[_name_key(n)][n] += 1
    best = {k: sorted(v.items(), key=lambda x: (-x[1], x[0]))[0][0] for k, v in counts.items()}
    for m in matches.values():
        for f in ("home", "away"):
            n = (m.get(f) or "").strip()
            if n:
                m[f] = best[_name_key(n)]


def save_matches(path: Path, matches: dict):
    merge_club_names(matches, load_club_renames(path.parent / "club_renames.csv"))  # vienodiname klubų pavadinimus prieš įrašant ir skaičiuojant vidurkius
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=MATCH_FIELDS)
        w.writeheader()
        for mid in sorted(matches, key=lambda k: (matches[k].get("date", ""), k)):
            w.writerow({k: matches[mid].get(k, "") for k in MATCH_FIELDS})


def needs_fetch(existing: dict | None, recheck_days: int) -> bool:
    if not existing:
        return True
    if existing.get("attendance"):
        return False
    if int(existing.get("attempts") or 0) < MAX_ATTEMPTS:
        return True
    d = (existing.get("date") or "").strip()
    try:
        age = datetime.now(timezone.utc).date() - datetime.strptime(d, "%Y-%m-%d").date()
    except ValueError:
        return False
    return age <= timedelta(days=recheck_days)


def compute_averages(matches: dict, season: str, league: str):
    start = season_start(season)
    per_club: dict[str, list[int]] = defaultdict(list)
    arenas: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    caps: dict[str, int] = {}
    homes: set[str] = set()
    not_regular = playoff_ids(league, matches, season)   # tik reguliarusis sezonas
    for m in matches.values():
        if m.get("season") != season:
            continue
        if str(m.get("match_id")) in not_regular:
            continue
        if (m.get("date") or "") and m["date"] < start:
            continue
        club = (m.get("home") or "").strip()
        if not club:
            continue
        homes.add(club)
        att = to_int(m.get("attendance"))
        if att:
            per_club[club].append(att)
            if (m.get("arena") or "").strip():
                arenas[club][m["arena"].strip()] += 1
                if to_int(m.get("capacity")):
                    caps[m["arena"].strip()] = to_int(m["capacity"])

    rows = []
    for club in sorted(homes):
        vals = per_club.get(club, [])
        row = {"league": league, "season": season, "club": club,
               "home_games_counted": len(vals),
               "average": round(sum(vals) / len(vals)) if vals else None,
               "total": sum(vals),
               "max": max(vals) if vals else None,
               "min": min(vals) if vals else None}
        if arenas.get(club):
            row["arenas"] = [dict({"arena": a, "games": n}, **({"capacity": caps[a]} if a in caps else {}))
                             for a, n in sorted(arenas[club].items(), key=lambda x: -x[1])]
        rows.append(row)
    rows.sort(key=lambda r: (-(r["average"] if r["average"] is not None else -1), r["club"]))
    unresolved = {r["club"] for r in rows if r["average"] is None}
    return rows, unresolved


def write_outputs(data_dir: Path, rows, unresolved, season: str, league: str):
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "attendance_averages.json").write_text(
        json.dumps({"league": league, "season": season, "updated": now_iso(), "clubs": rows},
                   ensure_ascii=False, indent=2),
        encoding="utf-8")
    fields = ["league", "season", "club", "home_games_counted", "average", "total", "max", "min"]
    with (data_dir / "attendance_averages.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r[k]) for k in fields})
    (data_dir / "unresolved_teams.txt").write_text(
        ("\n".join(sorted(unresolved)) + "\n") if unresolved else "", encoding="utf-8")


class Ctx:
    """Vienos lygos būsena per paleidimą."""

    def __init__(self, league: str, data_dir: str, season: str, recheck_days: int = RECHECK_DAYS):
        self.league = league
        self.season = season
        self.dir = Path(data_dir)
        self.path = self.dir / "matches.csv"
        self.matches = load_matches(self.path)
        # --recheck-days gali tik pailginti langą, niekada jo nesutrumpina
        self.recheck = max(recheck_days, OVERRIDE["recheck_days"] or 0)
        self.start = season_start(season)
        self.new_att = 0
        self.fetched = 0
        self.tried = 0        # kiek sužaistų rungtynių tikrinta šį kartą
        self.got_att = 0      # iš jų – su lankomumu
        self.listed = None    # kiek sužaistų rungtynių rasta lygos sąraše (None – nežinoma)
        self.problems: list[str] = []
        self.notes: list[str] = []
        self.source = ""

    def wants(self, mid: str) -> bool:
        return needs_fetch(self.matches.get(str(mid)), self.recheck)

    def put(self, mid, date, home, away, attendance, url, arena="", count_attempt=True, capacity=None):
        mid = str(mid)
        prev = self.matches.get(mid, {})
        att = to_int(attendance)
        if att and not prev.get("attendance"):
            self.new_att += 1
        if count_attempt:
            self.tried += 1
            self.got_att += 1 if att else 0
        self.matches[mid] = {
            "league": self.league, "season": self.season, "match_id": mid,
            "date": date or prev.get("date", ""),
            "home": clean(home) or prev.get("home", ""),
            "away": clean(away) or prev.get("away", ""),
            "attendance": str(att) if att else prev.get("attendance", ""),
            "source_url": url or prev.get("source_url", ""),
            "checked_at": now_iso(),
            "attempts": str(int(prev.get("attempts") or 0) + (1 if count_attempt else 0)),
            "arena": clean(arena) or prev.get("arena", ""),
            "capacity": str(to_int(capacity)) if to_int(capacity) else prev.get("capacity", ""),
        }

    def finish(self) -> int:
        save_matches(self.path, self.matches)
        rows, unresolved = compute_averages(self.matches, self.season, self.league)
        write_outputs(self.dir, rows, unresolved, self.season, self.league)
        games = [m for m in self.matches.values() if m.get("season") == self.season]
        with_att = sum(1 for m in games if to_int(m.get("attendance")))
        print(f"--- {self.league}: naujai rasta su lankomumu {self.new_att}; sezono rungtynių {len(games)}, "
              f"iš jų su lankomumu {with_att}; klubų {len(rows)}")
        for r in rows:
            avg = r["average"] if r["average"] is not None else "—"
            ar = " / ".join(a["arena"] for a in r.get("arenas", []))
            print(f"  {r['club']:<38} {avg:>6}  ({r['home_games_counted']} namų)  {ar}")
        return self.report()

    def report(self) -> int:
        """Ar nepanašu, kad svetainė blokuoja / pasikeitė – įrašoma į run_status.json (rodoma puslapyje)."""
        known = sum(1 for m in self.matches.values() if m.get("season") == self.season)
        late = today() > (datetime.strptime(self.start, "%Y-%m-%d") + timedelta(days=40)).date().isoformat()
        if BLOCK["hits"] >= 3 and not self.got_att:
            self.problems.append(f"svetainė {BLOCK['hits']} k. atsisakė duoti duomenis ({BLOCK['last']}) – greičiausiai blokuoja")
        if not self.problems and self.listed == 0 and (known or late):
            self.problems.append("lygos svetainėje nerasta nė vienų sužaistų rungtynių"
                                 + (f", nors anksčiau buvo {known}" if known else "")
                                 + " – svetainė pasikeitė arba blokuoja skaitymą")
        if self.tried >= 4 and not self.got_att:
            self.notes.append(f"Patikrinta {self.tried} sužaistų rungtynių, bet nė vienose nerasta lankomumo")
        up = os.environ.get("UPSTREAM_OUTCOME", "")
        if up == "failure":
            self.problems.append(os.environ.get("UPSTREAM_NAME", "ankstesnis žingsnis") + " nepavyko")
        STATUS["written"] = True
        write_status(self.dir, self.league, self.source or SOURCES.get(self.league, ""), not self.problems,
                     "; ".join(self.problems), self.notes, self.new_att)
        return 1 if self.problems else 0


def date_from_iso(s: str) -> str:
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s or "")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else ""


def date_from_dmy(s: str) -> str:
    m = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", s or "")
    return f"{int(m.group(3)):04d}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else ""


# --------------------------------------------------------------------------- Australija (NBL)

def run_aus(args) -> int:
    ctx = Ctx("NBL", args.data_dir or "data/nbl", args.season)
    base = "https://schedule.nbl.com.au"
    sess = make_session(base + "/nbl")
    url = f"{base}/api/calendar/schedule?league=nbl&limit=500&offset=0"
    j = get(sess, url, expect_json=True).json()
    if str(j.get("year") or "") not in ("", str(season_year(args.season))):
        j = get(sess, url + f"&year={season_year(args.season)}", expect_json=True).json()
    games = [m for m in j.get("matches", [])
             if m.get("season_type") == "regular" and m.get("phase") == "complete"]   # be Blitz / ikisezoninių
    print(f"NBL: baigtų sezono rungtynių {len(games)}")
    ctx.listed = len(games)
    todo = [m for m in games if ctx.wants(m["id"])][: args.max_fetch]
    for m in todo:
        d = datetime.fromtimestamp(m["starts_at_ms"] / 1000, tz=timezone(timedelta(hours=10))).date().isoformat() \
            if m.get("starts_at_ms") else ""
        det = get(sess, f"{base}/api/calendar/match?match={m['id']}&league=nbl", expect_json=True).json()
        mm = det.get("match") or {}
        venue = (mm.get("venue") or {}).get("name") or m.get("venue_name") or ""
        ctx.put(m["id"], d, m["home"]["name"], m["away"]["name"], mm.get("attendance"),
                f"{base}/match?league=NBL&match={m['id']}", venue)
        print(f"  {d} {m['home']['name']} – {m['away']['name']}: {mm.get('attendance')} ({venue})")
        time.sleep(args.delay)
    return ctx.finish()


# --------------------------------------------------------------------------- Suomija (Korisliiga, Sportradar)

def sr_state(obj: dict) -> str:
    raw = zlib.compress(json.dumps(obj).encode())
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def run_fin(args) -> int:
    ctx = Ctx("Korisliiga", args.data_dir or "data/fin", args.season)
    api = "https://embed-api.eui.connect.sportradar.com/v1/embed/322"
    sess = make_session("https://basket.fi/")
    sess.headers["Origin"] = "https://basket.fi"
    sid = args.season_id or get(sess, f"{api}/fixtures", expect_json=True).json()["data"]["seasonId"]
    st = sr_state({"s": sid, "l": "en-EN", "z": "RESULTS"})
    fx = get(sess, f"{api}/fixtures?state={st}", expect_json=True).json()["data"]["fixtures"] or []
    print(f"Korisliiga: sezonas {sid}, rezultatų {len(fx)}")
    ctx.listed = len(fx)
    for f in fx:
        # tik runkosarja + jatkosarja (kaip Korisliiga Excel faile); be pudotuspelit / karsinnat
        pool = f.get("pool") or ""
        if pool and not re.search(r"runkosarja|jatkosarja|loppusarja|regular", pool, re.I):
            continue
        comp = f.get("competitors") or []
        if len(comp) < 2 or any(c.get("score") is None for c in comp):
            continue
        home = next((c for c in comp if c.get("isHome")), comp[0])
        away = next((c for c in comp if c is not home), comp[1])
        d = date_from_iso(f.get("startTimeLocal") or f.get("startTimeUTC") or "")
        if d and d < ctx.start:
            continue
        mid = f["fixtureId"]
        if not ctx.wants(mid):
            continue
        link = "https://basket.fi/live/?~w=f~" + sr_state({"s": sid, "l": "en-EN", "f": mid, "z": "statistics"})
        ctx.put(mid, d, home["name"], away["name"], f.get("attendance"), link, f.get("venue") or "")
    return ctx.finish()


# --------------------------------------------------------------------------- Austrija (win2day Superliga, Sportradar)
# Tas pats Sportradar srautas kaip Suomijoje (basketballaustria.at puslapio „Spielplan → Ergebnisse“ valdiklis, embed 260).
# Imamas tik reguliarusis sezonas (fixtureType REGULAR, „Spieltag“); atkrintamosios (Playoff, Viertel-/Halbfinale, Finale) praleidžiamos.
AUT_API = "https://embed-api.eui.connect.sportradar.com/v1/embed/260"
AUT_NOT_REGULAR = re.compile(r"play.?off|viertel|halb|finale|final|qualifikation|platzierung|relegation", re.I)


def run_aut(args) -> int:
    ctx = Ctx("Superliga", args.data_dir or "data/aut", args.season)
    sess = make_session("https://www.basketballaustria.at/")
    sess.headers["Origin"] = "https://www.basketballaustria.at"
    sid = args.season_id or get(sess, f"{AUT_API}/fixtures", expect_json=True).json()["data"]["seasonId"]
    st = sr_state({"s": sid, "l": "de-DE", "z": "RESULTS"})
    fx = get(sess, f"{AUT_API}/fixtures?state={st}", expect_json=True).json()["data"]["fixtures"] or []
    pools = sorted({f.get("pool") or "" for f in fx})
    print(f"Superliga: sezonas {sid}, rezultatų {len(fx)}, etapai: {pools}")
    ctx.listed = len(fx)
    for f in fx:
        # fixtureType: REGULAR = reguliarusis sezonas (pool lauke etapas dažnai tuščias)
        if (f.get("fixtureType") or "REGULAR").upper() != "REGULAR" or AUT_NOT_REGULAR.search(
                f"{f.get('pool') or ''} {f.get('round') or ''}"):
            continue
        comp = f.get("competitors") or []
        if len(comp) < 2 or any(c.get("score") is None for c in comp):
            continue
        home = next((c for c in comp if c.get("isHome")), comp[0])
        away = next((c for c in comp if c is not home), comp[1])
        d = date_from_iso(f.get("startTimeLocal") or f.get("startTimeUTC") or "")
        if d and d < ctx.start:
            continue
        mid = f["fixtureId"]
        if not ctx.wants(mid):
            continue
        link = "https://www.basketballaustria.at/bsl/saison/spielplan?~w=f~" + sr_state(
            {"s": sid, "l": "de-DE", "f": mid, "z": "statistics"})
        ctx.put(mid, d, home["name"], away["name"], f.get("attendance"), link, f.get("venue") or "")
    return ctx.finish()


# --------------------------------------------------------------------------- Latvijos–Estijos lyga

LVEE_EE = "https://www.basket.ee/et/ajakava-ja-tulemused"
# Estijos krepšinio federacijos svetainė: ta pati lyga (chid=g23 – Estonian-Latvian Basketball League); naudojama,
# kai estlatbl.com uždeda patikrą prieš robotus (Cloudflare Turnstile) ir rungtynių sąrašo neatiduoda
LVEE_EE_LIST = LVEE_EE + "?action=results&chid=g23&team=&place=&start_date=&end_date=&broadcast="


def lvee_parse(html: str, comp: str = "") -> list[dict]:
    """Sužaistos rungtynės iš rezultatų lentelės (estlatbl.com ir basket.ee – ta pati lentelė).
    comp – jei nurodyta, imamos tik tos lygos eilutės (basket.ee rodo ir kitas lygas)."""
    soup = BeautifulSoup(html, "html.parser")
    played = []
    for td in soup.select("td.homeTeam"):
        tr = td.find_parent("tr")
        if tr is None:
            continue
        m = re.search(r"results/(\d+)", str(tr)) or re.search(r"gid=(\d+)", str(tr))
        res = tr.select_one("td.result")
        if not m or not res or not re.search(r"\d+\s*:\s*\d+", res.get_text()):
            continue
        if comp:
            cp = tr.select_one("td.competition")
            if not cp or comp.lower() not in cp.get_text(" ", strip=True).lower():
                continue
        dt = tr.select_one(".dateAndTime")
        ar = tr.select_one(".arena")
        h = tr.select_one(".homeTeamNameDesktop")
        a = tr.select_one(".visitorTeamNameDesktop")
        played.append({
            "gid": m.group(1),
            "date": date_from_dmy(dt.get_text() if dt else ""),
            "arena": ar.get_text(" ", strip=True) if ar else "",
            "home": h.get_text(strip=True) if h else "",
            "away": a.get_text(strip=True) if a else "",
        })
    return played


def lvee_fiba_id(sess, site: str, gid: str, use_site: bool) -> str | None:
    """FIBA LiveStats rungtynių numeris: pirmiausia iš estlatbl.com, jei nepavyksta – iš basket.ee rungtynių puslapio."""
    rx = r"fibalivestats[^\"'\s]*?/u/[A-Za-z0-9]+/(\d{6,})"
    if use_site:
        try:
            r = get(sess, f"{site}/en/results/{gid}/live-stats", allow_redirects=True)
            fm = re.search(r"geniussports\.com/u/[^/]+/(\d+)", r.url) or re.search(rx, r.text)
            if fm:
                return fm.group(1)
        except Exception as e:  # noqa: BLE001
            print(f"  {gid}: estlatbl.com klaida {e}", file=sys.stderr)
    try:
        r = get(make_session(LVEE_EE_LIST), f"{LVEE_EE}?gid={gid}")
        fm = re.search(rx, r.text)
        return fm.group(1) if fm else None
    except Exception as e:  # noqa: BLE001
        print(f"  {gid}: basket.ee klaida {e}", file=sys.stderr)
        return None


def run_lvee(args) -> int:
    ctx = Ctx("LEBL", args.data_dir or "data/lvee", args.season)
    site = "https://www.estlatbl.com"
    sess = make_session(site + "/en/results")
    played = lvee_parse(get(sess, f"{site}/en/results").text)
    use_site = bool(played)
    if not played:
        print("LEBL: estlatbl.com rungtynių sąrašo neatidavė (patikra prieš robotus?) – naudojama basket.ee")
        played = lvee_parse(get(make_session(LVEE_EE_LIST), LVEE_EE_LIST).text, comp="Estonian-Latvian")
    print(f"LEBL: sužaistų rungtynių sąraše {len(played)}")
    ctx.listed = len(played)
    todo = [g for g in played if (not g["date"] or g["date"] >= ctx.start) and ctx.wants(g["gid"])]
    for g in todo[: args.max_fetch]:
        att, src = None, f"{site}/en/results/{g['gid']}/boxscore"
        try:
            fid = lvee_fiba_id(sess, site, g["gid"], use_site)
            if fid:
                src = f"https://fibalivestats.dcd.shared.geniussports.com/u/EBF/{fid}/"
                dj = get(make_session(src), f"https://fibalivestats.dcd.shared.geniussports.com/data/{fid}/data.json",
                         expect_json=True)
                if dj.status_code == 200:
                    att = dj.json().get("attendance")
        except Exception as e:  # noqa: BLE001
            print(f"  {g['gid']}: klaida {e}", file=sys.stderr)
        ctx.put(g["gid"], g["date"], g["home"], g["away"], att, src, g["arena"])
        print(f"  {g['date']} {g['home']} – {g['away']}: {att} ({g['arena']})")
        time.sleep(args.delay)
    return ctx.finish()


# --------------------------------------------------------------------------- Vokietija (BBL, oficiali svetainė)

BBL = "https://www.easycredit-bbl.de"
NEXT_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def bbl_game(sess, gid) -> dict | None:
    r = get(sess, f"{BBL}/spiele/{gid}")
    if r.status_code != 200:
        return None
    m = NEXT_RE.search(r.text)
    if not m:
        return None
    try:
        return json.loads(m.group(1))["props"]["pageProps"]["initialGameData"]
    except Exception:  # noqa: BLE001
        return None


def bbl_recent(sess, yr) -> list[str] | None:
    """Paskutinės 9 sužaistos reguliariojo sezono (Hauptrunde) rungtynės – tas pats sąrašas, kurį rodo
    easycredit-bbl.de/saison/spielplaene_liga-pokalspiele/hauptrunde. Lyga leidžia skaityti tik 1 puslapį,
    todėl juo surandamos naujos rungtynės, o visas sezonas – pagal rungtynių ID."""
    url = (f"https://api.basketball-bundesliga.de/games?currentPage=1&gameType=finished"
           f"&competition=BBL&stages[]=MAIN_ROUND&seasonId={yr}")
    try:
        r = sess.get(url, timeout=30, headers={"Origin": BBL, "Referer": BBL + "/"})
        if r.status_code != 200:
            return None
        return [str(x["id"]) for x in r.json().get("items", []) if x.get("id")]
    except Exception:  # noqa: BLE001
        return None


def run_bbl(args) -> int:
    data_dir = Path(args.data_dir or "data/bbl")
    ctx = Ctx("BBL", str(data_dir), args.season)
    # Senos Flashscore eilutės (kiti match_id) – oficialūs duomenys jas pakeičia
    fs_rows = {k: v for k, v in ctx.matches.items() if "flashscore" in (v.get("source_url") or "")}
    ctx.matches = {k: v for k, v in ctx.matches.items() if k not in fs_rows}
    sess = make_session(BBL + "/")
    yr = season_year(args.season)
    cache_path = data_dir / "official_games.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}

    seen: dict[str, dict] = {}

    def probe(gid) -> bool:
        g = bbl_game(sess, gid)
        time.sleep(0.15)
        if not g or str(g.get("seasonId")) != str(yr):
            return False
        seen[str(gid)] = g
        cache[str(gid)] = {"t": g.get("scheduledTime") or "", "c": g.get("competition") or "", "s": g.get("stage") or ""}
        return True

    recent = bbl_recent(sess, yr)
    if not cache:
        seeds = sorted({int(x) for x in re.findall(r"/spiele/(\d{6,})", get(sess, BBL + "/").text)}
                       | {int(x) for x in (recent or [])})
        if not seeds:
            print("BBL: nerasta rungtynių nuorodų pradiniame puslapyje", file=sys.stderr)
            return 1
        for s in seeds:
            probe(s)
        lo, hi = min(seeds), max(seeds)
        for step, start in ((-1, lo - 1), (1, hi + 1)):
            miss, gid = 0, start
            while miss < 40:
                miss = 0 if probe(gid) else miss + 1
                gid += step
        lo = min(int(k) for k in cache) if cache else lo
        for gid in range(lo, max(int(k) for k in cache) + 1):  # spragos tarp
            if str(gid) not in cache:
                probe(gid)
    elif recent is not None:  # naujos rungtynės – iš lygos sąrašo (1 užklausa vietoj ID skenavimo)
        for gid in recent:
            if gid not in cache:
                probe(int(gid))
    else:  # sąrašas nepasiekiamas – kaip anksčiau, tikrinami ID sąrašo gale
        miss, gid = 0, max(int(k) for k in cache) + 1
        while miss < 25:
            miss = 0 if probe(gid) else miss + 1
            gid += 1
    print(f"BBL: žinomų sezono rungtynių {len(cache)}")

    now = datetime.now(timezone.utc).isoformat()
    # tik BBL (ne Pokal) ir tik reguliarusis sezonas (stage MAIN_ROUND, ne playoffs)
    due = sorted((k for k, v in cache.items() if v["c"] == "BBL" and v.get("s", "") in ("", "MAIN_ROUND")
                  and v["t"] and v["t"] < now),
                 key=lambda k: cache[k]["t"])
    todo = [k for k in due if ctx.wants(k)][: args.max_fetch]
    for gid in todo:
        g = seen.get(gid) or bbl_game(sess, gid)
        if not g:
            continue
        cache[gid]["t"] = g.get("scheduledTime") or cache[gid]["t"]
        cache[gid]["s"] = g.get("stage") or ""
        if g.get("stage") and g.get("stage") != "MAIN_ROUND":
            continue  # atkrintamosios – neįskaičiuojamos
        if g.get("gameProgress") != "E" and g.get("status") not in ("OFFICIAL", "FINISHED", "ENDED"):
            continue  # dar nesužaista / atidėta
        sp = (g.get("result") or {}).get("spectators")
        v = g.get("venue") or {}
        home = (g.get("homeTeam") or {}).get("name", "")
        away = (g.get("guestTeam") or {}).get("name", "")
        d = date_from_iso(g.get("scheduledTime") or "")
        ctx.put(gid, d, home, away, sp, f"{BBL}/spiele/{gid}", v.get("name", ""), capacity=v.get("capacity"))
        print(f"  {d} {home} – {away}: {sp} ({v.get('name', '')}, talpa {v.get('capacity')})")
        if gid not in seen:
            time.sleep(args.delay)
    if not any(to_int(m.get("attendance")) for m in ctx.matches.values()):
        print("BBL: oficialioje svetainėje nepavyko gauti lankomumo – failai nekeičiami", file=sys.stderr)
        return 1
    # Apsauga: jei oficialioje svetainėje rasta mažiau rungtynių su lankomumu nei turėjo Flashscore –
    # nieko nekeičiame (senieji duomenys lieka), kitą kartą bandoma iš naujo
    n_off = sum(1 for m in ctx.matches.values() if m.get("season") == args.season and to_int(m.get("attendance")))
    n_fs = sum(1 for m in fs_rows.values() if m.get("season") == args.season and to_int(m.get("attendance")))
    if n_off < n_fs:
        print(f"BBL: oficialioje svetainėje su lankomumu {n_off}, Flashscore – {n_fs}; failai nekeičiami", file=sys.stderr)
        write_status(ctx.dir, "BBL", SOURCES["BBL"], True, "",
                     [f"Oficialioje svetainėje kol kas rasta {n_off} rungtynių su lankomumu (Flashscore – {n_fs}), "
                      f"todėl rodomi ankstesni Flashscore duomenys"])
        STATUS["written"] = True
        return 0
    # Sąrašas įrašomas tik po sėkmingo paleidimo: jo buvimas reiškia, kad oficialus šaltinis veikia
    cache_path.write_text(json.dumps(cache, indent=0, sort_keys=True), encoding="utf-8")
    return ctx.finish()


# --------------------------------------------------------------------------- ABA lyga

def run_aba(args) -> int:
    ctx = Ctx("ABA", args.data_dir or "data/aba", args.season)
    site = "https://www.aba-liga.com"
    code = args.season_id or str(season_year(args.season) - 2000)
    sess = make_session(site + "/")
    soup = BeautifulSoup(get(sess, f"{site}/calendar/{code}/1/").text, "html.parser")
    played = []
    for tr in soup.select("table.league_calendar_table tbody tr"):
        # turo pavadinimas (ROUND 5, Top8 - R1, Play-out - R3, Play-in, Quarter-finals…): be atkrintamųjų
        panel = tr.find_parent("div", class_="panel")
        title = panel.select_one(".panel-title").get_text(" ", strip=True) if panel and panel.select_one(".panel-title") else ""
        if re.search(r"play-?in|playoff|play-off|quarter|semi|final|third|bronze", title, re.I):
            continue
        tds = tr.find_all("td")
        a = tr.find("a", href=re.compile(rf"/match/\d+/{code}/1/Overview/"))
        if len(tds) < 3 or not a:
            continue
        if not re.search(r"\d+\s*:\s*\d+", tds[1].get_text()):
            continue
        mid = re.search(r"/match/(\d+)/", a["href"]).group(1)
        href = a["href"] if a["href"].startswith("http") else site + a["href"]
        played.append((mid, href, date_from_dmy(tds[2].get_text())))
    print(f"ABA: sužaistų rungtynių {len(played)}")
    ctx.listed = len(played)
    todo = [p for p in played if ctx.wants(p[0])][: args.max_fetch]
    for mid, href, d in todo:
        ps = BeautifulSoup(get(sess, href).text, "html.parser")
        home = (ps.find("input", id="match_data_home") or {}).get("value", "")
        away = (ps.find("input", id="match_data_guest") or {}).get("value", "")
        box = ps.select_one(".dateAndVenue_container")
        att, venue = None, ""
        if box:
            icon = box.find("i", class_=re.compile("fa-users"))
            if icon:
                sib = icon.next_sibling
                att = to_int(sib if isinstance(sib, str) else (sib.get_text() if sib else ""))
            vm = re.search(r"Venue:\s*(.+)", box.get_text("\n"))
            venue = vm.group(1).strip() if vm else ""
            d = date_from_dmy(box.get_text()) or d
        ctx.put(mid, d, home, away, att, href, venue)
        print(f"  {d} {home} – {away}: {att} ({venue})")
        time.sleep(args.delay)
    return ctx.finish()


# --------------------------------------------------------------------------- Italija (LBA)

def run_ita(args) -> int:
    # LBA dažnai įrašo 0 žiūrovų – tokios rungtynės tikrinamos dar 3 savaites
    ctx = Ctx("LBA", args.data_dir or "data/ita", args.season, recheck_days=21)
    site = "https://www.legabasket.it"
    champ = args.season_id or "602"   # 602 = Regular Season 2026/27
    sess = make_session(site + "/")
    cal = lambda d: get(sess, f"{site}/api/championships/get-championships-calendar-by-id?id={champ}&d={d}",  # noqa: E731
                        expect_json=True).json()
    first = cal(1)
    ndays = len((first.get("filters") or {}).get("days") or []) or 40
    played = []
    for d in range(1, ndays + 1):
        j = first if d == 1 else cal(d)
        ms = j.get("matches") or []
        played += [m for m in ms if str(m.get("game_status")) == "2"]
        if ms and all(str(m.get("game_status")) == "0" for m in ms):
            break  # toliau – dar nežaistos dienos
        time.sleep(0.2)
    print(f"LBA: sužaistų rungtynių {len(played)}")
    ctx.listed = len(played)
    for m in [m for m in played if ctx.wants(m["id"])][: args.max_fetch]:
        det = (get(sess, f"{site}/api/championships/get-championships-matches-by-id?id={m['id']}",
                   expect_json=True).json().get("match") or {})
        d = date_from_iso(det.get("match_datetime") or m.get("match_datetime") or "")
        venue = det.get("plant_name") or m.get("plant_name") or ""
        ctx.put(m["id"], d, m["h_team_name"], m["v_team_name"], det.get("spectators"),
                f"{site}/game/{m['id']}", venue)
        print(f"  {d} {m['h_team_name']} – {m['v_team_name']}: {det.get('spectators')} ({venue})")
        time.sleep(args.delay)
    return ctx.finish()


# --------------------------------------------------------------------------- Lenkija (PLK + Flashscore)

PLK = "https://plk.pl"


def plk_game(sess, gid) -> dict | None:
    r = get(sess, f"{PLK}/api/webpage/game/{gid}")
    if r.status_code != 200:
        return None
    try:
        return r.json().get("game")
    except ValueError:
        return None


def plk_regular(g: dict) -> bool:
    r = ((g.get("round") or {}).get("name") or "").lower()
    return not r or "zasadnicz" in r


def tokens(s: str) -> set[str]:
    stop = {"mks", "ks", "wks", "bc", "kk", "sks", "basket", "energa", "pge", "enea", "start", "the"}
    return {t for t in norm(s).split() if len(t) >= 3 and t not in stop}


def run_pol(args) -> int:
    data_dir = Path(args.data_dir or "data/pol")
    ctx = Ctx("PLK", str(data_dir), args.season, recheck_days=5)
    sess = make_session(PLK + "/")
    cache_path = data_dir / "plk_games.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}

    html = get(sess, f"{PLK}/terminarz-i-wyniki").text.replace('\\"', '"')
    seeds = [(int(a), b) for a, b in re.findall(r'"id":"(\d{6})","seasonId":"(\d+)","league":\{"id":2,', html)]
    season_id = args.season_id or (str(max(int(b) for _, b in seeds)) if seeds else None)
    if not season_id:
        print("PLK: nepavyko nustatyti sezono", file=sys.stderr)
        return 1

    def probe(gid) -> bool:
        hits = BLOCK["hits"]
        g = plk_game(sess, gid)
        time.sleep(0.15)
        if not g:
            BLOCK["hits"] = hits   # dar neegzistuojančios rungtynės plk.pl atsako 403 – tai ne blokavimas
        if not g or str(g.get("seasonId")) != str(season_id) or (g.get("league") or {}).get("id") != 2:
            return False
        # tik „Runda Zasadnicza“ (reguliarusis sezonas); atkrintamosios pažymimos „x“ ir nebetikrinamos
        cache[str(gid)] = (g.get("dateLocal") or "")[:10] if plk_regular(g) else "x"
        return True

    ids = [s for s, b in seeds if b == season_id]
    if not cache and ids:
        for s in ids:
            probe(s)
        for step, start in ((-1, min(ids) - 1), (1, max(ids) + 1)):
            miss, gid = 0, start
            while miss < 30:
                miss = 0 if probe(gid) else miss + 1
                gid += step
    elif cache:
        miss, gid = 0, max(int(k) for k in cache) + 1
        while miss < 15:
            miss = 0 if probe(gid) else miss + 1
            gid += 1
    cache_path.write_text(json.dumps(cache, indent=0, sort_keys=True), encoding="utf-8")
    print(f"PLK: žinomų sezono rungtynių {len(cache)}")

    # Flashscore lankomumas (renka flashscore_attendance.py --league pol)
    fs = load_matches(data_dir / "flashscore" / "matches.csv")
    fs = [m for m in fs.values() if to_int(m.get("attendance"))]

    used = {m.get("source_url") for m in ctx.matches.values() if "flashscore" in (m.get("source_url") or "")}

    def fs_att(d: str, home: str, away: str):
        best, score = None, 0
        th, ta = tokens(home), tokens(away)
        for m in fs:
            try:
                dd = abs((datetime.strptime(m["date"], "%Y-%m-%d") - datetime.strptime(d, "%Y-%m-%d")).days)
            except ValueError:
                continue
            if dd > 1 or m.get("source_url") in used:
                continue
            fh, fa = tokens(m.get("home", "")), tokens(m.get("away", ""))
            sc = (2 if th & fh else 0) + (1 if ta & fa else 0)
            if sc > score:
                best, score = m, sc
        if best and score >= 3:   # sutampa ir šeimininkai, ir svečiai
            used.add(best.get("source_url"))
            return best["attendance"], best["source_url"]
        return None, ""

    td = today()
    for gid in sorted((k for k, d in cache.items() if d and d <= td), key=lambda k: cache[k]):
        prev = ctx.matches.get(gid)
        if prev and prev.get("attendance"):
            continue
        if prev and prev.get("home"):   # arena jau žinoma – tik ieškome lankomumo Flashscore
            att, src = fs_att(prev["date"], prev["home"], prev["away"])
            if att:
                ctx.put(gid, prev["date"], prev["home"], prev["away"], att, src, prev.get("arena", ""),
                        count_attempt=False)
            continue
        g = plk_game(sess, gid)
        time.sleep(args.delay)
        if not g or not g.get("isFinished"):
            continue
        if not plk_regular(g):
            cache[gid] = "x"
            continue
        d = (g.get("dateLocal") or "")[:10]
        home, away = g.get("homeTeamName", ""), g.get("guestTeamName", "")
        att, src = fs_att(d, home, away)
        ctx.put(gid, d, home, away, att, src or f"{PLK}/mecz/{gid}/{g.get('slug', '')}",
                (g.get("venue") or {}).get("name", ""))
        print(f"  {d} {home} – {away}: {att} ({(g.get('venue') or {}).get('name', '')})")
    return ctx.finish()


# --------------------------------------------------------------------------- Graikija (esake.gr + Flashscore)

ESAKE = "https://www.esake.gr"
GR = {"α": "a", "β": "v", "γ": "g", "δ": "d", "ε": "e", "ζ": "z", "η": "i", "θ": "th", "ι": "i", "κ": "k",
      "λ": "l", "μ": "m", "ν": "n", "ξ": "x", "ο": "o", "π": "p", "ρ": "r", "σ": "s", "ς": "s", "τ": "t",
      "υ": "y", "φ": "f", "χ": "ch", "ψ": "ps", "ω": "o"}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def greeklish(s: str) -> str:
    s = unicodedata.normalize("NFD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    for a, b in (("ευ", "ef"), ("αυ", "af"), ("ου", "ou"), ("γκ", "g"), ("ντ", "d")):
        s = s.replace(a, b)
    return "".join(GR.get(c, c) for c in s)


GR_STOP = {"betsson", "bc", "elabet", "aktor", "cola", "hotels", "collection", "as", "bk", "ke", "basket", "athens",
           "rhodes", "iaponiki", "patras", "patron", "doxa", "kae"}


def gr_tokens(s: str) -> list[str]:
    t = [t for t in re.sub(r"[^a-z0-9 ]+", " ", greeklish(s)).split() if len(t) >= 3 and t not in GR_STOP]
    return [x for x in t if x != "vikos"] if "promitheas" in t else t   # „ΒΙΚΟΣ COLA“ – Promitheo rėmėjas


def gr_same(a: str, b: str) -> bool:
    A, B = gr_tokens(a), gr_tokens(b)
    return any(x[:4] == y[:4] for x in A for y in B)


FS_URL = re.compile(r"/match/basketball/([a-z0-9-]+?)-([A-Za-z0-9]{8})/([a-z0-9-]+?)-([A-Za-z0-9]{8})/")


def _fs_words(s: str) -> list[str]:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    return re.sub(r"[^a-z0-9]+", " ", s).split()


def fs_full_name(name: str, url: str) -> str:
    """Pilnas Flashscore klubo pavadinimas pagal rungtynių nuorodą.
    Flashscore rinkėjas pavadinimus „išvalo“ ir nukerpa pirmą trumpą žodį didžiosiomis raidėmis
    („AEK Athens“ -> „Athens“), o nuorodoje (…/aek-athens-ID/…) pavadinimas išlieka pilnas.
    Jei išvalytas vardas yra tikrai vienos nuorodos pavadinimo galas – grąžinamas pilnas pavadinimas."""
    m = FS_URL.search(url or "")
    words = _fs_words(name)
    if not m or not words:
        return name
    hits = []
    for slug in (m.group(1), m.group(3)):
        sw = slug.split("-")
        if len(sw) >= len(words) and sw[-len(words):] == words:
            hits.append(sw)
    if len(hits) == 1 and len(hits[0]) > len(words):
        return " ".join(w.capitalize() for w in hits[0])
    return name


def run_gre(args) -> int:
    data_dir = Path(args.data_dir or "data/gre")
    ctx = Ctx("GBL", str(data_dir), args.season)
    sess = make_session(ESAKE + "/")
    yr = season_year(args.season)
    first = get(sess, f"{ESAKE}/en/action/EsakeResults").text
    champ = args.season_id
    if not champ:
        opts = re.findall(r'<option value="([0-9A-F]{8})"[^>]*>([^<]+)</option>', first)
        # tik lygos sezonas (pvz. „Stoiximan GBL 2026-2027“), ne taurė
        champ = next((v for v, t in opts if f"{yr}-{yr + 1}" in t and re.search(r"GBL|League", t, re.I)
                      and not re.search(r"cup|κύπελλο|kypello", t, re.I)), None)
    if not champ:
        print("GBL: nerastas sezono ID", file=sys.stderr)
        return 1
    soup = BeautifulSoup(get(sess, f"{ESAKE}/en/action/EsakeResults?idchampionship={champ}").text, "html.parser")
    series = list(dict.fromkeys(o.get("value") for o in soup.select("#series option") if o.get("value"))) \
        or [f"{i:02d}" for i in range(1, 27)]

    games = []
    for sr in series:
        ps = BeautifulSoup(get(sess, f"{ESAKE}/en/action/EsakeResults?idchampionship={champ}&idteam=&idseason=00000001&series={sr}").text,
                           "html.parser")
        found = 0
        for g in ps.select(".esake-program-game"):
            m = re.search(r"idgame=([0-9A-F]+)", str(g))
            info = [i.get_text(" ", strip=True) for i in g.select(".esake-program-game-info")]
            spans = []
            for sp in g.select(".esake-program-game-col-2 span"):
                for br in sp.find_all("br"):
                    br.replace_with(" ")
                spans.append(re.sub(r"\s+", " ", sp.get_text(" ")).strip())
            if not m or len(spans) < 3:
                continue
            found += 1
            if not re.search(r"\d+\s*-\s*\d+", spans[1]):
                continue  # dar nesužaista
            dm = re.search(r"(\d{1,2})\s+([A-Za-z]{3})", info[0] if info else "")
            d = ""
            if dm and dm.group(2).lower() in MONTHS:
                mo = MONTHS[dm.group(2).lower()]
                d = f"{yr + (0 if mo >= 8 else 1):04d}-{mo:02d}-{int(dm.group(1)):02d}"
            arena = info[1] if len(info) > 1 else ""
            closed = bool(re.search(r"ΚΕΚΛΕΙΣΜΕΝΩΝ", arena))
            arena = re.sub(r"\s*-?\s*ΚΕΚΛΕΙΣΜΕΝΩΝ.*$", "", arena).strip()
            games.append({"id": m.group(1), "date": d, "home": spans[0], "away": spans[2], "arena": arena, "closed": closed})
        if not found:
            break
        time.sleep(0.2)
    print(f"GBL: sužaistų rungtynių {len(games)}")
    ctx.listed = len(games)

    fs = list(load_matches(data_dir / "flashscore" / "matches.csv").values())

    def fs_match(g):
        best, score = None, 0
        for m in fs:
            try:
                dd = abs((datetime.strptime(m["date"], "%Y-%m-%d") - datetime.strptime(g["date"], "%Y-%m-%d")).days)
            except ValueError:
                continue
            if dd > 1:
                continue
            sc = (2 if gr_same(g["home"], fs_full_name(m.get("home", ""), m.get("source_url", ""))) else 0) \
                + (1 if gr_same(g["away"], fs_full_name(m.get("away", ""), m.get("source_url", ""))) else 0)
            if sc > score:
                best, score = m, sc
        return best if score >= 3 else None

    # Graikiški pavadinimai -> Flashscore (lotyniški) – kad klubo vardas būtų vienodas visose rungtynėse
    names = {}
    pairs = [(g, fs_match(g)) for g in games]
    # jau įrašytų rungtynių klubų pavadinimai nekeičiami (kad klubas nepakeistų vardo tarp paleidimų)
    for g in games:
        pv = ctx.matches.get(g["id"], {})
        if pv.get("home") and pv.get("away"):
            names.setdefault(g["home"], pv["home"])
            names.setdefault(g["away"], pv["away"])
    for g, m in pairs:
        if m:
            # nukirptų pavadinimų („Athens“ vietoj „AEK Athens“) rodymui nenaudojame – tada lieka vardas iš esake.gr
            if fs_full_name(m["home"], m.get("source_url", "")) == m["home"]:
                names.setdefault(g["home"], m["home"])
            if fs_full_name(m["away"], m.get("source_url", "")) == m["away"]:
                names.setdefault(g["away"], m["away"])
    nice = lambda n: names.get(n) or " ".join(w.capitalize() for w in greeklish(n).split())  # noqa: E731
    for g, m in pairs:
        att = None if g["closed"] else (m.get("attendance") if m else None)
        src = (m or {}).get("source_url") or f"{ESAKE}/en/action/EsakegameView?idgame={g['id']}&mode=3"
        prev = ctx.matches.get(g["id"], {})
        if prev.get("attendance") and not att:
            continue
        ctx.put(g["id"], g["date"], nice(g["home"]), nice(g["away"]), att, src, g["arena"], count_attempt=False)
    return ctx.finish()



# --------------------------------------------------------------------------- Izraelis (Winner League)

ISR = "https://basket.co.il"
ISR_ROUNDS = 26          # reguliarusis sezonas: 14 komandų × 2 ratai (27+ – play-out, play-in, atkrintamosios)
ISR_SCORE = re.compile(r"^\s*(\d{2,3})\s*-\s*(\d{2,3})")
ISR_VIEWERS = re.compile(r"(?:Viewers|צופים)\s*:?\s*([\d][\d,\.]*)")


def isr_undouble(name: str) -> str:
    """basket.co.il nuorodoje pavadinimas būna du kartus („Bnei Herzliya Bnei Herzliya“)."""
    w = (name or "").split()
    n = len(w)
    return " ".join(w[: n // 2]) if n >= 2 and n % 2 == 0 and w[: n // 2] == w[n // 2:] else (name or "")


def isr_round(sess, rnd: int) -> list[dict]:
    """Vieno turo rungtynės iš results.asp (angliška versija): GameId, data, arena, šeimininkai, svečiai, ar sužaista."""
    html = get(sess, f"{ISR}/results.asp?Board=5&RoundNumber={rnd}&TeamId=0&lang=en").text
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for a in soup.select('a[href*="GameId="]'):
        m = re.search(r"GameId=(\d+)", a.get("href", ""), re.I)
        tr = a.find_parent("tr")
        if not m or tr is None or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        txt = " ".join(cells)
        dm = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", txt)
        date = f"{dm.group(3)}-{int(dm.group(2)):02d}-{int(dm.group(1)):02d}" if dm else ""
        teams, ids = [], set()
        for t in tr.select('a[href*="TeamId="]'):
            tid = re.search(r"TeamId=(\d+)", t.get("href", ""), re.I)
            name = isr_undouble(t.get_text(" ", strip=True))
            if tid and tid.group(1) not in ids and name:
                ids.add(tid.group(1))
                teams.append(name)
        # arena – stulpelis, kurio antraštė „Venue“/„Arena“/„אולם“ (numatyta – 3-ias stulpelis)
        idx = 2
        table = tr.find_parent("table")
        head = table.find("tr") if table else None
        if head is not None:
            hc = [c.get_text(" ", strip=True) for c in head.find_all(["th", "td"])]
            for i, h in enumerate(hc):
                if re.search(r"venue|arena|hall|אולם", h, re.I):
                    idx = i
                    break
        arena = cells[idx] if idx < len(cells) else ""
        if re.search(r"\d{1,2}/\d{1,2}/\d{4}|^\d{1,2}:\d{2}$", arena):
            arena = ""
        played = any(ISR_SCORE.match(c) for c in cells)
        if len(teams) < 2:
            continue
        out.append({"gid": m.group(1), "date": date, "home": teams[0], "away": teams[1],
                    "arena": arena, "played": played})
    return out


def run_isr(args) -> int:
    import random
    ctx = Ctx("Winner League", args.data_dir or "data/isr", args.season)
    for m in ctx.matches.values():          # anksčiau įrašyti dvigubi pavadinimai
        m["home"], m["away"] = isr_undouble(m.get("home", "")), isr_undouble(m.get("away", ""))
    sess = make_session(ISR + "/")
    state_p = ctx.dir / "rounds.json"
    try:
        state = json.loads(state_p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        state = {}
    now = datetime.now(timezone.utc)
    soon = (now + timedelta(days=2)).date().isoformat()
    played = []
    pages = parsed = 0
    seen_started = None          # sužaistų rungtynių skaičius jau prasidėjusiuose (šį kartą skaitytuose) turuose
    for rnd in range(1, ISR_ROUNDS + 1):
        st = state.get(str(rnd), {})
        if st.get("done"):
            continue
        try:
            age = now - datetime.fromisoformat(st.get("fetched", ""))
        except ValueError:
            age = timedelta(days=99)
        first = st.get("first", "")
        # nebaigtas turas: skaitome, jei jis jau prasidėjo / prasidės per 2 d.; tolimesni – kas 3 d. (dėl arenų)
        if st and first and first > soon and age < timedelta(days=3):
            continue
        games = isr_round(sess, rnd)
        pages, parsed = pages + 1, parsed + len(games)
        time.sleep(random.uniform(2, 4))
        if not games:
            continue
        for g in games:
            ctx.put(g["gid"], g["date"], g["home"], g["away"], None,
                    f"{ISR}/game-zone.asp?GameId={g['gid']}&lang=en", g["arena"], count_attempt=False)
            if g["played"]:
                played.append(g)
        dates = sorted(g["date"] for g in games if g["date"])
        if dates and dates[0] < today():
            seen_started = (seen_started or 0) + sum(1 for g in games if g["played"])
        state[str(rnd)] = {"fetched": now.isoformat(timespec="seconds"), "first": dates[0] if dates else "",
                           "done": all(g["played"] for g in games)}
    # anksčiau sužaistos (baigtų turų) rungtynės, kurioms dar trūksta lankomumo
    known = {g["gid"] for g in played}
    for mid, m in ctx.matches.items():
        if m.get("season") == ctx.season and mid not in known and m.get("date") and m["date"] < today() \
                and not m.get("attendance"):
            played.append({"gid": mid, "date": m["date"], "home": m["home"], "away": m["away"],
                           "arena": m.get("arena", "")})
    if pages and not parsed:
        ctx.problems.append(f"basket.co.il: {pages} tvarkaraščio puslapiuose nerasta rungtynių – svetainė pasikeitė arba blokuoja")
    ctx.listed = seen_started   # 0 – prasidėjusiuose turuose nerasta nė vienų sužaistų (svetainė pasikeitė?)
    print(f"Winner League: sužaistų rungtynių be lankomumo / naujų {len(played)}")
    n = 0
    for g in played:
        if not ctx.wants(g["gid"]) or n >= args.max_fetch:
            continue
        n += 1
        url = f"{ISR}/game-zone.asp?GameId={g['gid']}&lang=en"
        att = None
        try:
            txt = BeautifulSoup(get(sess, url).text, "html.parser").get_text(" ", strip=True)
            vm = ISR_VIEWERS.search(txt)
            att = to_int(vm.group(1)) if vm else None
        except Exception as e:  # noqa: BLE001
            print(f"  {g['gid']}: klaida {e}", file=sys.stderr)
        ctx.put(g["gid"], g["date"], g["home"], g["away"], att, url, g["arena"])
        print(f"  {g['date']} {g['home']} – {g['away']}: {att} ({g['arena']})")
        time.sleep(random.uniform(2, 4))
    state_p.parent.mkdir(parents=True, exist_ok=True)
    state_p.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    return ctx.finish()


# --------------------------------------------------------------------------- Čekija (Maxa NBL, cz.basketball)

CZ = "https://cz.basketball"
CZ_SEED_TEAM = "421"       # bet kuris NBL klubas: iš jo puslapio randami visi kiti (varžovai)
# 2026-27 NBL klubai (kad nereikėtų priklausyti nuo vieno puslapio; nauji randami ir toliau per varžovus)
CZ_TEAMS = ["421", "4", "7", "8", "9", "62", "762", "9568", "12456", "13466", "14696", "15876"]
CZ_TIMEOUT = 90            # cz.basketball kartais atsako per 20 s ir ilgiau – laukiama ilgiau nei kitur


def cz_team(sess, tid: str, start: str) -> tuple[str, list[dict]]:
    """Komandos puslapis: pavadinimas ir šio sezono NBL rungtynės (zapas id, namie?, data, varžovo id, rezultatas)."""
    soup = BeautifulSoup(get(sess, f"{CZ}/tym/{tid}", timeout=CZ_TIMEOUT).text, "html.parser")
    h1 = soup.find("h1")
    name = clean(h1.get_text(" ", strip=True)) if h1 else ""
    if not name and soup.title:
        name = clean(soup.title.get_text().split("|")[0])
    rows = []
    for tr in soup.find_all("tr"):
        tds = tr.find_all("td")
        if len(tds) < 6:
            continue
        a = tds[0].find("a", href=re.compile(r"/zapas/\d+"))
        if not a or "NBL" not in tds[1].get_text():
            continue
        d = date_from_dmy(re.sub(r"\s+", "", tds[3].get_text()))
        if d and d < start:
            continue
        opp = tds[4].find("a", href=re.compile(r"/tym/\d+"))
        rows.append({"zid": re.search(r"/zapas/(\d+)", a["href"]).group(1),
                     "home": tds[2].get_text(strip=True).lower().startswith("dom"),
                     "date": d,
                     "opp": re.search(r"/tym/(\d+)", opp["href"]).group(1) if opp else "",
                     "played": bool(re.search(r"\d+\s*:\s*\d+", tds[5].get_text()))})
    return name, rows


def run_cze(args) -> int:
    ctx = Ctx(NAMES["cze"], args.data_dir or DIRS["cze"], args.season)
    sess = make_session(CZ + "/")
    names, games, todo_t, seen, failed = {}, {}, list(CZ_TEAMS), set(), []
    while todo_t and len(seen) < 24:
        tid = todo_t.pop(0)
        if tid in seen:
            continue
        seen.add(tid)
        try:
            names[tid], rows = cz_team(sess, tid, ctx.start)
        except Exception as e:  # noqa: BLE001 – lėtas/neatsakantis puslapis: praleidžiama, kitas kartas bandys vėl
            print(f"  ! klubo puslapis /tym/{tid} neperskaitytas: {e}", file=sys.stderr)
            failed.append(tid)
            if len(failed) >= 3 and len(failed) == len(seen):   # pirmi 3 iš eilės neatsako – svetainė neveikia
                break
            continue
        for r in rows:
            if r["opp"] and r["opp"] not in seen and r["opp"] not in todo_t:
                todo_t.append(r["opp"])
            if r["home"] and r["played"]:
                games[r["zid"]] = (r["date"], tid, r["opp"])
        time.sleep(args.delay)
    ok_t = len(seen) - len(failed)
    print(f"Czech NBL: klubų {len(seen)} (neperskaityta {len(failed)}), sužaistų namų rungtynių {len(games)}")
    if ok_t < len(seen) / 2:   # perskaityta mažiau nei pusė klubų – tai jau tikra problema (rodoma puslapyje)
        raise RuntimeError(f"cz.basketball: perskaityta tik {ok_t} iš {len(seen)} klubų puslapių (svetainė neatsako)")
    # pavienis neperskaitytas klubas – be įspėjimo puslapyje: jo naujos namų rungtynės bus paimtos kitą kartą
    ctx.listed = len(games)
    for zid, (d, h, a) in sorted(games.items(), key=lambda x: x[1][0]):
        if not ctx.wants(zid):
            continue
        if not names.get(h) or not names.get(a):   # varžovo puslapis neperskaitytas – be pavadinimo nesaugoma
            continue
        url = f"{CZ}/zapas/{zid}"
        try:
            html = get(sess, url, timeout=CZ_TIMEOUT).text
        except Exception as e:  # noqa: BLE001 – praleidžiama, bandys kitą kartą (bandymas neskaičiuojamas)
            print(f"  ! {url} neperskaitytas: {e}", file=sys.stderr)
            continue
        t = re.sub(r"\s+", " ", BeautifulSoup(html, "html.parser").get_text(" "))
        if "Základní část" not in t:       # tik reguliarusis sezonas (be play-off, nadstavby)
            continue
        hall = re.search(r"\d{1,2}\.\s*\d{1,2}\.\s*\d{4}\s*-\s*\d{1,2}:\d{2}\s+(.+?)\s+Muži:", t)
        att = re.search(r"Diváci:\s*(\d[\d\s]*?)\s*(?:po zápase|před zápasem|[A-Za-zÁ-ž])", t)
        ctx.put(zid, d, names.get(h, ""), names.get(a, ""), re.sub(r"\D", "", att.group(1)) if att else None,
                url, hall.group(1) if hall else "")
        print(f"  {d} {names.get(h)} – {names.get(a)}: {att.group(1) if att else None} ({hall.group(1) if hall else ''})")
        time.sleep(args.delay)
        if ctx.tried >= args.max_fetch:
            break
    drop_fs_duplicates(ctx)
    return ctx.finish()


def drop_fs_duplicates(ctx) -> None:
    """Kol oficiali svetainė neveikė, rungtynės galėjo būti įrašytos iš Flashscore (match_id „fs-…“,
    flashscore_fill.py --add-new). Kai tos pačios rungtynės (tie patys klubai, ±1 d.) jau yra iš oficialios
    svetainės – Flashscore eilutė pašalinama, kad nebūtų dubliuota (oficialus skaičius svarbesnis)."""
    off = [m for k, m in ctx.matches.items() if not k.startswith("fs-") and m.get("date")]
    for k in [k for k in ctx.matches if k.startswith("fs-")]:
        m = ctx.matches[k]
        try:
            d0 = datetime.strptime(m.get("date", ""), "%Y-%m-%d")
        except ValueError:
            continue
        for o in off:
            if o.get("home") == m.get("home") and o.get("away") == m.get("away"):
                try:
                    if abs((datetime.strptime(o["date"], "%Y-%m-%d") - d0).days) <= 1:
                        print(f"  Flashscore eilutė {k} pakeista oficialia {o['match_id']}")
                        del ctx.matches[k]
                        break
                except ValueError:
                    pass


# --------------------------------------------------------------------------- Portugalija (Liga Betclic, fpb.pt)

FPB = "https://www.fpb.pt"
FPB_COMP = "11440"          # Liga Betclic Masculina 2026/27
PT_MONTHS = {m: i for i, m in enumerate(["JAN", "FEV", "MAR", "ABR", "MAI", "JUN", "JUL", "AGO", "SET", "OUT", "NOV", "DEZ"], 1)}


def pt_date(s: str) -> str:
    m = re.search(r"(\d{1,2})\s+([A-Z]{3})\s+(\d{4})", (s or "").upper())
    if not m or m.group(2) not in PT_MONTHS:
        return ""
    return f"{int(m.group(3)):04d}-{PT_MONTHS[m.group(2)]:02d}-{int(m.group(1)):02d}"


def fpb_listed(sess, start: str) -> list[str]:
    """Sužaistų lygos rungtynių internalID: visas sezonas per admin-ajax, jei nepavyksta – paskutinės savaitės puslapis."""
    html = ""
    try:
        r = get(sess, f"{FPB}/wp-admin/admin-ajax.php",
                params={"action": "get_results", "competicao": FPB_COMP, "period[time_option]": "fromInit",
                        "period[from_date]": start, "period[to_date]": today()})
        res = json.loads(r.text).get("result")
        html = res if isinstance(res, str) else "".join(x for x in (res or []) if isinstance(x, str))
    except Exception as e:  # noqa: BLE001
        print(f"  fpb.pt admin-ajax klaida: {e}", file=sys.stderr)
    if "internalID=" not in html:
        print("  fpb.pt: viso sezono sąrašo negauta – imamas rezultatų puslapis")
        html = get(sess, f"{FPB}/resultados/{FPB_COMP}").text
    ids = []
    for a in BeautifulSoup(html, "html.parser").select("a.game-wrapper-a"):
        m = re.search(r"internalID=(\d+)", a.get("href", ""))
        comp = a.select_one(".competition")
        if m and (comp is None or "Masculina" in comp.get_text()) and m.group(1) not in ids:
            ids.append(m.group(1))
    return ids


def run_por(args) -> int:
    ctx = Ctx(NAMES["por"], args.data_dir or DIRS["por"], args.season)
    sess = make_session(FPB + "/resultados/" + FPB_COMP)
    ids = fpb_listed(sess, ctx.start)
    print(f"LPB: sužaistų rungtynių sąraše {len(ids)}")
    ctx.listed = len(ids)
    for gid in [i for i in ids if ctx.wants(i)][: args.max_fetch]:
        url = f"{FPB}/ficha-de-jogo?internalID={gid}"
        soup = BeautifulSoup(get(sess, url).text, "html.parser")
        box = soup.select_one(".match-wrapper")
        if box is None:
            continue
        phase = box.select_one(".phase").get_text(" ", strip=True) if box.select_one(".phase") else ""
        if phase and "Regular" not in phase:
            continue
        g = lambda sel: clean(box.select_one(sel).get_text(" ", strip=True)) if box.select_one(sel) else ""  # noqa: E731
        att = re.search(r"(\d[\d\.\s]*)\s*Espectadores", g(".attendance"))
        d = pt_date(g(".date"))
        ctx.put(gid, d, g(".team.home .bigName"), g(".team.away .bigName"),
                re.sub(r"\D", "", att.group(1)) if att else None, url, g(".location"))
        print(f"  {d} {g('.team.home .bigName')} – {g('.team.away .bigName')}: {att.group(1) if att else None} ({g('.location')})")
        time.sleep(args.delay)
    return ctx.finish()


# --------------------------------------------------------------------------- Rumunija (LNBM, romania.basketball)
# Nuo 2026-12 federacijos svetainė frbaschet.ro peradresuojama į naują romania.basketball. Lygos puslapio HTML
# (Next.js) jau turi visų sezono rungtynių sąrašą (id, būsena, data, salė, etapas, komandos), o kiekvienos
# rungtynių puslapis /meciuri/<id> – žiūrovų skaičių („1.812 spectatori“). Naršyklės nereikia.

FRB = "https://www.romania.basketball"
FRB_LEAGUE_PAGE = FRB + "/campionat-masculin/liga-nationala-de-baschet-masculin"


def frb_games(html: str) -> list[dict]:
    """Rungtynių objektai iš lygos puslapio Next.js duomenų („{"id":2910802,"state":"final",…}“)."""
    txt = html.replace('\\\\"', '"').replace('\\"', '"')
    out, seen = [], set()
    for m in re.finditer(r'\{"id":(\d{6,}),"state":"(\w+)"', txt):
        gid = m.group(1)
        if gid in seen:
            continue
        chunk = txt[m.start(): m.start() + 1500]
        nxt = chunk.find('{"id":', 10)
        if nxt > 0 and '"away"' in chunk[:nxt]:
            chunk = chunk[:nxt]
        f = lambda k: (re.search(rf'"{k}":"([^"]*)"', chunk) or [None, ""])[1]  # noqa: E731
        names = re.findall(r'"(?:home|away)":\{"teamId":\d+,"name":"([^"]+)"', chunk)
        if len(names) < 2:
            continue
        seen.add(gid)
        out.append({"id": gid, "state": m.group(2), "date": f("startsAt")[:10], "venue": f("venue"),
                    "phase": f("phase"), "playoff": '"isPlayoff":true' in chunk, "home": names[0], "away": names[1]})
    return out


def frb_attendance(html: str) -> str | None:
    """„… 1.812 spectatori …“ rungtynių puslapyje (tuščia, kol neįrašyta)."""
    text = re.sub(r"<[^>]+>", " ", html)
    m = re.search(r"(\d[\d.\s]{0,7})\s*spectatori", text)
    return re.sub(r"\D", "", m.group(1)) if m else None


def run_rou(args) -> int:
    ctx = Ctx(NAMES["rou"], args.data_dir or DIRS["rou"], args.season)
    sess = make_session(FRB + "/")
    games = frb_games(get(sess, FRB_LEAGUE_PAGE).text)
    regular = [g for g in games if not g["playoff"] and not re.search(r"play|final|semi|sfert", g["phase"], re.I)
               and (not g["date"] or g["date"] >= ctx.start)]
    played = [g for g in regular if g["state"] == "final"]
    print(f"LNBM: rungtynių sąraše {len(games)}, reguliariojo sezono {len(regular)}, sužaistų {len(played)}")
    # senos frbaschet.ro rungtynės turėjo kitus ID – kai naujas sąrašas pilnas, jos pakeičiamos naujomis
    if len(regular) >= 100:
        ids = {g["id"] for g in regular}
        for k in [k for k in ctx.matches if k not in ids]:
            del ctx.matches[k]
    ctx.listed = len(played)
    for g in played:
        if not ctx.wants(g["id"]) or ctx.tried >= args.max_fetch:
            continue
        url = f"{FRB}/meciuri/{g['id']}"
        att = frb_attendance(get(sess, url).text)
        ctx.put(g["id"], g["date"], g["home"], g["away"], att, url, g["venue"])
        print(f"  {g['date']} {g['home']} – {g['away']}: {att} ({g['venue']})")
        time.sleep(args.delay)
    return ctx.finish()


# --------------------------------------------------------------------------- Kroatija (SuperSport Premijer liga, hks-cbf.hr + FIBA LiveStats)

HKS = "https://www.hks-cbf.hr"
HKS_COMP = "49925"          # SuperSport Premijer liga 2026/27 (Genius Sports)
HR_MONTHS = {"sij": 1, "vel": 2, "velj": 2, "ožu": 3, "tra": 4, "svi": 5, "lip": 6, "srp": 7, "kol": 8, "ruj": 9,
             "lis": 10, "stu": 11, "pro": 12}


def hr_date(s: str) -> str:
    m = re.search(r"(\d{1,2})\.\s*([a-zčćžšđ]+)\.?\s+(\d{4})", (s or "").lower())
    if not m or m.group(2) not in HR_MONTHS:
        return date_from_dmy(s)
    return f"{int(m.group(3)):04d}-{HR_MONTHS[m.group(2)]:02d}-{int(m.group(1)):02d}"


def livestats_att(gid: str, referer: str):
    try:
        r = get(make_session(referer), f"{LIVESTATS}/data/{gid}/data.json", expect_json=True)
        return r.json().get("attendance") if r.status_code == 200 else None
    except Exception as e:  # noqa: BLE001
        print(f"  {gid}: LiveStats klaida {e}", file=sys.stderr)
        return None


def run_hrv(args) -> int:
    ctx = Ctx(NAMES["hrv"], args.data_dir or DIRS["hrv"], args.season)
    sess = make_session(HKS + "/statistika/")
    j = get(sess, f"{HKS}/hks-statistika-podaci/{HKS_COMP}/schedule.json?lang=hr", expect_json=True).json()
    soup = BeautifulSoup(j.get("html") or "", "html.parser")
    games = []
    for w in soup.select("div.match-wrap"):
        m = re.search(r"(\d{6,})", w.get("id") or "")
        if not m or "STATUS_COMPLETE" not in (w.get("class") or []):
            continue
        g = lambda sel: clean(w.select_one(sel).get_text(" ", strip=True)) if w.select_one(sel) else ""  # noqa: E731
        games.append({"id": m.group(1), "date": hr_date(g(".match-time span")), "venue": g(".match-venue .venuename"),
                      "home": g(".home-team .team-name-full"), "away": g(".away-team .team-name-full")})
    print(f"Premijer liga: sužaistų rungtynių {len(games)}")
    ctx.listed = len(games)
    for g in [g for g in games if (not g["date"] or g["date"] >= ctx.start) and ctx.wants(g["id"])][: args.max_fetch]:
        att = livestats_att(g["id"], HKS + "/")
        url = f"{HKS}/statistika/?WHurl=%2Fcompetition%2F{HKS_COMP}%2Fmatch%2F{g['id']}%2Fsummary%3F"
        ctx.put(g["id"], g["date"], g["home"], g["away"], att, url, g["venue"])
        print(f"  {g['date']} {g['home']} – {g['away']}: {att} ({g['venue']})")
        time.sleep(args.delay)
    return ctx.finish()


# --------------------------------------------------------------------------- Slovakija (Tipos SBL, sbl.slovakbasket.sk + FIBA LiveStats)

SBL = "https://sbl.slovakbasket.sk"
SBL_COMP = "11641"          # TIPOS SBL 2026/27 – základná časť


def run_svk(args) -> int:
    ctx = Ctx(NAMES["svk"], args.data_dir or DIRS["svk"], args.season)
    sess = make_session(SBL + "/")
    y, mth = int(ctx.start[:4]), int(ctx.start[5:7])
    end = today()[:7]
    games, seen = [], set()
    while f"{y:04d}-{mth:02d}" <= end:
        url = (f"{SBL}/sk/stats/match-list/{SBL_COMP}/tipos-slovenska-basketbalova-liga?month={y:04d}-{mth:02d}"
               "&listtype=grid&tournamentpartid=0&competitorid=0")
        soup = BeautifulSoup(get(sess, url).text, "html.parser")
        for blk in soup.select(".match-ticket-inner"):
            hdr = blk.select_one(".match-ticket-header")
            a = blk.find("a", href=re.compile(r"/match/\d+/"))
            if not hdr or not a:
                continue
            mid = re.search(r"/match/(\d+)/", a["href"]).group(1)
            sc = blk.select_one(".match-content-small span")
            if mid in seen or not sc or not re.search(r"\d+\s*:\s*\d+", sc.get_text()):
                continue
            seen.add(mid)
            ls = blk.find("a", href=re.compile(r"webcast/[A-Z]+/\d+"))
            sp = hdr.find("span")
            venue = clean(sp.get_text(" ", strip=True)) if sp else ""
            title = clean(blk.select_one(".titles").get_text(" ", strip=True)) if blk.select_one(".titles") else ""
            home, _, away = title.partition(" - ")
            if venue.lower().startswith("kontum"):      # „Kontumácia…“ – rezultatas pakeistas, arena neparodoma
                venue = ""
            games.append({"id": mid, "date": date_from_dmy(hdr.get_text(" ")), "venue": venue.rsplit(",", 1)[0].strip(),
                          "home": home, "away": away,
                          "fid": re.search(r"webcast/[A-Z]+/(\d+)", ls["href"]).group(1) if ls else ""})
        mth += 1
        if mth > 12:
            y, mth = y + 1, 1
        time.sleep(args.delay)
    print(f"SBL: sužaistų rungtynių {len(games)}")
    ctx.listed = len(games)
    for g in [g for g in games if ctx.wants(g["id"])][: args.max_fetch]:
        att = livestats_att(g["fid"], SBL + "/") if g["fid"] else None
        url = f"{SBL}/sk/stats/matches/{SBL_COMP}/tipos-slovenska-basketbalova-liga/match/{g['id']}/overview"
        ctx.put(g["id"], g["date"], g["home"], g["away"], att, url, g["venue"])
        print(f"  {g['date']} {g['home']} – {g['away']}: {att} ({g['venue']})")
        time.sleep(args.delay)
    return ctx.finish()


# --------------------------------------------------------------------------- Serbija (KLS, kss-live.com – lankomumas; arena – iš Flashscore)

KSS = "https://kss-live.com/s2627/ukkls"


def _kls_rows(html: str, with_date: bool) -> list[dict]:
    out = []
    for tr in BeautifulSoup(html, "html.parser").find_all("tr"):
        teams = tr.find_all("a", href=re.compile(r"/tim/\?id=\d+"))
        if len(teams) < 2:
            continue
        ids = [re.search(r"id=(\d+)", t["href"]).group(1) for t in teams[:2]]
        txt = re.sub(r"\s+", " ", tr.get_text(" "))
        row = {"h": ids[0], "a": ids[1], "home": clean(teams[0].get_text()), "away": clean(teams[1].get_text())}
        if with_date:
            row["date"] = date_from_dmy(txt)
        else:
            u = tr.find("a", href=re.compile(r"utakmica/\?id=\d+"))
            sc = re.search(r"(\d{1,3})\s*:\s*(\d{1,3})", txt)
            if not u or not sc:
                continue
            row["id"] = re.search(r"utakmica/\?id=(\d+)", u["href"]).group(1)
        out.append(row)
    return out


def run_kls(args) -> int:
    ctx = Ctx(NAMES["kls"], args.data_dir or DIRS["kls"], args.season)
    sess = make_session("https://kls.rs/")
    played = _kls_rows(get(sess, f"{KSS}/rezultati.php").text, False)
    cal = {(r["h"], r["a"]): r["date"] for r in _kls_rows(get(sess, f"{KSS}/kalendar.php").text, True)}
    print(f"KLS: sužaistų rungtynių {len(played)}")
    ctx.listed = len(played)
    for g in [g for g in played if ctx.wants(g["id"])][: args.max_fetch]:
        t = re.sub(r"\s+", " ", BeautifulSoup(get(sess, f"{KSS}/box.php?id={g['id']}").text, "html.parser").get_text(" "))
        att = re.search(r"Gledalaca:\s*(\d[\d\.]*)", t)
        d = cal.get((g["h"], g["a"]), "")
        ctx.put(g["id"], d, g["home"].title(), g["away"].title(), re.sub(r"\D", "", att.group(1)) if att else None,
                f"https://kls.rs/utakmica/?id={g['id']}", "")
        print(f"  {d} {g['home']} – {g['away']}: {att.group(1) if att else None}")
        time.sleep(args.delay)
    return ctx.finish()


# --------------------------------------------------------------------------- Japonija (B.League Premier, bleague.jp)

BLG = "https://www.bleague.jp"
BLG_GAME_JSON = re.compile(r'\{[^{}]*"ScheduleKey"[^{}]*"Attendance"[^{}]*\}')


def jp_name(s: str) -> str:
    """„SENDAI 89ERS“ -> „Sendai 89ers“, „SAN-EN NEOPHOENIX“ -> „San-En Neophoenix“."""
    fix = lambda w: w.lower() if w[:1].isdigit() else w.capitalize()  # noqa: E731
    return " ".join("-".join(fix(p) for p in w.split("-")) for w in (s or "").split())


def run_jpn(args) -> int:
    ctx = Ctx(NAMES["jpn"], args.data_dir or DIRS["jpn"], args.season)
    sess = make_session(BLG + "/schedule/")
    yr = season_year(args.season)
    soup = BeautifulSoup(get(sess, f"{BLG}/schedule/?year={yr}&event=2").text, "html.parser")
    sel = soup.find("select", attrs={"name": "club"})
    clubs = [o.get("value") for o in (sel.find_all("option") if sel else []) if (o.get("value") or "").isdigit()]
    keys = []
    for c in clubs:
        h = get(sess, f"{BLG}/schedule/?year={yr}&event=2&club={c}&ha=1&mon=all&fb=2").text
        for k in re.findall(r'class="list-item" id="(\d+)"', h) or re.findall(r"ScheduleKey=(\d+)", h):
            if k not in keys:
                keys.append(k)
        time.sleep(args.delay)
    print(f"B.Premier: klubų {len(clubs)}, sužaistų namų rungtynių {len(keys)}")
    ctx.listed = len(keys)
    for k in [k for k in keys if ctx.wants(k)][: args.max_fetch]:
        url = f"{BLG}/game_detail/?ScheduleKey={k}&tab=1"
        m = BLG_GAME_JSON.search(get(sess, url).text)
        if not m:
            continue
        try:
            j = json.loads(m.group(0))
        except ValueError:
            continue
        if not j.get("GameEndedFlg") or "LEAGUE GAME" not in (j.get("ConventionNameE") or "").upper():
            continue
        d = datetime.fromtimestamp(int(j["GameDateTime"]), tz=timezone(timedelta(hours=9))).date().isoformat() \
            if str(j.get("GameDateTime") or "").isdigit() else ""
        home, away = jp_name(j.get("HomeTeamNameE")), jp_name(j.get("AwayTeamNameE"))
        venue = jp_name(j.get("StadiumNameE")) or j.get("StadiumNameJ") or ""
        ctx.put(k, d, home, away, j.get("Attendance"), url, venue)
        print(f"  {d} {home} – {away}: {j.get('Attendance')} ({venue})")
        time.sleep(args.delay)
    return ctx.finish()


# --------------------------------------------------------------------------- Švedija ir Danija (Sportality + FIBA LiveStats)

SPORTALITY = {
    # lyga: (svetainė, seasonUuid, seriesUuid, gameTypeUuid – reguliarusis sezonas)
    "swe": ("https://www.sblherr.se", "dgdk3vuh01", "qZn-4Xda9zkK3", "qZn-4XtW2vrrT"),
    "den": ("https://www.basketligaen.dk", "fg7gxxmm0w", "m1ay3mpa4t", "aprlbjgxlp"),
}
LIVESTATS = "https://fibalivestats.dcd.shared.geniussports.com"


def _sp_name(t: dict) -> str:
    n = (t or {}).get("names") or {}
    return n.get("full") or n.get("long") or n.get("short") or ""


def run_sportality(key: str, args) -> int:
    site, season, series, gtype = SPORTALITY[key]
    ctx = Ctx(NAMES[key], args.data_dir or DIRS[key], args.season)
    sess = make_session(site + "/")
    url = (f"{site}/api/sports-v2/game-schedule?seasonUuid={season}&seriesUuid={series}"
           f"&gameTypeUuid={gtype}&gamePlace=all&played=all")
    games = get(sess, url, expect_json=True).json().get("gameInfo") or []
    played = [g for g in games if str(g.get("state") or "").replace("_", "-") == "post-game"]
    print(f"{NAMES[key]}: rungtynių sąraše {len(games)}, sužaistų {len(played)}")
    ctx.listed = len(played)
    for g in [g for g in played if ctx.wants(g["uuid"])][: args.max_fetch]:
        d = (g.get("startDateTime") or "")[:10] or date_from_iso(g.get("rawStartDateTime") or "")
        home, away = _sp_name(g.get("homeTeamInfo")), _sp_name(g.get("awayTeamInfo"))
        arena = ((g.get("venueInfo") or {}).get("name") or "").strip()
        att, src = None, f"{site}/api/sports-v2/game-info/{g['uuid']}"
        try:
            gi = (get(sess, f"{site}/api/sports-v2/game-info/{g['uuid']}", expect_json=True).json() or {}).get("gameInfo") or {}
            arena = arena or (gi.get("arenaName") or "").strip()
            ext = gi.get("extId")
            if ext:
                src = f"{LIVESTATS}/data/{ext}/data.json"
                dj = get(make_session(site + "/"), src, expect_json=True)
                if dj.status_code == 200:
                    att = dj.json().get("attendance")
        except Exception as e:  # noqa: BLE001
            print(f"  {g['uuid']}: klaida {e}", file=sys.stderr)
        ctx.put(g["uuid"], d, home, away, att, src, arena)
        print(f"  {d} {home} – {away}: {att} ({arena})")
        time.sleep(args.delay)
    return ctx.finish()


def run_swe(args) -> int:
    return run_sportality("swe", args)


def run_den(args) -> int:
    return run_sportality("den", args)



# --------------------------------------------------------------------------- VTB (api.vtb-league.com – tas pats duomenų srautas, kurį rodo vtb-league.com)

VTB_API = "https://api.vtb-league.com/v2/leagues/vtb/seasons/{yr}/matches?limit=500"


def run_vtb(args) -> int:
    ctx = Ctx(NAMES["vtb"], args.data_dir or DIRS["vtb"], args.season)
    sess = make_session("https://vtb-league.com/")
    yr = season_year(args.season) + 1          # VTB sezonas pavadintas pabaigos metais (2026-27 -> 2027)
    data = get(sess, VTB_API.format(yr=yr), expect_json=True).json().get("data") or []
    played = [m for m in data if str(m.get("matchStatus") or "").upper() == "COMPLETE"
              and str(m.get("matchType") or "").upper() == "REGULAR"]       # tik reguliarusis sezonas
    print(f"VTB: rungtynių sąraše {len(data)}, sužaistų reguliariojo sezono {len(played)}")
    ctx.listed = len(played)
    for m in played:
        mid = str(m.get("matchId"))
        if not ctx.wants(mid):
            continue
        comp = m.get("competitors") or []
        home = next((c for c in comp if c.get("isHomeCompetitor")), {})
        away = next((c for c in comp if not c.get("isHomeCompetitor")), {})
        name = lambda c: ((c.get("teamName") or {}).get("en") or (c.get("teamName") or {}).get("ru") or "")  # noqa: E731
        venue = (m.get("venue") or {}).get("venueName") or {}
        arena = venue.get("en") or venue.get("ru") or ""
        d = date_from_iso(m.get("matchTime") or m.get("matchTimeMSK") or "")
        url = VTB_API.format(yr=yr)
        ctx.put(mid, d, name(home), name(away), m.get("attendance"), url, arena)
        print(f"  {d} {name(home)} – {name(away)}: {m.get('attendance')} ({arena})")
    return ctx.finish()


# --------------------------------------------------------------------------- Slovėnija (Liga OTP banka, api.kzs.si – KZS svetainės duomenys)

KZS_API = "https://api.kzs.si/api/v1/public/matches/?competitionId={cid}&from={a}T00:00:00Z&to={b}T23:59:59Z"
KZS_COMPETITION = {"2026-27": 608, "2025-26": 579, "2024-25": 524, "2023-24": 478}
# etapai, kurie nėra reguliarusis sezonas (atkrintamosios, finalai)
KZS_NOT_REGULAR = re.compile(r"kon[čc]nic|play|final|polfin|[čc]etrtfin|kvalif", re.I)


def run_slo(args) -> int:
    ctx = Ctx(NAMES["slo"], args.data_dir or DIRS["slo"], args.season)
    cid = int(args.season_id or KZS_COMPETITION.get(args.season) or 0)
    if not cid:
        ctx.problems.append(f"nežinomas KZS varžybų ID sezonui {args.season} (pridėkite į KZS_COMPETITION)")
        return ctx.finish()
    sess = make_session("https://www.kzs.si/")
    a, b = ctx.start, min(today(), f"{season_year(args.season) + 1}-07-31")
    items = (get(sess, KZS_API.format(cid=cid, a=a, b=b), expect_json=True).json().get("data") or {}).get("items") or []
    played = []
    for m in items:
        phases = " ".join(c.get("competitionPhaseName") or "" for c in (m.get("competitions") or [])
                          if c.get("competitionId") == cid)
        if str(m.get("status") or "").upper() == "FINISHED" and not KZS_NOT_REGULAR.search(phases):
            played.append(m)
    print(f"Liga OTP banka: rungtynių {len(items)}, sužaistų reguliariojo sezono {len(played)}")
    ctx.listed = len(played)
    for m in played:
        mid = str(m.get("id"))
        if not ctx.wants(mid):
            continue
        d = date_from_iso(m.get("dateTime") or "")
        home, away = m.get("firstTeamName") or "", m.get("secondTeamName") or ""
        arena = m.get("sportHallName") or ""
        url = KZS_API.format(cid=cid, a=a, b=b)
        ctx.put(mid, d, home, away, m.get("attendance"), url, arena)
        print(f"  {d} {home} – {away}: {m.get('attendance')} ({arena})")
    return ctx.finish()


# --------------------------------------------------------------------------- Norvegija (BLNO, NIF terminlister – tie patys duomenys kaip basket.no)

NIF_API = "https://sf14-terminlister-prod-app.azurewebsites.net/ta/TournamentMatches/?tournamentId={tid}"
NIF_TOURNAMENT = {"2026-27": 449378}       # BLNO menn, seriespill (reguliarusis sezonas)


def run_nor(args) -> int:
    ctx = Ctx(NAMES["nor"], args.data_dir or DIRS["nor"], args.season)
    tid = int(args.season_id or NIF_TOURNAMENT.get(args.season) or 0)
    if not tid:
        ctx.problems.append(f"nežinomas NIF turnyro ID sezonui {args.season} (pridėkite į NIF_TOURNAMENT)")
        return ctx.finish()
    sess = make_session("https://www.basket.no/")
    j = get(sess, NIF_API.format(tid=tid), expect_json=True).json()
    rows = j if isinstance(j, list) else (j.get("matches") or j.get("tournamentMatches") or
                                         next((v for v in j.values() if isinstance(v, list)), []))
    played = [m for m in rows if (m.get("matchResult") or {}) and (m.get("matchDate") or "")[:10] <= today()
              and not m.get("nonPlayReason")]
    print(f"BLNO: rungtynių {len(rows)}, sužaistų {len(played)}")
    ctx.listed = len(played)
    for m in played:
        mid = str(m.get("matchId"))
        if not ctx.wants(mid):
            continue
        d = (m.get("actualMatchDate") or "")[:10]
        if not d or d.startswith("0001"):                  # „0001-01-01“ = faktinė data neįrašyta
            d = (m.get("matchDate") or "")[:10]
        home = m.get("hometeamOverriddenName") or m.get("hometeamOrgName") or m.get("hometeam") or ""
        away = m.get("awayteamOverriddenName") or m.get("awayteamOrgName") or m.get("awayteam") or ""
        arena = m.get("activityAreaName") or ""
        url = NIF_API.format(tid=tid)
        ctx.put(mid, d, home, away, m.get("spectators"), url, arena)
        print(f"  {d} {home} – {away}: {m.get('spectators')} ({arena})")
    return ctx.finish()


# --------------------------------------------------------------------------- Islandija (Bónus deild karla, kki.is – puslapiai piešiami naršyklėje)

KKI = "https://kki.is/motamal/leikir-og-urslit/motayfirlit"
KKI_SEASON = {"2026-27": ("190", "132568")}     # (league_id, season_id)
KKI_ROUNDS = 22                                  # 12 komandų, du ratai


def kki_game(text: str) -> dict | None:
    """Rungtynių puslapio tekstas: „Leikur: Njarðvík 79 - 103 Stjarnan … 07-11-2026 19:15 … Leikvöllur: … Áhorfendur: 500“."""
    hm = re.search(r"Leikur:\s*(.+?)\s+(\d{1,3})\s*-\s*(\d{1,3})\s+(.+?)\s*\n", text)
    if not hm:
        return None
    dm = re.search(r"\b(\d{2})-(\d{2})-(\d{4})\b", text)
    vm = re.search(r"Leikv[öo]llur:\s*([^\n]+)", text)
    am = re.search(r"[ÁA]horfendur:\s*([\d.\s]+)", text)
    return {"home": clean(hm.group(1)), "away": clean(hm.group(4)),
            "date": f"{dm.group(3)}-{dm.group(2)}-{dm.group(1)}" if dm else "",
            "venue": clean(vm.group(1)) if vm else "", "att": re.sub(r"\D", "", am.group(1)) if am else None}


def run_isl(args) -> int:
    from playwright.sync_api import sync_playwright
    ctx = Ctx(NAMES["isl"], args.data_dir or DIRS["isl"], args.season)
    lid, sid = KKI_SEASON.get(args.season, (None, None))
    if not lid:
        ctx.problems.append(f"nežinomas kki.is sezono ID sezonui {args.season} (pridėkite į KKI_SEASON)")
        return ctx.finish()
    gids: list[str] = []
    with sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(user_agent=UA)
        # „networkidle“ kki.is puslapyje nesulaukiama (reklamos / valdikliai) – laukiama, kol atsiras rungtynių sąrašas
        pg.goto(f"{KKI}/Leikir?league_id={lid}&season_id={sid}", wait_until="domcontentloaded", timeout=90000)
        pg.wait_for_selector('[id$="-303-filter-game-day"]', timeout=60000)
        pg.wait_for_timeout(1500)
        # „Úrslit“ (sužaistos rungtynės) – valdiklio skirtukas, ne meniu nuoroda tuo pačiu pavadinimu
        pg.locator("xpath=//*[not(self::a)][normalize-space(text())='Úrslit']").first.click(timeout=45000)
        pg.wait_for_timeout(2500)
        sel = '[id$="-303-filter-game-day"]'
        for day in range(1, KKI_ROUNDS + 1):
            try:
                pg.select_option(sel, str(day), timeout=30000)
                pg.wait_for_timeout(2000)
            except Exception as e:  # noqa: BLE001
                print(f"  turas {day}: klaida {e}", file=sys.stderr)
                continue
            for g in re.findall(r"schedule-line-container-(\d+)", pg.content()):
                if g not in gids:
                    gids.append(g)
        print(f"Bónus deild: sužaistų rungtynių sąraše {len(gids)}")
        ctx.listed = len(gids)
        for gid in [g for g in gids if ctx.wants(g)][: args.max_fetch]:
            url = f"{KKI}/Leikur?league_id={lid}&season_id={sid}&game_id={gid}"
            g, body = None, ""
            try:
                pg.goto(url, wait_until="domcontentloaded", timeout=90000)
                for _ in range(10):                 # valdiklis rungtynių kortelę piešia po puslapio įkėlimo
                    pg.wait_for_timeout(1500)
                    body = pg.evaluate("() => document.body.innerText || ''")
                    g = kki_game(body)
                    if g and re.search(r"[ÁA]horfendur|Leikv", body):
                        break
            except Exception as e:  # noqa: BLE001
                print(f"  {gid}: klaida {e}", file=sys.stderr)
                continue
            if not g:
                print(f"  {gid}: rungtynių kortelė nerasta ({re.sub(chr(10), ' ', body)[:200]!r})", file=sys.stderr)
                continue
            ctx.put(gid, g["date"], g["home"], g["away"], g["att"], url, g["venue"])
            print(f"  {g['date']} {g['home']} – {g['away']}: {g['att']} ({g['venue']})")
            time.sleep(args.delay)
        br.close()
    return ctx.finish()

# --------------------------------------------------------------------------- paleidimas

# --------------------------------------------------------------------------- Pietų Korėja (KBL, kbl.or.kr)
# Lankomumas: kbl.or.kr „관중현황 → 팀 관중현황“ duomenys (kbl-api.sports2i.com) – kiekvienos komandos namų
# rungtynės: gameNo, data (MM.DD), arena, enterCrowd. Varžovų ten nėra – jie imami iš kbl.or.kr tvarkaraščio
# (Playwright, mėnuo po mėnesio; rungtynių raktas S{sezonas}G01N{gameNo}, pirmoji komanda – šeimininkai).
# Klubų ir arenų pavadinimai – kaip lapuose „Clubs“ / „Arenas“ (korėjietiški pavadinimai norm() virsta tuščiais).
KBL_API = "https://kbl-api.sports2i.com/api/v1"
KBL_SCHEDULE = "https://www.kbl.or.kr/match/schedule"
KBL_TEAMS = {"55": "Seoul SK Knights", "16": "Wonju DB Promy", "10": "Ulsan Hyundai Mobis Phoebus",
             "35": "Seoul Samsung Thunders", "66": "Goyang Sono Skygunners", "50": "Changwon LG Sakers",
             "70": "Anyang Jung Kwan Jang Red Boosters", "60": "Busan KCC Egis", "06": "Suwon KT Sonicboom",
             "64": "Daegu KOGAS Pegasus"}
KBL_ARENAS = {"잠실학생": "Jamsil Students' Gymnasium", "잠실학생체육관": "Jamsil Students' Gymnasium",
              "원주DB프로미아레나": "Wonju DB Promy Arena", "원주종합": "Wonju DB Promy Arena",
              "울산동천": "Dongchun Gymnasium", "동천체육관": "Dongchun Gymnasium",
              "고양소노아레나": "Goyang Sono Arena", "고양 소노 아레나": "Goyang Sono Arena",
              "창원체육관": "Changwon Gymnasium", "안양 정관장 아레나": "Anyang Jung Kwan Jang Arena",
              "부산사직": "Sajik Arena", "사직실내체육관": "Sajik Arena",
              "수원 KT 소닉붐 아레나": "Suwon KT Sonicboom Arena", "수원 KT 아레나": "Suwon KT Sonicboom Arena",
              "대구": "Daegu Gymnasium", "대구체육관": "Daegu Gymnasium", "잠실실내": "Jamsil Arena"}


def kbl_season_code(season: str) -> int:
    return 49 + 2 * (season_year(season) - 2026)        # 2026-27 = 49, 2025-26 = 47, …


def kbl_schedule(season: str, months: list[tuple[int, int]]) -> dict[str, tuple[str, str]]:
    """{gameNo: (šeimininkų trumpas pavadinimas, svečių)} iš kbl.or.kr tvarkaraščio (tik 정규시즌)."""
    from playwright.sync_api import sync_playwright
    code, out = kbl_season_code(season), {}
    with sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(user_agent=UA)
        pg.goto(KBL_SCHEDULE, wait_until="domcontentloaded", timeout=90000)
        pg.wait_for_selector(".game-schedule-list", timeout=60000)
        pg.wait_for_timeout(1500)
        shown = pg.inner_text("ul.date")
        for y, m in sorted(months, reverse=True):          # nuo dabartinio mėnesio atgal
            for _ in range(24):
                cur = re.search(r"(\d{4})\.\s*(\d{1,2})", shown)
                if not cur or (int(cur.group(1)), int(cur.group(2))) <= (y, m):
                    break
                pg.click('button[title="이전으로"]')
                pg.wait_for_timeout(2500)
                shown = pg.inner_text("ul.date")
            cur = re.search(r"(\d{4})\.\s*(\d{1,2})", shown)
            if not cur or (int(cur.group(1)), int(cur.group(2))) != (y, m):
                continue
            rows = pg.eval_on_selector_all(".game-schedule-list > ul > li", """els => els.map(li => [
                (li.querySelector('.label')||{}).textContent || '',
                (li.querySelector('[data-key]')||{dataset:{}}).dataset.key || '',
                [...li.querySelectorAll('.versus > li')].map(x => ((x.querySelector('div p')||{}).textContent||'').trim())])""")
            for label, key, teams in rows:
                mm = re.fullmatch(rf"S{code}G01N(\d+)", key or "")
                if mm and "정규" in label and len(teams) == 2:
                    out[mm.group(1)] = (teams[0], teams[1])
        br.close()
    return out


def run_kbl(args) -> int:
    ctx = Ctx(NAMES["kbl"], args.data_dir or DIRS["kbl"], args.season)
    code = int(args.season_id or kbl_season_code(args.season))
    sname = f"{season_year(args.season)}-{season_year(args.season) + 1}"     # „2026-2027“
    sess = make_session("https://www.kbl.or.kr/")
    sess.headers["Origin"] = "https://www.kbl.or.kr"
    teams = get(sess, f"{KBL_API}/Common/team?seasonCodeList={code}&gameCodeList=01,03,04&startsDs=&endDs=",
                expect_json=True).json().get("teamList") or []
    short = {}                                            # „SK“, „현대모비스“ … -> lapo pavadinimas
    for t in teams:
        tc = str(t.get("teamCode") or "")
        if tc == "00":
            continue
        name = KBL_TEAMS.get(tc) or str(t.get("teamName3") or "").title()
        if tc not in KBL_TEAMS:
            ctx.notes.append(f"naujas KBL klubas {t.get('teamName3')} (kodas {tc}) – pridėkite į KBL_TEAMS")
        short[str(t.get("teamName1") or "").split(" ", 1)[-1]] = name
        short[str(t.get("teamName4") or "")] = name
    games = []
    for t in teams:
        tc = str(t.get("teamCode") or "")
        if tc == "00":
            continue
        r = get(sess, f"{KBL_API}/Attendance/crowd-team/{code}?teamCode={tc}&gameCode=01&roundNo=&pageNo=1&listCn=200",
                expect_json=True).json()
        for x in r.get("crowdTeam") or []:
            if str(x.get("seasonName")) == sname:
                games.append((tc, x))
        time.sleep(0.5)
    ctx.listed = len(games)
    y0 = season_year(args.season)
    def gdate(md: str) -> str:
        mth, day = (int(v) for v in md.split("."))
        return f"{y0 if mth >= 7 else y0 + 1:04d}-{mth:02d}-{day:02d}"
    todo = [(tc, x) for tc, x in games
            if ctx.wants(f"S{code}G01N{x['gameNo']}") or not ctx.matches.get(f"S{code}G01N{x['gameNo']}", {}).get("away")]
    print(f"KBL: sezonas {code} ({sname}), namų rungtynių su lankomumu sąraše {len(games)}, naujų/tikrinamų {len(todo)}")
    opp: dict[str, tuple[str, str]] = {}
    if todo:
        months = sorted({tuple(int(v) for v in gdate(x["gameDate"])[:7].split("-")) for _, x in todo})
        try:
            opp = kbl_schedule(args.season, months)
            print(f"  tvarkaraštis: {len(opp)} reguliariojo sezono rungtynių ({len(months)} mėn.)")
        except Exception as e:  # noqa: BLE001
            ctx.notes.append(f"kbl.or.kr tvarkaraštis nenuskaitytas ({type(e).__name__}) – varžovai bus įrašyti vėliau")
    for tc, x in todo:
        no = str(x["gameNo"])
        mid = f"S{code}G01N{no}"
        home = KBL_TEAMS.get(tc) or str(x.get("teamName3") or "").title()
        h, a = opp.get(no, ("", ""))
        away = short.get(a, "")
        if h and short.get(h) and short.get(h) != home:
            ctx.notes.append(f"KBL {mid}: tvarkaraštyje šeimininkai {h}, lankomumo sąraše {home}")
        hall = str(x.get("stadiumCode") or "").strip()
        arena = KBL_ARENAS.get(hall) or str(x.get("stadiumName3") or "").strip().title()
        d = gdate(str(x["gameDate"]))
        url = f"https://www.kbl.or.kr/match/record/{mid}/{d.replace('-', '')}"
        ctx.put(mid, d, home, away, x.get("enterCrowd"), url, arena)
        print(f"  {d} G{no} {home} – {away or '?'}: {x.get('enterCrowd')} ({arena})")
    return ctx.finish()


DIRS = {"aus": "data/nbl", "fin": "data/fin", "lvee": "data/lvee", "bbl": "data/bbl",
        "aba": "data/aba", "ita": "data/ita", "pol": "data/pol", "gre": "data/gre", "isr": "data/isr",
        "cze": "data/cze", "por": "data/por", "swe": "data/swe", "den": "data/den", "rou": "data/rou",
        "hrv": "data/hrv", "svk": "data/svk", "kls": "data/kls", "jpn": "data/jpn",
        "vtb": "data/vtb", "slo": "data/slo", "nor": "data/nor", "isl": "data/isl", "aut": "data/aut", "kbl": "data/kbl"}
NAMES = {"aus": "NBL", "fin": "Korisliiga", "lvee": "LEBL", "bbl": "BBL",
         "aba": "ABA", "ita": "LBA", "pol": "PLK", "gre": "GBL", "isr": "Winner League",
         "cze": "Czech NBL", "por": "LPB", "swe": "Basketligan", "den": "Basketligaen", "rou": "LNBM",
         "hrv": "Premijer liga", "svk": "SBL", "kls": "KLS", "jpn": "B.Premier",
         "vtb": "VTB", "slo": "Liga OTP banka", "nor": "BLNO", "isl": "Bonus deild", "aut": "Superliga", "kbl": "KBL"}
SOURCES = {"NBL": "nbl.com.au", "Korisliiga": "basket.fi (Sportradar)", "LEBL": "estlatbl.com + FIBA LiveStats",
           "BBL": "easycredit-bbl.de", "ABA": "aba-liga.com", "LBA": "legabasket.it",
           "PLK": "plk.pl + Flashscore", "GBL": "esake.gr + Flashscore", "Winner League": "basket.co.il",
           "Czech NBL": "cz.basketball", "LPB": "fpb.pt", "Basketligan": "sblherr.se + FIBA LiveStats",
           "Basketligaen": "basketligaen.dk + FIBA LiveStats", "LNBM": "romania.basketball",
           "Premijer liga": "hks-cbf.hr + FIBA LiveStats", "SBL": "sbl.slovakbasket.sk + FIBA LiveStats",
           "KLS": "kls.rs (kss-live.com) + Flashscore", "B.Premier": "bleague.jp",
           "VTB": "vtb-league.com", "Liga OTP banka": "kzs.si", "BLNO": "basket.no (NIF)", "Bonus deild": "kki.is", "Superliga": "basketballaustria.at (Sportradar)", "KBL": "kbl.or.kr"}

LEAGUES = {
    "aus": run_aus, "fin": run_fin, "lvee": run_lvee, "bbl": run_bbl,
    "aba": run_aba, "ita": run_ita, "pol": run_pol, "gre": run_gre, "isr": run_isr,
    "cze": run_cze, "por": run_por, "swe": run_swe, "den": run_den, "rou": run_rou,
    "hrv": run_hrv, "svk": run_svk, "kls": run_kls, "jpn": run_jpn,
    "vtb": run_vtb, "slo": run_slo, "nor": run_nor, "isl": run_isl, "aut": run_aut, "kbl": run_kbl,
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--league", required=True, help="aus, fin, lvee, bbl, aba, ita, pol, gre, isr, cze, por, swe, den, rou, hrv, svk, kls, jpn, vtb, slo, nor, isl, aut, kbl arba all")
    ap.add_argument("--season", default="2026-27")
    ap.add_argument("--data-dir", default=None, help="pakeisti numatytąjį aplanką")
    ap.add_argument("--season-id", default=None, help="lygos sezono ID (jei automatiškai nerandamas)")
    ap.add_argument("--max-fetch", type=int, default=150)
    ap.add_argument("--delay", type=float, default=0.4)
    ap.add_argument("--recompute-only", action="store_true")
    ap.add_argument("--recheck-days", type=int, default=None,
                    help="vienkartinis patikrinimas: iki kiek dienų po rungtynių dar bandyti gauti trūkstamą lankomumą "
                         "(pvz. 365); be parametro – kaip įprasta")
    args = ap.parse_args()
    OVERRIDE["recheck_days"] = args.recheck_days

    keys = list(LEAGUES) if args.league == "all" else [args.league]
    rc = 0
    for k in keys:
        if k not in LEAGUES:
            print(f"Nežinoma lyga: {k}", file=sys.stderr)
            return 2
        print(f"=== {k} · {args.season}")
        try:
            if args.recompute_only:
                c = Ctx(NAMES[k], args.data_dir or DIRS[k], args.season)
                save_matches(c.path, c.matches)
                rows, unresolved = compute_averages(c.matches, c.season, c.league)
                write_outputs(c.dir, rows, unresolved, c.season, c.league)
                continue
            BLOCK["hits"], BLOCK["last"] = 0, ""
            STATUS["written"] = False
            r = LEAGUES[k](args)
            if r and not STATUS["written"]:
                write_status(args.data_dir or DIRS[k], NAMES[k], SOURCES[NAMES[k]], False,
                             "nepavyko nuskaityti lygos svetainės" + (f" ({BLOCK['last']})" if BLOCK["last"] else "")
                             + " – žr. GitHub Actions žurnalą")
            rc = max(rc, r)
        except Exception as e:  # noqa: BLE001
            print(f"{k}: KLAIDA {e}", file=sys.stderr)
            if not args.recompute_only:
                msg = re.sub(r"https?://\S+?:\s*", "", str(e))
                if re.search(r"ConnectionPool|Max retries|timed out|Timeout|Connection (reset|refused|aborted)", msg):
                    msg = "svetainė nepasiekiama arba neatsako"
                msg = msg[:200]
                err = (f"svetainė atsisakė duoti duomenis ({BLOCK['last']}) – greičiausiai blokuoja skaitymą"
                       if BLOCK["hits"] else f"klaida skaitant svetainę: {msg}")
                write_status(args.data_dir or DIRS[k], NAMES[k], SOURCES[NAMES[k]], False, err)
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
