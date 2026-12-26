"use strict";
// The Gear tab: every piece on a card, filters beside it, and a form to correct a piece (scanner/edits.py) that opens
// in the card's place. Uses app.js: state, $, put, call, tile, scoreOf, stored/store.
const GEAR_RANKS = ["Epic", "Heroic", "Rare", "Good", "Normal"], ALL_SETS = [...SETS_4, ...SETS_2].map((s) => s + "Set");
const GEAR_CARDS = 60; // cards drawn at a time: more follow as the list is scrolled
const LONE_MAIN = { Weapon: ["Attack"], Helmet: ["Health"], Armor: ["Defense"] };
const GEAR_MINS = ["Speed", "CriticalHitChancePercent", "CriticalHitDamagePercent", "AttackPercent", "HealthPercent", "DefensePercent", "EffectivenessPercent", "EffectResistancePercent", "Attack", "Health", "Defense"];
const GEAR_SORTS = [["score", "Score"], ["level", "Level"], ...GEAR_MINS.map((k) => [k, MAIN_LABEL[k]])];
const noFilters = () => ({ slots: [], sets: [], main: "", level: "", worn: "", min: {}, look: false, edited: false, locked: false });
const gearTab = { items: null, canEdit: false, key: "", busy: false, error: "", saved: "", pick: null, cards: GEAR_CARDS, shown: 0,
  sort: stored("gearSort", { by: "score", up: false }), only: noFilters() };
const gearEdit = Object.assign(document.createElement("section"), { id: "gearEdit", className: "piece", tabIndex: -1 }); // one element that moves along: a redraw of the cards keeps what was typed
gearEdit.setAttribute("aria-label", "The opened piece");

const gearSub = (item, type) => item.stats.find((s) => s.type === type);
const gearValue = (item, by) => by === "level" ? item.level : by === "score" ? item.score : (gearSub(item, by) || {}).value ?? -1;
const gearKey = (ov) => JSON.stringify([ov.scan && ov.scan.scannedAt, ov.heroes.map((h) => h.slots.map((s) => [s.current && s.current.id, !ov.scan && s.item && s.item.id]))]);
const gearId = (item) => item.ingameId || item.id;

async function loadGear(key) {
  gearTab.busy = true;
  gearTab.key = key;
  try { Object.assign(gearTab, await call("/api/gear"), { error: "" }); } catch (e) {
    gearTab.error = e.message;
    setTimeout(() => { gearTab.key = ""; }, 4000); // the next refresh tries again
  }
  gearTab.busy = false;
  if (state.route.page === "gear") render();
}
function gearFits(i) {
  const f = gearTab.only;
  return (!f.slots.length || f.slots.includes(i.gear)) && (!f.sets.length || f.sets.includes(i.setName))
    && (!f.main || i.mainStat.type === f.main) && (f.level === "" || i.level === Number(f.level))
    && Object.entries(f.min).every(([k, least]) => gearValue(i, k) >= least)
    && (!f.worn || (f.worn === "worn") === Boolean(i.wornBy)) && (!f.look || i.look) && (!f.edited || i.edited) && (!f.locked || i.locked);
}
const LOCK_TIP = "Locked: other heroes only get this piece when their search says Use locked gear";
const gearLine = (s) => `<span>${picture("stat", MAIN_PIC[s.type])}${esc((MAIN_LABEL[s.type] || "").replace(/ %| \(flat\)/, ""))}</span><b>${s.value ? `${esc(s.value)}${s.type.endsWith("Percent") ? "%" : ""}` : `<span class="warn">?</span>`}</b>`;

function gearCard(i, wearers) {
  const hero = wearers.get(i.wornBy), by = gearTab.sort.by;
  if (gearId(i) === gearTab.pick) return `<div id="gearSlot"></div>`;
  return `<article class="piece ${i.look ? "look" : ""}"><div class="piece-head">${tile(i)}<div><button type="button" class="link" data-gear="${esc(gearId(i))}" title="${gearTab.canEdit ? "Open this piece to see or change its values" : "Open this piece"}">${esc(i.set)} ${esc(i.gear.toLowerCase())}</button>
      <span class="${by === "level" ? "by" : "muted"}">${i.level ? `Level ${i.level}` : `<span class="warn">Level unknown</span>`}${i.edited ? ` <span class="gear-edited" title="You changed this piece's values">✎</span>` : ""}${i.locked ? ` <span title="${LOCK_TIP}">🔒</span>` : ""}</span></div>${hero ? `<span title="Worn by ${esc(hero.displayName)}">${portrait(hero)}</span>` : ""}</div>
    <div class="piece-main">${gearLine(i.mainStat)}</div>
    <ul>${i.stats.map((s) => `<li class="${s.modified ? "modified" : ""}${by === s.type ? " by" : ""}">${gearLine(s)}</li>`).join("")}</ul>
    <div class="piece-score ${by === "score" ? "by" : ""}"><span>Score</span>${scoreOf(i)}</div></article>`;
}

function gearForm(i) {
  const options = (list, chosen, name = (v) => v, none = "") => `${none || !list.includes(chosen) ? `<option value="">${none || "Choose…"}</option>` : ""}${list.map((v) => `<option value="${v}" ${v === chosen ? "selected" : ""}>${esc(name(v))}</option>`).join("")}`;
  const number = (name, value, min, max, label) => `<input type="number" name="${name}" value="${esc(value || "")}" min="${min}" max="${max}" step="1" aria-label="${label}" class="${value || !name.match(/^(level|main)/) ? "" : "ask"}">`;
  const mains = LONE_MAIN[i.gear] || MAINS[i.gear];
  const sub = (n) => { const s = i.stats[n] || {}; return `<div class="gear-stat"><select name="type${n}" aria-label="Substat ${n + 1}">${options(Object.keys(MAIN_LABEL), s.type, (k) => MAIN_LABEL[k], "None")}</select>
    ${number(`value${n}`, s.value, 1, 9999, `Value of substat ${n + 1}`)}${number(`rolls${n}`, s.rolls, 1, 6, `Rolls of substat ${n + 1}`)}
    <input type="checkbox" name="mod${n}" ${s.modified ? "checked" : ""} aria-label="Substat ${n + 1} was changed with a Modification"></div>`; };
  return `<form id="gearForm" data-id="${esc(gearId(i))}">
    <div class="gear-head">${tile(i)}<div><h2>${esc(i.set)} ${esc(i.gear.toLowerCase())}</h2>${i.look ? `<span class="warn">Something is missing here</span>` : i.edited ? `<span class="muted">Changed by you</span>` : ""}</div>
      <span class="gear-score" title="The game's Equipment Score"><b>${i.score}</b>score</span><button type="button" id="gearClose" class="link" aria-label="Close this piece" title="Close without saving (Esc)">✕</button></div>
    <p id="gearOwner" class="muted"></p>
    <fieldset ${gearTab.canEdit ? "" : "disabled"}>
    <div class="gear-fields"><label>Set<select name="set">${options(ALL_SETS, i.setName, setName)}</select></label><label>Rank<select name="rank">${options(GEAR_RANKS, i.rank)}</select></label>
      <label>Level${number("level", i.level, 1, 100, "Level")}</label><label>Enhance<input type="number" name="enhance" value="${esc(i.enhance)}" min="0" max="15" step="1"></label></div>
    <div class="gear-stat head"><span>Main stat</span><span>Value</span></div>
    <div class="gear-stat"><select name="mainType" aria-label="Main stat">${options(mains, i.mainStat.type, (k) => MAIN_LABEL[k])}</select>${number("mainValue", i.mainStat.value, 1, 9999, "Value of the main stat")}</div>
    <div class="gear-stat head"><span>Substats</span><span>Value</span><span title="How often the game put points in it, the first time included">Rolls</span><span title="Changed in the game with a Modification">Mod</span></div>
    ${[0, 1, 2, 3].map(sub).join("")}
    ${gearTab.canEdit ? `<p id="gearError" class="warn" role="alert"></p><div class="buttons"><button type="submit" class="primary" title="The searches and Equip use these values from now on">Save</button>
      ${i.edited ? `<button type="button" id="gearReset" title="Forget your changes to this piece">Back to the game's values</button>` : ""}<button type="button" id="gearLock" aria-pressed="${!!i.locked}" title="${i.locked ? `${LOCK_TIP}. Click to unlock it.` : "Keep this piece out of other heroes' searches. Only in this app, not the game's own lock."}">${i.locked ? "🔒 Locked" : "Lock"}</button><span id="gearSaved" class="muted" role="status">${gearTab.saved === gearId(i) ? "Saved" : ""}</span></div>
      <p class="muted">This only changes the app, not the game. Your values stay until a gear load shows that this piece changed in the game.</p>` : `<p class="muted">Load your gear from the game to change values.</p>`}</fieldset></form>`;
}

function gearOwner(i, wearers) { // apart from the form: a redraw of that would lose what was typed
  const hero = wearers.get(i.wornBy), planned = state.overview.heroes.find((h) => h.slots.some((s) => s.item && gearId(s.item) === gearId(i)));
  const link = (h) => `<a href="#/hero/${encodeURIComponent(h.key)}">${esc(h.displayName)}</a>`;
  return `${hero ? `Worn by ${link(hero)}` : i.storage ? "In storage" : "Worn by nobody"}${planned ? ` · planned for ${link(planned)}` : ""}`;
}

function renderGear() {
  const ov = state.overview, key = gearKey(ov), f = gearTab.only, { by, up } = gearTab.sort;
  if (gearTab.key !== key && !gearTab.busy) loadGear(key);
  if (!$("gearPage")) $("detail").innerHTML = `<div id="gearPage"><div id="gearFilters"></div><div><div id="gearTools" class="page-tools"></div><div id="gearList"></div></div></div>`;
  if (!gearTab.items) return put($("gearList"), gearTab.error ? `<p class="message">${esc(gearTab.error)}</p>` : `<p class="muted">Getting your gear…</p>`);
  const focus = document.activeElement, mark = focus && focus.closest("#gearPage") && !gearEdit.contains(focus) && [...focus.attributes].find((a) => a.name.startsWith("data-gear"));
  const all = gearTab.items, wearers = new Map(ov.heroes.filter((h) => h.unitId).map((h) => [h.unitId, h])), without = (i) => gearValue(i, by) < 0;
  const list = all.filter((i) => gearFits(i) || gearId(i) === gearTab.pick) // an open piece stays, also when it was just corrected
    .sort((a, b) => without(a) - without(b) || (up ? 1 : -1) * (gearValue(a, by) - gearValue(b, by)) || b.score - a.score);
  const picked = list.find((i) => gearId(i) === gearTab.pick);
  if (!picked) gearTab.pick = null;
  gearTab.shown = list.length;
  gearTab.cards = Math.max(gearTab.cards, list.indexOf(picked) + 1);

  const toggle = (kind, value, pic) => `<button type="button" data-gear-${kind}="${value}" aria-pressed="${f[kind + "s"].includes(value)}" aria-label="${setName(value)}" title="Only ${setName(value)}${kind === "set" ? " set" : ""}">${pic}</button>`;
  const choose = (name, any, options, label, tip) => `<label title="${tip}"><h3>${label}</h3><select data-gear-only="${name}"><option value="">${any}</option>${options.map(([v, text]) => `<option value="${v}" ${String(v) === f[name] ? "selected" : ""}>${text}</option>`).join("")}</select></label>`;
  const flag = (name, text, tip, cls = "") => { const n = all.filter((i) => i[name]).length; return n || f[name] ? `<button type="button" data-gear-flag="${name}" class="${cls}" aria-pressed="${f[name]}" title="${tip}">${text} <b>${n}</b></button>` : ""; };
  put($("gearFilters"), `<div><h3>Slot</h3><span class="gear-icons">${SLOT_NAMES.map((s) => toggle("slot", s, icon("gear", s.toLowerCase()))).join("")}</span></div>
    <div><h3>Set</h3><span class="gear-icons">${ALL_SETS.filter((s) => all.some((i) => i.setName === s)).map((s) => toggle("set", s, setIcon(s))).join("")}</span></div>
    ${choose("main", "Any", GEAR_MINS.map((k) => [k, MAIN_LABEL[k]]), "Main stat", "Only gear with this main stat")}
    ${choose("level", "Any", [...new Set(all.map((i) => i.level))].sort((a, b) => b - a).map((l) => [l, l || "Unknown"]), "Level", "Only gear of this level")}
    ${choose("worn", "Doesn't matter", [["worn", "Worn by a hero"], ["free", "Worn by nobody"]], "Worn", "Only gear a hero wears, or only gear nobody wears")}
    <div title="Only gear with these substats, each with at least the value you type"><h3>Substats, at least</h3><div class="gear-mins">${GEAR_MINS.map((k) => `<label>${MAIN_LABEL[k]}<input type="number" min="1" step="1" data-gear-min="${k}" value="${f.min[k] || ""}"></label>`).join("")}</div></div>`);
  put($("gearTools"), `<label>Sort by <select data-gear-sort>${GEAR_SORTS.map(([k, label]) => `<option value="${k}" ${k === by ? "selected" : ""}>${label}</option>`).join("")}</select></label>
    <button type="button" data-gear-dir aria-label="${up ? "Lowest first" : "Highest first"}" title="${up ? "Lowest first. Click for highest first." : "Highest first. Click for lowest first."}">${up ? "↑" : "↓"}</button>
    ${flag("look", "Needs a look", "Gear with something missing that the app couldn't work out: fill it in by hand", "ask")}${flag("edited", "Changed by you", "Gear whose values you changed here")}${flag("locked", "Locked", "Gear you locked here")}
    ${JSON.stringify(f) === JSON.stringify(noFilters()) ? "" : `<button type="button" id="gearClear" title="Show all your gear again">Clear filters</button>`}
    <span class="progress"><b>${list.length.toLocaleString("en-US")}</b> piece${list.length === 1 ? "" : "s"}</span>${gearTab.error ? `<span class="warn">${esc(gearTab.error)}</span>` : ""}`);
  put($("gearList"), list.length ? `<div class="gear-cards">${list.slice(0, gearTab.cards).map((i) => gearCard(i, wearers)).join("")}</div>`
    : `<p class="muted">${all.length ? "No gear like that." : "No gear yet: load it on the <a href='#/sync'>Sync</a> page."}</p>`);
  if (gearTab.top) { gearTab.top = false; $("gearList").scrollTop = 0; }
  if (picked) {
    if (gearEdit.parentElement !== $("gearSlot")) $("gearSlot").append(gearEdit);
    put(gearEdit, gearForm(picked));
    put($("gearOwner"), gearOwner(picked, wearers));
  } else { gearEdit.remove(); put(gearEdit, ""); }
  if (focus && !focus.isConnected && mark) document.querySelector(`#gearPage [${mark.name}="${CSS.escape(mark.value)}"]`)?.focus({ preventScroll: true });
  else if (focus && focus !== document.activeElement && gearEdit.contains(focus)) focus.focus({ preventScroll: true });
}
function pickGear(id) {
  const old = gearTab.pick;
  Object.assign(gearTab, { pick: id, saved: "" });
  renderGear();
  if (id) { gearEdit.scrollIntoView({ block: "nearest" }); gearEdit.focus({ preventScroll: true }); }
  else document.querySelector(`#gearList [data-gear="${CSS.escape(old)}"]`)?.focus();
}
function filterGear() { Object.assign(gearTab, { cards: GEAR_CARDS, pick: null, top: true }); render(); } // render waits while the mouse button is down

async function saveGear(ingameId, values, locked) {
  const buttons = $("gearForm").querySelectorAll("button");
  buttons.forEach((b) => { b.disabled = true; });
  try {
    Object.assign(gearTab, await call("/api/gear", locked === undefined ? { ingameId, values } : { ingameId, locked }), { saved: values ? ingameId : "" });
    if (gearTab.pick === ingameId) gearEdit.shown = null; // what was typed goes, also when nothing changed
    if (state.route.page === "gear") { renderGear(); gearEdit.scrollIntoView({ block: "nearest" }); } // it can have moved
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
  if (at("dir")) { store("gearSort", gearTab.sort = { ...gearTab.sort, up: !gearTab.sort.up }); return filterGear(); }
  if (e.target.id === "gearClear") { gearTab.only = noFilters(); return filterGear(); }
  if (e.target.id === "gearReset") return saveGear($("gearForm").dataset.id, null);
  if (e.target.id === "gearLock") return saveGear($("gearForm").dataset.id, null, e.target.getAttribute("aria-pressed") !== "true");
  if (e.target.id === "gearClose") return pickGear(null);
  const card = e.target.closest("#gearList article");
  if (card) pickGear(card.querySelector("[data-gear]").dataset.gear);
});
$("detail").addEventListener("change", (e) => {
  const { gearOnly, gearMin, gearSort } = e.target.dataset, f = gearTab.only, value = e.target.value;
  if (gearOnly) f[gearOnly] = value;
  else if (gearMin) { if (Number(value) > 0) f.min[gearMin] = Number(value); else delete f.min[gearMin]; }
  else if (gearSort !== undefined) store("gearSort", gearTab.sort = { ...gearTab.sort, by: value });
  else {
    if (e.target.form && e.target.form.id === "gearForm" && /^mod\d$/.test(e.target.name) && e.target.checked) // one per piece
      for (const box of e.target.form.querySelectorAll("[type=checkbox]")) box.checked = box === e.target;
    return;
  }
  setTimeout(filterGear); // after Tab went to the next field, or the redraw would lose it
});
$("detail").addEventListener("keydown", (e) => { if (e.key === "Escape" && gearEdit.contains(e.target)) pickGear(null); });
$("detail").addEventListener("scroll", (e) => { // the next cards, before the end is in view
  const box = e.target;
  if (box.id !== "gearList" || gearTab.cards >= gearTab.shown || box.scrollTop + box.clientHeight < box.scrollHeight - 600) return;
  gearTab.cards += GEAR_CARDS;
  renderGear();
}, true);
$("detail").addEventListener("submit", (e) => {
  if (e.target.id !== "gearForm") return;
  const at = e.target.elements, num = (name) => at[name].value === "" ? null : Number(at[name].value);
  saveGear(e.target.dataset.id, { set: at.set.value, rank: at.rank.value, level: num("level"), enhance: num("enhance"), main: { type: at.mainType.value, value: num("mainValue") },
    substats: [0, 1, 2, 3].filter((n) => at[`type${n}`].value).map((n) => ({ type: at[`type${n}`].value, value: num(`value${n}`), rolls: num(`rolls${n}`), modified: at[`mod${n}`].checked })) });
});
