"use strict";

const ELEMENTS = [["fire", "Fire"], ["ice", "Ice"], ["earth", "Earth"], ["light", "Light"], ["dark", "Dark"]];
const ROLES = [["warrior", "Warrior"], ["knight", "Knight"], ["assassin", "Thief"], ["ranger", "Ranger"],
  ["mage", "Mage"], ["manauser", "Soul Weaver"]];
const ROLE_LABEL = Object.fromEntries(ROLES);
const ELEMENT_LABEL = Object.fromEntries(ELEMENTS);
const SORT_LABEL = { spd: "Spd", atk: "Atk", hp: "HP", def: "Def", cd: "CD", stars: "★" };
const rankClass = (rank) => rank === "Epic" ? "rank-epic" : rank === "Heroic" ? "rank-heroic" : "rank-low";
const TODO = new Set(["on_other_hero", "in_inventory", "in_storage", "not_scanned", "missing"]);
const BADGE = {
  equipped: "Already equipped", on_other_hero: "On another hero", in_inventory: "In inventory",
  in_storage: "In storage", not_scanned: "Not scanned", missing: "Not in scan", empty: "Nothing planned",
};

const stored = (k, d) => { try { const v = localStorage.getItem("e7ge:" + k); return v === null ? d : JSON.parse(v); } catch { return d; } };
const store = (k, v) => localStorage.setItem("e7ge:" + k, JSON.stringify(v));

const state = {
  overview: null,
  selected: stored("selectedKey", null),
  width: stored("width", 5),
  search: "",
  onlyTodo: stored("onlyTodo", false),
  elements: new Set(stored("elements", [])),
  roles: new Set(stored("roles", [])),
  sort: stored("sort", "todo"),
  sortDesc: stored("sortDesc", true),
  scanPoll: null,
};

const $ = (id) => document.getElementById(id);
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}
function icon(kind, key, title, cls = "icon") {
  if (!key) return "";
  return `<img class="${cls}" src="/icons/${kind}/${encodeURIComponent(key)}.png" alt="" title="${esc(title || "")}" loading="lazy" onerror="this.style.visibility='hidden'">`;
}
function portrait(hero, big) {
  const cls = big ? "portrait big" : "portrait";
  return hero.iconCode ? icon("hero", hero.iconCode, hero.name, cls) : `<span class="${cls}"></span>`;
}

// ---- done ticks (kept in the browser) ----
const doneKey = (hero, slot) => `done:${hero.key}:${slot.slot}:${slot.item ? slot.item.id : ""}`;
const isDone = (hero, slot) => stored(doneKey(hero, slot), false);
function setDone(hero, slot, v) { if (v) store(doneKey(hero, slot), true); else localStorage.removeItem("e7ge:" + doneKey(hero, slot)); }
const remaining = (hero) => hero.slots.filter((s) => TODO.has(s.status) && !isDone(hero, s)).length;

// ---- server calls ----
async function call(url, body, headers) {
  const opts = body === undefined ? undefined
    : { method: "POST", body: typeof body === "string" ? body : JSON.stringify(body), headers: { "Content-Type": "application/json", ...(headers || {}) } };
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}
function showNotice(html) { $("noticeText").innerHTML = html; $("notice").hidden = false; }
$("noticeClose").addEventListener("click", () => { $("notice").hidden = true; });
function showMessage(text) { $("message").textContent = text; $("message").hidden = false; }
function hideMessage() { $("message").hidden = true; }

async function load(url = "/api/overview", body, headers) {
  try {
    const data = await call(url, body, headers);
    hideMessage();
    setOverview(data);
  } catch (err) {
    showMessage(err.message.includes("fetch") ? "Can't reach the app. Is run.bat still running?" : err.message);
  }
}

function setOverview(data) {
  state.overview = data;
  const scan = data.scan;
  $("scanInfo").innerHTML = scan
    ? `${esc(new Date(scan.scannedAt * 1000).toLocaleString())} · ${scan.heroCount} heroes · ${scan.itemCount} items${scan.source && scan.source !== "scanner" ? " · from " + esc(scan.source) : ""}`
    : `<span class="warn">none yet — click Scan gear</span>`;
  $("savePath").innerHTML = data.saveError ? `<span class="warn">${esc(data.saveError)}</span>` : esc(data.savePath || "none");
  $("savePath").title = data.savePath || data.saveError || "";
  $("exportBtn").textContent = data.moveCount ? `Export to Fribbels (${data.moveCount} moved)` : "Export to Fribbels";
  $("exportBtn").classList.toggle("primary", !!data.moveCount);
  if (!data.heroes.some((h) => h.key === state.selected)) {
    const first = data.heroes.find((h) => remaining(h) > 0) || data.heroes[0];
    state.selected = first ? first.key : null;
  }
  render();
}

// ---- hero list ----
function sortValue(hero) {
  switch (state.sort) {
    case "name": return hero.displayName.toLowerCase();
    case "todo": return remaining(hero);
    case "stars": return hero.stars ?? null;
    default: return hero.stats ? hero.stats[state.sort] ?? null : null;
  }
}
function visibleHeroes() {
  const q = state.search.toLowerCase();
  const list = state.overview.heroes.filter((h) =>
    (!q || h.displayName.toLowerCase().includes(q) || h.name.toLowerCase().includes(q))
    && (!state.elements.size || state.elements.has(h.element))
    && (!state.roles.size || state.roles.has(h.role))
    && (!state.onlyTodo || remaining(h) > 0 || h.key === state.selected));
  const dir = state.sortDesc ? -1 : 1;
  return list.sort((a, b) => {
    const va = sortValue(a), vb = sortValue(b);
    if (va === null && vb !== null) return 1;  // unknown values always last
    if (vb === null && va !== null) return -1;
    if (va !== vb && va !== null) return (va < vb ? -1 : 1) * (state.sort === "name" ? -dir : dir);
    return a.displayName.localeCompare(b.displayName);
  });
}

function renderFilters() {
  const btn = (kind, [key, label], set) =>
    `<button type="button" data-kind="${kind}" data-key="${key}" class="${set.has(key) ? "on" : ""}" title="${label}">
      <img src="/icons/${kind}/${key}.png" alt="${label}" onerror="this.replaceWith(Object.assign(document.createElement('span'),{className:'fallback',textContent:'${label}'}))"></button>`;
  $("elementFilter").innerHTML = ELEMENTS.map((e) => btn("element", e, state.elements)).join("");
  $("roleFilter").innerHTML = ROLES.map((r) => btn("class", r, state.roles)).join("");
  $("sortSelect").value = state.sort;
  $("sortDir").textContent = state.sortDesc ? "↓" : "↑";
  $("onlyTodo").checked = state.onlyTodo;
}

function renderList() {
  const ov = state.overview;
  if (!ov) return;
  const heroes = visibleHeroes();
  const todoHeroes = ov.heroes.filter((h) => remaining(h) > 0).length;
  const todoItems = ov.heroes.reduce((n, h) => n + remaining(h), 0);
  $("summary").textContent = `${heroes.length} of ${ov.heroes.length} heroes shown · ${todoHeroes} with gear to move · ${todoItems} items left`;
  $("heroList").innerHTML = heroes.map((h) => {
    const left = remaining(h);
    const pill = left > 0 ? `<span class="pill todo">${left} to equip</span>`
      : h.assigned > 0 ? `<span class="pill done">done</span>`
      : h.hasBuild ? `<span class="pill none">no gear</span>` : "";
    const sub = [icon("element", h.element, ELEMENT_LABEL[h.element]), icon("class", h.role, ROLE_LABEL[h.role]),
      h.stars ? `${h.stars}★` : "", h.nickname ? esc(h.name) : "", h.notScanned ? "not in scan" : ""].filter(Boolean).join(" ");
    let stat = "";
    if (SORT_LABEL[state.sort]) {
      const v = sortValue(h);
      stat = state.sort === "stars" ? `<span class="sort-val">${v === null ? "–" : v + "★"}</span>`
        : `<span class="sort-val"><small>${SORT_LABEL[state.sort]}</small> ${v === null ? "–" : esc(v) + (state.sort === "cd" ? "%" : "")}</span>`;
    }
    return `<li data-key="${esc(h.key)}" class="${h.key === state.selected ? "active" : ""}">
      ${portrait(h)}<span class="who"><span class="name">${esc(h.displayName)}</span><span class="sub">${sub}</span></span>${stat}${pill}</li>`;
  }).join("") || `<li>No heroes match.</li>`;
}

// ---- hero detail ----
function statLine(hero) {
  const s = hero.stats || {};
  const parts = [["Atk", s.atk], ["HP", s.hp], ["Def", s.def], ["Spd", s.spd], ["CC", s.cr, "%"], ["CD", s.cd, "%"], ["Eff", s.eff, "%"], ["Res", s.res, "%"]];
  const shown = parts.filter(([, v]) => v !== null && v !== undefined);
  return shown.length ? `<div class="hero-stats">${shown.map(([k, v, u]) => `<span>${k} <b>${esc(v)}${u || ""}</b></span>`).join("")}</div>` : "";
}

function miniGrid(index, width) {
  const row = Math.floor(index / width);
  if (row > 11 || width > 12) return "";
  let cells = "";
  for (let i = 0; i < (row + 1) * width; i++) cells += `<span class="${i === index ? "hit" : ""}"></span>`;
  return `<div class="mini-grid" style="grid-template-columns: repeat(${width}, 10px)" aria-hidden="true">${cells}</div>`;
}

function findBox(hero, slot) {
  const loc = slot.location;
  if (slot.status === "equipped") return `<div class="find"><div class="note">${esc(hero.displayName)} already wears this in game.</div></div>`;
  const box = (body) => `<div class="find"><div class="find-title">How to find it</div>${body}</div>`;
  if (slot.status === "in_storage") return box(`It's in <b>storage</b>. Move it to your inventory first, then scan again.`);
  if (slot.status === "missing") return box(`It wasn't in your latest scan: sold, extracted, or in storage? Scan again (open storage during the scan to include it).`);
  if (slot.status === "not_scanned" || !loc) return box(`This item has no in-game ID, so its position is unknown. Scan your gear, then re-import it into the optimizer.`);
  const row = Math.floor(loc.index / state.width) + 1;
  const col = (loc.index % state.width) + 1;
  const owner = slot.status === "on_other_hero" ? `<div class="note">Currently worn by <b>${esc(slot.currentOwner)}</b>. Equipping it takes it off them.</div>` : "";
  return box(`<div>Open <b>${esc(hero.displayName)}</b> → <b>${esc(slot.slot)}</b>, then sort the list by</div>
    <div class="big"><b>${esc(loc.sortByLabel)}</b> → row <b>${row}</b>, column <b>${col}</b></div>
    ${miniGrid(loc.index, state.width)}${owner}
    <div class="note">Position ${loc.index + 1} of ${loc.total} ${esc(slot.slot.toLowerCase())}s, as of your last scan.</div>`);
}

function itemBlock(item, sortBy) {
  const subs = item.substats.map((s) => `<li class="${s.type === sortBy ? "sort-stat" : ""}">${esc(s.text)}</li>`).join("");
  return `<div class="item-title">${icon("set", item.setKey, item.set + " set")}${esc(item.set)} · <span class="rank ${rankClass(item.rank)}">${esc(item.rank || "")}</span> <span class="enh">+${esc(item.enhance)}</span>${item.locked ? " 🔒" : ""}</div>
    <div class="item-main">${esc(item.main)}</div><ul class="subs">${subs}</ul>`;
}

function slotCard(hero, slot) {
  const head = (badge, cls) => `<div class="slot-head"><span class="slot-name">${icon("gear", slot.slot.toLowerCase(), slot.slot)}${esc(slot.slot)}</span><span class="badge ${cls}">${badge}</span></div>`;
  const item = slot.item, current = slot.current;
  if (!item) {
    if (!current) return `<section class="slot">${head(hero.hasBuild ? BADGE.empty : "Empty", "empty")}</section>`;
    return `<section class="slot ${rankClass(current.rank)}">${head(hero.hasBuild ? BADGE.empty : "Wearing now", "current")}${itemBlock(current, null)}</section>`;
  }
  const todo = TODO.has(slot.status);
  const done = todo && isDone(hero, slot);
  const sortBy = slot.location && todo ? slot.location.sortBy : null;
  const now = todo && current && current.ingameId !== item.ingameId
    ? `<div class="now">Wearing now: ${icon("set", current.setKey, current.set)} ${esc(current.set)} · <span class="rank ${rankClass(current.rank)}">${esc(current.rank || "")}</span> +${esc(current.enhance)} · ${esc(current.main)}</div>` : "";
  return `<section class="slot ${rankClass(item.rank)} ${done ? "done" : ""}">${head(BADGE[slot.status] || esc(slot.status), esc(slot.status))}
    ${itemBlock(item, sortBy)}${findBox(hero, slot)}${now}
    ${todo ? `<label class="done-toggle"><input type="checkbox" data-slot="${esc(slot.slot)}" ${done ? "checked" : ""}> Done in game</label>` : ""}</section>`;
}

function heroTools(hero) {
  const parts = [];
  if (hero.unitId && state.overview.scan) {
    parts.push(`<label>Nickname <input id="nicknameInput" type="text" maxlength="40" placeholder="${esc(hero.name)}" value="${esc(hero.nickname || "")}"></label>`);
  }
  if (hero.unitId && state.overview.scan && (state.overview.savePath || hero.linkOptions.length)) {
    const opts = [`<option value="">— no optimizer build —</option>`]
      .concat(hero.linkOptions.map((o) => `<option value="${esc(o.heroId)}" ${o.heroId === hero.heroId ? "selected" : ""}>${esc(o.name)} (optimizer)</option>`));
    parts.push(`<label>Optimizer build <select id="linkSelect">${opts.join("")}</select></label>`);
  }
  if (hero.heroId && hero.assigned > 0 && !hero.movedTo) {
    const targets = (state.overview.optimizerHeroes || []).filter((o) => o.heroId !== hero.heroId);
    parts.push(`<label>Move build to <select id="moveSelect"><option value="">— keep on this hero —</option>${
      targets.map((o) => `<option value="${esc(o.heroId)}">${esc(o.label)}${o.label !== o.name ? ` (${esc(o.name)})` : ""}</option>`).join("")}</select></label>`);
  }
  return parts.length ? `<div class="hero-tools">${parts.join("")}</div>` : "";
}

function renderDetail() {
  const ov = state.overview;
  const hero = ov && ov.heroes.find((h) => h.key === state.selected);
  if (!hero) return;
  const todo = hero.slots.filter((s) => TODO.has(s.status));
  const left = remaining(hero);
  const meta = [icon("element", hero.element, ELEMENT_LABEL[hero.element]), ELEMENT_LABEL[hero.element] || "",
    icon("class", hero.role, ROLE_LABEL[hero.role]), ROLE_LABEL[hero.role] || "", hero.stars ? `${hero.stars}★` : "",
    hero.nickname || hero.duplicate ? `<span>${esc(hero.name)}${hero.unitId ? ` · in-game ID ${esc(hero.unitId)}` : ""}</span>` : ""].filter(Boolean).join(" ");
  let note = "";
  if (hero.movedFrom) note += `<div class="move-note">Build moved here from <b>${esc(hero.movedFrom)}</b>. It goes into Fribbels when you export.<button type="button" data-undo="${esc(hero.heroId)}">Undo</button></div>`;
  if (hero.movedTo) note += `<div class="move-note">This hero's build was moved to <b>${esc(hero.movedTo)}</b>.<button type="button" data-undo="${esc(hero.heroId)}">Undo</button></div>`;
  if (hero.notScanned) note += `<div class="note-box">This optimizer hero wasn't found in your scan, so what it wears now is unknown. If you own it, pick it from the scanned heroes' <b>Optimizer build</b> list.</div>`;
  else if (!hero.hasBuild && ov.scan) note += `<div class="note-box">No optimizer build linked${ov.savePath ? "" : " (no optimizer save loaded)"}: showing what this hero wears now.</div>`;
  const progress = !hero.hasBuild ? "" : todo.length === 0 ? "Everything the optimizer planned is already on this hero." : `${todo.length - left} of ${todo.length} items equipped`;
  $("detail").innerHTML = `
    <div class="hero-head">${portrait(hero, true)}<div><h1>${esc(hero.displayName)}</h1><div class="hero-meta">${meta}</div></div></div>
    ${heroTools(hero)}${statLine(hero)}${note}<div class="progress">${progress}</div>
    <div class="slots">${hero.slots.map((s) => slotCard(hero, s)).join("")}</div>`;
}

function render() { renderFilters(); renderList(); renderDetail(); }
const selectedHero = () => state.overview.heroes.find((h) => h.key === state.selected);

// ---- events ----
$("heroList").addEventListener("click", (e) => {
  const li = e.target.closest("li[data-key]");
  if (!li) return;
  state.selected = li.dataset.key;
  store("selectedKey", state.selected);
  renderList(); renderDetail();
});
for (const id of ["elementFilter", "roleFilter"]) {
  $(id).addEventListener("click", (e) => {
    const b = e.target.closest("button[data-key]");
    if (!b) return;
    const set = b.dataset.kind === "element" ? state.elements : state.roles;
    if (set.has(b.dataset.key)) set.delete(b.dataset.key); else set.add(b.dataset.key);
    store("elements", [...state.elements]); store("roles", [...state.roles]);
    renderFilters(); renderList();
  });
}
$("sortSelect").addEventListener("change", (e) => {
  state.sort = e.target.value;
  state.sortDesc = state.sort !== "name";
  store("sort", state.sort); store("sortDesc", state.sortDesc);
  renderFilters(); renderList();
});
$("sortDir").addEventListener("click", () => { state.sortDesc = !state.sortDesc; store("sortDesc", state.sortDesc); renderFilters(); renderList(); });
$("search").addEventListener("input", (e) => { state.search = e.target.value; renderList(); });
$("onlyTodo").addEventListener("change", (e) => { state.onlyTodo = e.target.checked; store("onlyTodo", state.onlyTodo); renderList(); });
$("widthInput").value = state.width;
$("widthInput").addEventListener("input", (e) => {
  const w = parseInt(e.target.value, 10);
  if (w >= 1 && w <= 20) { state.width = w; store("width", w); renderDetail(); }
});
$("detail").addEventListener("change", async (e) => {
  const hero = selectedHero();
  if (e.target.matches("input[data-slot]")) {
    setDone(hero, hero.slots.find((s) => s.slot === e.target.dataset.slot), e.target.checked);
    renderList(); renderDetail();
  } else if (e.target.id === "nicknameInput") {
    await load("/api/settings", { nickname: { unitId: hero.unitId, name: e.target.value } });
  } else if (e.target.id === "moveSelect" && e.target.value) {
    await load("/api/settings", { move: { fromHeroId: hero.heroId, toHeroId: e.target.value } });
  } else if (e.target.id === "linkSelect") {
    await load("/api/settings", { link: { unitId: hero.unitId, heroId: e.target.value || null, previousHeroId: hero.heroId } });
  }
});
$("detail").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-undo]");
  if (b) load("/api/settings", { undoMove: { heroId: b.dataset.undo } });
});
$("detail").addEventListener("keydown", (e) => { if (e.target.id === "nicknameInput" && e.key === "Enter") e.target.blur(); });
$("reloadBtn").addEventListener("click", () => load());
$("fileInput").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (file) await load("/api/upload", await file.text(), { "X-File-Name": file.name });
  e.target.value = "";
});

// ---- Fribbels: export and open ----
$("exportBtn").addEventListener("click", async () => {
  try {
    const r = await call("/api/export/fribbels-save", {});
    showNotice(`Saved <code>${esc(r.path)}</code> (${r.heroes} heroes, ${r.items} items${r.moves ? `, ${r.moves} moved build${r.moves > 1 ? "s" : ""}` : ""}).
      In Fribbels: <b>Importer</b> tab → <b>Save / Load optimizer data</b> → <b>Load data</b>, and pick this file. Moved builds disappear from this app by themselves once Fribbels has them.`);
  } catch (err) { showMessage(err.message); }
});
async function openFribbels(path) {
  const res = await fetch("/api/fribbels/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(path ? { path } : {}) });
  const data = await res.json().catch(() => ({}));
  if (res.ok) { $("fribbelsDialog").close(); showNotice(`Starting Fribbels (<code>${esc(data.started)}</code>)…`); return; }
  if (!path) {
    $("fribbelsWhy").textContent = data.error + (data.looked && data.looked.length ? " Looked in: " + data.looked.join(", ") : "");
    $("fribbelsError").textContent = "";
    $("fribbelsDialog").showModal();
  } else {
    $("fribbelsError").textContent = data.error || "That didn't work.";
  }
}
$("openFribbelsBtn").addEventListener("click", () => openFribbels());
$("fribbelsPathBtn").addEventListener("click", () => {
  $("fribbelsWhy").textContent = "Set or change where Fribbels' optimizer is installed.";
  $("fribbelsError").textContent = "";
  $("fribbelsDialog").showModal();
});
$("fribbelsForm").addEventListener("submit", (e) => { e.preventDefault(); openFribbels($("fribbelsPathInput").value); });

// ---- scanning ----
function renderScan(st) {
  const capturing = st.state === "capturing", decoding = st.state === "decoding";
  $("scanStart").hidden = capturing || decoding;
  $("scanStop").hidden = !capturing;
  $("scanCancel").hidden = !capturing;
  const el = $("scanStatus");
  el.className = "scan-status " + (st.state === "error" ? "error" : st.state === "done" ? "done" : "");
  el.textContent = capturing ? `Scanning… ${st.packets} packets captured. Open Epic Seven and load into the lobby, then click Stop scan.`
    : st.message || "";
}
async function pollScan() {
  try {
    const st = await call("/api/scan/status");
    renderScan(st);
    if (st.state === "capturing" || st.state === "decoding") return;
    clearInterval(state.scanPoll); state.scanPoll = null;
    if (st.state === "done") load();
  } catch { /* keep polling */ }
}
function startPolling() { if (!state.scanPoll) state.scanPoll = setInterval(pollScan, 1000); pollScan(); }
async function scanAction(url) {
  try { renderScan(await call(url, {})); startPolling(); }
  catch (err) { renderScan({ state: "error", message: err.message }); }
}
$("scanBtn").addEventListener("click", () => { $("scanDialog").showModal(); pollScan(); });
$("scanStart").addEventListener("click", () => scanAction("/api/scan/start"));
$("scanStop").addEventListener("click", () => scanAction("/api/scan/stop"));
$("scanCancel").addEventListener("click", () => scanAction("/api/scan/cancel"));
$("gearTxtInput").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  try {
    setOverview(await call("/api/scan/import", await file.text()));
    renderScan({ state: "done", message: "Imported " + file.name + "." });
  } catch (err) { renderScan({ state: "error", message: err.message }); }
});

load();
// Pick up new optimizer saves automatically (the server only re-reads the file when it changed).
setInterval(() => {
  const typing = document.activeElement && document.activeElement.closest("#detail") && document.activeElement.matches("input[type=text], select");
  if (!document.hidden && state.overview && !$("scanDialog").open && !$("fribbelsDialog").open && !typing) load();
}, 5000);
