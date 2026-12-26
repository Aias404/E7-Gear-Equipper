"use strict";
// The Gear tab: every piece in a table, like Fribbels' Gear tab, and a form to correct one (scanner/edits.py).
// Uses app.js: state, $, put, call, tile, stored/store.
const GEAR_COLS = [["AttackPercent", "Atk %"], ["Attack", "Atk"], ["HealthPercent", "HP %"], ["Health", "HP"], ["DefensePercent", "Def %"], ["Defense", "Def"],
  ["Speed", "Speed"], ["CriticalHitChancePercent", "Crit"], ["CriticalHitDamagePercent", "C.Dmg"], ["EffectivenessPercent", "Eff"], ["EffectResistancePercent", "Res"]];
const GEAR_RANKS = ["Epic", "Heroic", "Rare", "Good", "Normal"], ALL_SETS = [...SETS_4, ...SETS_2].map((s) => s + "Set");
const GEAR_ROWS = 100; // rows drawn at a time: more follow as the list is scrolled
const LONE_MAIN = { Weapon: ["Attack"], Helmet: ["Health"], Armor: ["Defense"] };
const noFilters = () => ({ slots: [], sets: [], main: "", sub: "", level: "", worn: "", look: false, edited: false });
const gearTab = { items: null, canEdit: false, key: "", busy: false, error: "", saved: "", pick: null, rows: GEAR_ROWS,
  sort: stored("gearSort", { by: "score", up: false }), only: noFilters() };

const gearSub = (item, type) => item.stats.find((s) => s.type === type);
const gearValue = (item, by) => by === "level" ? item.level : by === "score" ? item.score : (gearSub(item, by) || {}).value ?? -1;
const gearKey = (ov) => JSON.stringify([ov.scan && ov.scan.scannedAt, ov.saveTime, ov.heroes.map((h) => h.slots.map((s) => s.current && s.current.id))]);
const gearId = (item) => item.ingameId || item.id;

async function loadGear(key) {
  gearTab.busy = true;
  gearTab.key = key;
  try { Object.assign(gearTab, await call("/api/gear"), { error: "" }); } catch (e) { gearTab.error = e.message; }
  gearTab.busy = false;
  if (state.route.page === "gear") render();
}
function gearFits(i) {
  const f = gearTab.only;
  return (!f.slots.length || f.slots.includes(i.gear)) && (!f.sets.length || f.sets.includes(i.setName))
    && (!f.main || i.mainStat.type === f.main) && (!f.sub || gearSub(i, f.sub)) && (f.level === "" || i.level === Number(f.level))
    && (!f.worn || (f.worn === "worn") === Boolean(i.wornBy)) && (!f.look || i.look) && (!f.edited || i.edited);
}
const gearNum = (type, value) => `${value}${type.endsWith("Percent") ? "%" : ""}`;

function gearRow(i, wearers) {
  const hero = wearers.get(i.wornBy), unknown = `<span class="warn">?</span>`, on = gearId(i) === gearTab.pick;
  return `<tr data-gear="${esc(gearId(i))}" tabindex="0" aria-selected="${on}" class="${on ? "on" : ""} ${i.look ? "look" : ""}">
    <th scope="row"><span class="gear-kind">${icon("set", i.setKey, `${i.set} set`)}${icon("gear", i.gear.toLowerCase(), i.gear)}<span class="rank ${rankClass(i.rank)}">+${i.enhance}</span>${i.edited ? `<span class="gear-edited" title="You changed this piece's values">✎</span>` : ""}</span></th>
    <td>${i.level || unknown}</td><td class="l">${esc(MAIN_LABEL[i.mainStat.type] || "").replace(/ %| \(flat\)/, "")} ${i.mainStat.value ? gearNum(i.mainStat.type, i.mainStat.value) : unknown}</td>
    ${GEAR_COLS.map(([k]) => { const s = gearSub(i, k); return `<td class="${gearTab.sort.by === k ? "by" : ""}${s && s.modified ? " modified" : ""}">${s ? s.value : ""}</td>`; }).join("")}
    <td class="${gearTab.sort.by === "score" ? "by" : ""}">${i.score}</td><td class="l gear-worn" ${hero ? `title="${esc(hero.displayName)}"` : ""}>${hero ? portrait(hero) : ""}</td></tr>`;
}

function gearForm(i, wearers) {
  if (!i) return `<p class="muted">Click a piece to see it here${gearTab.canEdit ? " and change its values" : ""}.</p>`;
  const options = (list, chosen, name = (v) => v, none = "") => `${none || !list.includes(chosen) ? `<option value="">${none || "Choose…"}</option>` : ""}${list.map((v) => `<option value="${v}" ${v === chosen ? "selected" : ""}>${esc(name(v))}</option>`).join("")}`;
  const number = (name, value, min, max, label) => `<input type="number" name="${name}" value="${value || ""}" min="${min}" max="${max}" step="1" aria-label="${label}" class="${value || !name.match(/^(level|main)/) ? "" : "ask"}">`;
  const mains = LONE_MAIN[i.gear] || MAINS[i.gear], hero = wearers.get(i.wornBy);
  const planned = state.overview.heroes.find((h) => h.slots.some((s) => s.item && gearId(s.item) === gearId(i)));
  const link = (h) => `<a href="#/hero/${encodeURIComponent(h.key)}">${esc(h.displayName)}</a>`;
  const sub = (n) => { const s = i.stats[n] || {}; return `<div class="gear-stat"><select name="type${n}" aria-label="Substat ${n + 1}">${options(Object.keys(MAIN_LABEL), s.type, (k) => MAIN_LABEL[k], "None")}</select>
    ${number(`value${n}`, s.value, 1, 9999, `Value of substat ${n + 1}`)}${number(`rolls${n}`, s.rolls, 1, 6, `Rolls of substat ${n + 1}`)}
    <input type="checkbox" name="mod${n}" ${s.modified ? "checked" : ""} aria-label="Substat ${n + 1} was changed with a Modification"></div>`; };
  return `<form id="gearForm" data-id="${esc(gearId(i))}">
    <div class="gear-head">${tile(i)}<div><h2>${esc(i.set)} ${esc(i.gear.toLowerCase())}</h2>${i.look ? `<span class="warn">Something is missing here</span>` : i.edited ? `<span class="muted">Changed by you</span>` : ""}</div>
      <span class="gear-score" title="The game's Equipment Score"><b>${i.score}</b>score</span></div>
    <p class="muted">${hero ? `Worn by ${link(hero)}` : i.storage ? "In storage" : "Worn by nobody"}${planned ? ` · planned for ${link(planned)}` : ""}</p>
    <fieldset ${gearTab.canEdit ? "" : "disabled"}>
    <div class="gear-fields"><label>Set<select name="set">${options(ALL_SETS, i.setName, setName)}</select></label><label>Rank<select name="rank">${options(GEAR_RANKS, i.rank)}</select></label>
      <label>Level${number("level", i.level, 1, 100, "Level")}</label><label>Enhance<input type="number" name="enhance" value="${i.enhance}" min="0" max="15" step="1"></label></div>
    <div class="gear-stat head"><span>Main stat</span><span>Value</span></div>
    <div class="gear-stat"><select name="mainType" aria-label="Main stat">${options(mains, i.mainStat.type, (k) => MAIN_LABEL[k])}</select>${number("mainValue", i.mainStat.value, 1, 9999, "Value of the main stat")}</div>
    <div class="gear-stat head"><span>Substats</span><span>Value</span><span title="How often the game put points in it, the first time included">Rolls</span><span title="Changed in the game with a Modification">Mod</span></div>
    ${[0, 1, 2, 3].map(sub).join("")}
    ${gearTab.canEdit ? `<p id="gearError" class="warn" role="alert"></p><div class="buttons"><button type="submit" class="primary" title="The searches, Equip and the export to Fribbels use these values from now on">Save</button>
      ${i.edited ? `<button type="button" id="gearReset" title="Forget your changes to this piece">Back to the game's values</button>` : ""}<span id="gearSaved" class="muted" role="status">${gearTab.saved === gearId(i) ? "Saved" : ""}</span></div>
      <p class="muted">This only changes the app, not the game. Your values stay until a gear load shows that this piece changed in the game.</p>` : `<p class="muted">Load your gear from the game to change values.</p>`}</fieldset></form>`;
}

function renderGear() {
  const ov = state.overview, key = gearKey(ov), f = gearTab.only;
  if (gearTab.key !== key && !gearTab.busy) loadGear(key);
  if (!$("gearPage")) $("detail").innerHTML = `<div id="gearPage"><div id="gearFilters"></div><div id="gearList" class="table-wrap"></div><section id="gearEdit" aria-label="The picked piece"></section></div>`;
  if (!gearTab.items) return put($("gearFilters"), gearTab.error ? `<p class="message">${esc(gearTab.error)}</p>` : `<p class="muted">Getting your gear…</p>`);
  const { by, up } = gearTab.sort, wearers = new Map(ov.heroes.filter((h) => h.unitId).map((h) => [h.unitId, h]));
  const all = gearTab.items, look = all.filter((i) => i.look).length, edited = all.filter((i) => i.edited).length;
  if (!look) f.look = false;
  if (!edited) f.edited = false;
  const rows = all.filter(gearFits).sort((a, b) => (up ? 1 : -1) * (gearValue(a, by) - gearValue(b, by)) || b.score - a.score);
  if (up) rows.sort((a, b) => (gearValue(a, by) < 0) - (gearValue(b, by) < 0)); // without the stat: last either way
  const toggle = (kind, value, pic) => `<button type="button" data-gear-${kind}="${value}" aria-pressed="${f[kind + "s"].includes(value)}" aria-label="${setName(value)}" title="Only ${setName(value)}${kind === "set" ? " set" : ""}">${pic}</button>`;
  const choose = (name, any, options, tip) => `<select data-gear-only="${name}" aria-label="${tip}" title="${tip}"><option value="">${any}</option>${options.map(([v, text]) => `<option value="${v}" ${String(v) === f[name] ? "selected" : ""}>${text}</option>`).join("")}</select>`;
  const flag = (name, n, text, tip, cls = "") => n ? `<button type="button" data-gear-flag="${name}" class="${cls}" aria-pressed="${f[name]}" title="${tip}">${text} <b>${n}</b></button>` : "";
  const stats = Object.entries(MAIN_LABEL), levels = [...new Set(all.map((i) => i.level))].sort((a, b) => b - a).map((l) => [l, l ? `Level ${l}` : "Level unknown"]);
  put($("gearFilters"), `<div class="gear-icons"><span>${SLOT_NAMES.map((s) => toggle("slot", s, icon("gear", s.toLowerCase()))).join("")}</span><span>${ALL_SETS.filter((s) => all.some((i) => i.setName === s)).map((s) => toggle("set", s, setIcon(s))).join("")}</span></div>
    <div class="page-tools">${choose("main", "Any main stat", stats, "Only this main stat")}${choose("sub", "Any substat", stats, "Only pieces with this substat")}${choose("level", "Any level", levels, "Only this level")}
      ${choose("worn", "Worn or not", [["worn", "Worn by a hero"], ["free", "Worn by nobody"]], "Only gear a hero wears, or only gear nobody wears")}
      ${flag("look", look, "Needs a look", "Gear with something missing that the app couldn't work out: fill it in by hand", "ask")}${flag("edited", edited, "Changed by you", "Gear whose values you changed here")}
      ${JSON.stringify(f) === JSON.stringify(noFilters()) ? "" : `<button type="button" id="gearClear" title="Show all your gear again">Clear filters</button>`}
      <span class="progress"><b>${rows.length.toLocaleString("en-US")}</b> piece${rows.length === 1 ? "" : "s"}</span></div>${gearTab.error ? `<p class="message">${esc(gearTab.error)}</p>` : ""}`);
  const head = (k, label) => `<th aria-sort="${by === k ? up ? "ascending" : "descending" : "none"}"><button type="button" class="link" data-gear-sort="${k}" title="Sort by ${esc(MAIN_LABEL[k] || label)}. Click again for the other way round.">${label}${by === k ? up ? " ↑" : " ↓" : ""}</button></th>`;
  gearTab.shown = rows.length;
  const again = document.activeElement?.closest("#gearList [data-gear], #gearList [data-gear-sort]"), a = again && (again.dataset.gear ? ["gear", again.dataset.gear] : ["gear-sort", again.dataset.gearSort]);
  put($("gearList"), rows.length ? `<table class="gear-table"><thead><tr><th class="l">Piece</th>${head("level", "Level")}<th class="l">Main stat</th>${GEAR_COLS.map(([k, l]) => head(k, l)).join("")}${head("score", "Score")}<th class="l">Worn by</th></tr></thead>
    <tbody>${rows.slice(0, gearTab.rows).map((i) => gearRow(i, wearers)).join("")}</tbody></table>` : `<p class="muted">${all.length ? "No gear like that." : "No gear yet: load it on the <a href='#/sync'>Sync</a> page."}</p>`);
  if (a && !again.isConnected) document.querySelector(`#gearList [data-${a[0]}="${CSS.escape(a[1])}"]`)?.focus({ preventScroll: true });
  put($("gearEdit"), gearForm(all.find((i) => gearId(i) === gearTab.pick), wearers));
}
function pickGear(id) { gearTab.pick = id; gearTab.saved = ""; renderGear(); }
function filterGear() { gearTab.rows = GEAR_ROWS; renderGear(); $("gearList").scrollTop = 0; }

async function saveGear(ingameId, values) {
  const buttons = $("gearForm").querySelectorAll("button");
  buttons.forEach((b) => { b.disabled = true; });
  try {
    Object.assign(gearTab, await call("/api/gear", { ingameId, values }), { saved: values ? ingameId : "" });
    if (gearTab.pick === ingameId) $("gearEdit").shown = null; // what was typed goes, also when nothing changed
    renderGear();
    load(); // the heroes' pages show the piece too
  } catch (e) {
    buttons.forEach((b) => { b.disabled = false; });
    if ($("gearError")) $("gearError").textContent = e.message;
  }
}

$("detail").addEventListener("click", (e) => {
  if (state.route.page !== "gear") return;
  const at = (name) => e.target.closest(`[data-gear-${name}]`), f = gearTab.only;
  for (const kind of ["slot", "set"]) {
    const value = at(kind)?.getAttribute(`data-gear-${kind}`), list = f[kind + "s"];
    if (value) { f[kind + "s"] = list.includes(value) ? list.filter((v) => v !== value) : [...list, value]; return filterGear(); }
  }
  if (at("flag")) { f[at("flag").dataset.gearFlag] = !f[at("flag").dataset.gearFlag]; return filterGear(); }
  if (at("sort")) {
    const by = at("sort").dataset.gearSort;
    store("gearSort", gearTab.sort = { by, up: gearTab.sort.by === by && !gearTab.sort.up });
    return filterGear();
  }
  if (e.target.id === "gearClear") { gearTab.only = noFilters(); return filterGear(); }
  if (e.target.id === "gearReset") return saveGear($("gearForm").dataset.id, null);
  const row = e.target.closest("tr[data-gear]");
  if (row && row.dataset.gear !== gearTab.pick) pickGear(row.dataset.gear);
});
$("detail").addEventListener("change", (e) => {
  if (e.target.dataset.gearOnly) { gearTab.only[e.target.dataset.gearOnly] = e.target.value; return filterGear(); }
  if (e.target.form && e.target.form.id === "gearForm" && /^mod\d$/.test(e.target.name) && e.target.checked) // one per piece
    for (const box of e.target.form.querySelectorAll("[type=checkbox]")) box.checked = box === e.target;
});
$("detail").addEventListener("keydown", (e) => {
  const row = e.target.closest("tr[data-gear]");
  if (!row || !["ArrowUp", "ArrowDown", "Enter"].includes(e.key)) return;
  e.preventDefault();
  const to = e.key === "Enter" ? row : e.key === "ArrowDown" ? row.nextElementSibling : row.previousElementSibling;
  if (to) { to.focus(); pickGear(to.dataset.gear); }
});
$("detail").addEventListener("scroll", (e) => { // the next rows, before the end is in view
  const box = e.target;
  if (box.id !== "gearList" || gearTab.rows >= gearTab.shown || box.scrollTop + box.clientHeight < box.scrollHeight - 600) return;
  gearTab.rows += GEAR_ROWS;
  renderGear();
}, true);
$("detail").addEventListener("submit", (e) => {
  if (e.target.id !== "gearForm") return;
  const at = e.target.elements, num = (name) => at[name].value === "" ? null : Number(at[name].value);
  saveGear(e.target.dataset.id, { set: at.set.value, rank: at.rank.value, level: num("level"), enhance: num("enhance"), main: { type: at.mainType.value, value: num("mainValue") },
    substats: [0, 1, 2, 3].filter((n) => at[`type${n}`].value).map((n) => ({ type: at[`type${n}`].value, value: num(`value${n}`), rolls: num(`rolls${n}`), modified: at[`mod${n}`].checked })) });
});
