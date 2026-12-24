"""
Rinkiklio būsena – data/<aplankas>/run_status.json. Puslapis pagal jį rodo įspėjimą,
jei paskutinis nuskaitymas nepavyko (pvz. svetainė ėmė blokuoti) arba duomenys seniai neatnaujinti.

  ok                   – ar paskutinis paleidimas pavyko
  error                – kas negerai (jei ok = false)
  notes                – švelnesni įspėjimai (pvz. patikrinta rungtynių, bet lankomumo nerasta)
  last_ok              – kada paskutinį kartą pavyko (atnaujinama ne dažniau kaip kas 12 val.,
                         kad nebūtų commit'o po kiekvieno paleidimo)
  last_new_attendance  – kada paskutinį kartą rasta naujo lankomumo
  failing_since        – (tik kai ok = false) kada prasidėjo nepertraukiami nesėkmingi nuskaitymai

GitHub laiškas siunčiamas tik kai problema tikra – lyga nenuskaitoma ilgiau nei parą:
  python run_status.py --alert data/hrv      (kviečia workflow žingsnis „Pranešti apie nepavykusį nuskaitymą“)
Trumpas svetainės sutrikimas, po kurio kitas paleidimas pavyksta, laiško nesiunčia (puslapyje įspėjimas rodomas iškart).
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path


ALERT_HOURS = 24        # tiek valandų nepavykstant – tikra problema (laiškas)
LAST_OK_STEP = 12       # last_ok atnaujinama ne dažniau kaip kas tiek valandų


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _parse(s):
    try:
        return datetime.fromisoformat(str(s))
    except Exception:  # noqa: BLE001
        return None


def write_status(data_dir, league: str, source: str, ok: bool, error: str = "",
                 notes: list[str] | None = None, new_attendance: int = 0) -> None:
    p = Path(data_dir) / "run_status.json"
    try:
        prev = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        prev = {}
    now = _now()
    last_ok = prev.get("last_ok")
    if ok:
        lo = _parse(last_ok)
        if not lo or now - lo > timedelta(hours=12):
            last_ok = now.isoformat()
    last_new = now.isoformat() if new_attendance else prev.get("last_new_attendance")
    out = {"league": league, "source": source, "ok": bool(ok), "error": error or "",
           "notes": notes or [], "last_ok": last_ok, "last_new_attendance": last_new,
           "run_at": prev.get("run_at")}
    if not ok:       # pirmos nesėkmės laikas išlaikomas, kol vėl pavyks
        out["failing_since"] = (prev.get("failing_since") or prev.get("run_at") if prev.get("ok") is False
                                else None) or now.isoformat()
    # run_at keičiame tik pasikeitus būsenai arba kartu su last_ok – kad nebūtų tuščių commit'ų
    keys = ("ok", "error", "notes", "last_ok", "last_new_attendance", "source")
    if any(out[k] != prev.get(k) for k in keys) or not prev:
        out["run_at"] = now.isoformat()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    if not ok:
        print(f"!!! {league}: {error}")
    for n in notes or []:
        print(f"! {league}: {n}")


def alert(data_dir) -> bool:
    """Ar apie nepavykusį nuskaitymą jau reikia pranešti (nepavyksta ilgiau nei ALERT_HOURS)."""
    try:
        s = json.loads((Path(data_dir) / "run_status.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 – būsenos nėra ar ji sugadinta: tai jau tikra problema
        print(f"::error::{data_dir}: nėra run_status.json – žr. žurnalą aukščiau")
        return True
    now = _now()
    name = s.get("league") or data_dir
    since, last_ok = _parse(s.get("failing_since")), _parse(s.get("last_ok"))
    hours = lambda t: (now - t).total_seconds() / 3600  # noqa: E731
    # antra sąlyga – kai rinkiklis nespėjo įrašyti būsenos (pvz. neįsidiegė programos)
    if (not s.get("ok") and since and hours(since) >= ALERT_HOURS) or \
            not last_ok or hours(last_ok) >= ALERT_HOURS + LAST_OK_STEP:
        print(f"::error::{name}: nenuskaitoma ilgiau nei {ALERT_HOURS} val. (paskutinį kartą pavyko "
              f"{s.get('last_ok')}). {s.get('error') or 'Žr. žurnalą aukščiau'}")
        return True
    print(f"::warning::{name}: šį kartą nuskaityti nepavyko, bus bandoma kitą kartą – laiškas nesiunčiamas, "
          f"kol nepavyksta trumpiau nei {ALERT_HOURS} val. {s.get('error') or ''}")
    return False


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] != "--alert":
        sys.exit("Naudojimas: python run_status.py --alert data/<aplankas> [...]")
    sys.exit(1 if any([alert(d) for d in sys.argv[2:]]) else 0)
