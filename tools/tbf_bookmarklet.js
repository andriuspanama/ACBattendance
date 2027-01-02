// TBF (Turkija, BSL) – viso sezono rungtynių sąrašo eksportas į Google Sheets, SU LANKOMUMU.
// Veikia bet kuriame tbf.org.tr puslapyje (jūsų naršyklėje, po Cloudflare patikros – GitHub to padaryti negali).
// Sukuria lentelę: Date | Home | Away | Arena | Attendance | Link | GeniusId
// Lankomumas – TBF „Seyirci Sayısı“: /api/Match/mac-header?matchId=… → data.matchSpectatorCount.
// Jei TBF jo dar neturi – langelis tuščias (GitHub bando FIBA LiveStats).
// TBF leidžia ~50 užklausų per 10 min. (kitaip 429), todėl jau surinkti skaičiai imami iš ACBattendance puslapio,
// o TBF klausiama tik trūkstamų rungtynių; gavus 429 palaukiama, kiek nurodo TBF. Klubų pavadinimai – kaip puslapyje.
(async () => {
  const ACTIVITY = 22214, SEASON = 174;              // BSL 2026-2027 (kitam sezonui pakeisti)
  const SAVED = "https://andriuspanama.github.io/ACBattendance/data/bsl/matches.csv";
  const box = document.createElement("div");
  box.style.cssText = "position:fixed;inset:20px;z-index:2147483647;background:#fff;color:#111;border:2px solid #e30a17;border-radius:10px;padding:14px;font:14px system-ui;display:flex;flex-direction:column;gap:8px;box-shadow:0 10px 40px rgba(0,0,0,.4)";
  box.innerHTML = '<b>BSL rungtynės → Google Sheets</b><span id="tbf-st">Kraunama…</span><textarea id="tbf-ta" style="flex:1;font:12px monospace;white-space:pre"></textarea><button id="tbf-x" style="align-self:flex-end;padding:6px 14px">Uždaryti</button>';
  document.body.appendChild(box);
  box.querySelector("#tbf-x").onclick = () => box.remove();
  const st = box.querySelector("#tbf-st"), ta = box.querySelector("#tbf-ta");
  const tc = s => (s || "").toLocaleLowerCase("tr").replace(/(^|[\s\-\/(])(\S)/g, (m, a, b) => a + b.toLocaleUpperCase("tr")).replace(/ Ve /g, " ve ");
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const api = async (url, label) => {                // po vieną užklausą; 429 – laukiama ir kartojama
    for (let k = 0; k < 6; k++) {
      st.textContent = label;
      const r = await fetch(url, { credentials: "include" });
      if (r.ok) return r.json();
      if (r.status !== 429) throw new Error("TBF atsakė " + r.status);
      for (let s = (parseInt(r.headers.get("retry-after"), 10) || 60) + 3; s > 0; s--) {
        st.textContent = `${label} – TBF prašo palaukti dar ${Math.floor(s / 60)} min. ${s - Math.floor(s / 60) * 60} s. Neuždarykite lango, tęsis savaime.`;
        await sleep(1000);
      }
    }
    throw new Error("TBF vis dar riboja užklausas, pabandykite vėliau");
  };
  const parseCsv = text => {
    const rows = [[""]];
    let q = false;
    for (const c of text) {
      const row = rows[rows.length - 1];
      if (c === '"') q = !q;
      else if (c === "," && !q) row.push("");
      else if (c === "\n" && !q) rows.push([""]);
      else if (c !== "\r") row[row.length - 1] += c;
    }
    return rows.filter(r => r.length > 1);
  };
  try {
    st.textContent = "Skaitomi jau surinkti skaičiai…";
    const sv = await fetch(SAVED, { cache: "no-store" });
    if (!sv.ok) throw new Error("nepavyko perskaityti jau surinktų skaičių, lapo nekeiskite");
    const [head, ...body] = parseCsv(await sv.text());
    const saved = {};                                // TBF matchId → jau surinkta eilutė
    for (const r of body) {
      const o = Object.fromEntries(head.map((h, k) => [h, r[k] || ""]));
      const id = (o.source_url.match(/mac-detay\/(\d+)/) || [])[1];
      if (id) saved[id] = o;
    }
    const w = await api(`/api/League/get-league-weeks?leagueId=${ACTIVITY}&seasonId=${SEASON}`, "Tvarkaraštis…");
    const weeks = [...new Set((w.data || []).map(x => x.sezon_Hafta))];
    const lists = [];
    for (const n of weeks) {
      const j = await api(`/api/Match/get-all-matches-for-filter?ActivityId=${ACTIVITY}&WeekFilter=${n}&Page=1&PageSize=-1`, `Tvarkaraštis… ${lists.length + 1}/${weeks.length}`);
      lists.push(j.data || []);
    }
    const rows = lists.flat().sort((a, b) => (a.matchDate || "").localeCompare(b.matchDate || ""));
    const link = m => `https://www.tbf.org.tr/ligler/${(m.activityName || "").toLowerCase().replace(/\s+/g, "-")}/mac-detay/${m.matchId}`;
    const now = new Date().toISOString();
    const played = rows.filter(m => (m.matchDate || "") && m.matchDate < now);
    const names = {};                                // TBF pavadinimas → puslapyje jau naudojamas
    const att = {};
    for (const m of rows) {
      const o = saved[m.matchId];
      if (!o) continue;
      names[tc(m.homeTeam && m.homeTeam.name)] = o.home;
      names[tc(m.awayTeam && m.awayTeam.name)] = o.away;
      if (o.attendance) att[m.matchId] = o.attendance;
      else if (o.attempts === "99") att[m.matchId] = "seyircisiz";
    }
    const name = t => names[tc(t && t.name)] || tc(t && t.name);
    const kept = Object.keys(att).length;
    const missing = played.filter(m => !att[m.matchId]);
    let done = 0, found = 0;
    for (const m of missing) {
      const j = await api(`/api/Match/mac-header?matchId=${m.matchId}`, `Trūkstamas lankomumas… ${++done}/${missing.length}`);
      const n = parseInt((j && j.data && j.data.matchSpectatorCount) || 0, 10);
      if (n > 0 && n < 100000) { att[m.matchId] = n; found++; }
    }
    const out = [["Date", "Home", "Away", "Arena", "Attendance", "Link", "GeniusId"].join("\t")];
    for (const m of rows) {
      out.push([m.matchDateOnly || (m.matchDate || "").slice(0, 10), name(m.homeTeam), name(m.awayTeam),
        tc(m.salonAdi), att[m.matchId] || "", link(m), m.genuisId || ""].join("\t"));
    }
    ta.value = out.join("\n");
    ta.focus(); ta.select();
    const info = `${rows.length} rungtynių, sužaista ${played.length}: jau surinkta ${kept}, naujai rasta ${found}, dar be skaičiaus ${missing.length - found}.`;
    let copied = false;
    st.textContent = info + " Tekstas pažymėtas – paspauskite Ctrl+C, tada lape „BSL 26/27 games“ spustelėkite A1 ir Ctrl+V.";
    try { copied = document.execCommand("copy"); } catch (e) {}
    if (!copied) {
      try { await Promise.race([navigator.clipboard.writeText(ta.value), new Promise((_, rj) => setTimeout(rj, 1500))]); copied = true; } catch (e) {}
    }
    if (copied) st.textContent = info + " Nukopijuota – lape „BSL 26/27 games“ spustelėkite A1 ir įklijuokite (Ctrl+V).";
  } catch (e) {
    st.textContent = "Nepavyko: " + e.message + " (ar atidarytas tbf.org.tr puslapis?) Lapo nekeiskite.";
  }
})();
