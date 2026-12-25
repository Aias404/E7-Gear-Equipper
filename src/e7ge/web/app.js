"use strict";

const ELEMENTS = [["fire", "Fire"], ["ice", "Ice"], ["earth", "Earth"], ["light", "Light"], ["dark", "Dark"]];
const ROLES = [["warrior", "Warrior"], ["knight", "Knight"], ["assassin", "Thief"], ["ranger", "Ranger"],
  ["mage", "Mage"], ["manauser", "Soul Weaver"]];
const ROLE_LABEL = Object.fromEntries(ROLES);
const ELEMENT_LABEL = Object.fromEntries(ELEMENTS);
const SORT_LABEL = { spd: "Spd", atk: "Atk", hp: "HP", def: "Def", cd: "CD", stars: "★", reforge: "Reforge", rank: "Rank" };
const ASCENDING_SORTS = new Set(["name", "rank"]); // "↓" means A to Z / rank 1 first
const rankClass = (rank) => rank === "Epic" ? "rank-epic" : rank === "Heroic" ? "rank-heroic" : "rank-low";
const TODO = new Set(["on_other_hero", "in_inventory", "in_storage", "not_scanned", "missing"]);
const BADGE_TIP = {
  equipped: "The hero already wears this item in game. Nothing to do.",
  on_other_hero: "Another hero wears this item now. Equipping it takes it off them.",
  in_inventory: "Nobody wears this item; it's in your inventory.",
  in_storage: "This item is in storage. Move it to your inventory in game first, then load your gear again.",
  not_scanned: "This item has no in-game ID (entered by hand or from screenshots), so the app can't find it. Re-import your gear into Fribbels.",
  missing: "Fribbels has this item, but your latest gear load doesn't: sold, extracted, or in storage?",
  empty: "Fribbels' build has no item for this slot.",
};
const BADGE = {
  equipped: "Already equipped", on_other_hero: "On another hero", in_inventory: "In inventory",
  in_storage: "In storage", not_scanned: "Not scanned", missing: "Not in scan", empty: "Nothing planned",
};

const stored = (k, d) => { try { const v = localStorage.getItem("e7ge:" + k); return v === null ? d : JSON.parse(v); } catch { return d; } };
const store = (k, v) => localStorage.setItem("e7ge:" + k, JSON.stringify(v));

const state = {
  overview: null,
  starting: false, // a Start/Equip/Resume request is on its way (preparing can take seconds)
  selected: stored("selectedKey", null),
  width: stored("width", 5),
  search: "",
  onlyTodo: stored("onlyTodo", false),
  elements: new Set(stored("elements", [])),
  roles: new Set(stored("roles", [])),
  sort: stored("sort", "todo"),
  sortDesc: stored("sortDesc", true),
  scanPoll: null,
  auto: null, // last /api/auto/status
  route: { page: "hero", key: null },
  open: new Set(), // <details> the user opened (their data-open), kept through the page's redraws
  pick: { search: "", newSearch: "", elements: new Set(), roles: new Set() },
  gameHeroes: null,
  reading: null, // last gear-list read: { key, busy | result + at | error }
  watch: null, // watch mode: { key, running, seq, frameSeq, result, error, readMs }
  equip: null, // equipping one hero: { key, running, seq, frameSeq, st }
  fleet: null, // equipping several heroes: { running, seq, st }
  fleetOff: new Set(stored("fleetOff", [])), // heroes unticked on the "Equip several heroes" page
  setup: null, // the hero setup on the Rank and setup page, and what can be chosen (server.py: hero_setup)
  saving: Promise.resolve(), // the last change made there
  rankSearch: "",
  opt: null, // the Optimize page: { heroId, form, result, busy, error, pick, fromFribbels, own, filter }
  many: null, // the last search on the "Optimize several heroes" page: { rows, busy, stale, losers, error, ctl }
  manyOn: new Set(stored("manyOn", [])), // optimizer heroes ticked there
  shop: null, // refreshing the Secret Shop: { running, seq, st }
  shopWant: new Set(stored("shopWant", ["covenant", "mystic"])), // items ticked on the shop page
  shopBudget: stored("shopBudget", 90), // skystones to spend per run
  reforgeWorn: stored("reforgeWorn", false), // "Gear to reforge" page: gear worn now instead of the planned builds
  reforgeSort: stored("reforgeSort", "rank"), // "rank" (Fribbels' hero rank) or "most"
  reforgeHidden: new Set(stored("reforgeHidden", [])), // heroes left off the reforge list
  reforgeShowHidden: false,
  reforgeLimit: 15, // rows shown; "Show more" adds REFORGE_PAGE
  enhance: null, // the Enhance page's list: { key, result, busy, error }
  enhanceGoal: stored("enhanceGoal", 80), // score a piece should reach at +15
  enhanceRole: stored("enhanceRole", ""), // "" = the kind of hero each piece suits best
  enhanceLimit: 15,
};

const HERO_PAGES = ["hero", "move"], OPT_PAGES = ["ranks", "optimize", "optimize-several"], UPGRADE_PAGES = ["reforge", "enhance"];
const KEY_PAGES = [...HERO_PAGES, "ranks", "optimize"]; // their address holds a hero's key
const $ = (id) => document.getElementById(id);
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}
function icon(kind, key, title, cls = "icon") {
  if (!key) return "";
  return `<img class="${cls}" src="/icons/${kind}/${encodeURIComponent(key)}.png" alt="" title="${esc(title || "")}" loading="lazy" onerror="this.style.visibility='hidden'">`;
}
// The game's own pictures (pictures.py). Decoration only: one that can't be had leaves no gap, and isn't asked for
// again on every redraw.
const noPicture = new Map(); // address -> when it failed; asked for again after 5 minutes, like the server does
function picture(kind, key, cls = "") {
  const src = `/icons/${kind}/${encodeURIComponent(key || "")}.png`;
  return !key || Date.now() - noPicture.get(src) < 300000 ? "" : `<img class="${kind}-pic ${cls}" src="${src}" alt="" ${kind === "artifact" || kind === "banner" ? `loading="lazy"` : ""} decoding="sync" data-picture>`; // sync: no blink when the page redraws
}
document.addEventListener("error", (e) => {
  if (!e.target.matches || !e.target.matches("img[data-picture]")) return;
  noPicture.set(e.target.getAttribute("src"), Date.now());
  const figure = e.target.matches("#stage .art-pic");
  e.target.remove();
  if (figure) document.body.classList.remove("with-figure");
}, true);
const STAT_KEY = { Atk: "atk", HP: "hp", Def: "def", Spd: "spd", CC: "cr", CD: "cd", Eff: "eff", Res: "res" };
const statName = (label) => `${picture("stat", STAT_KEY[label])}${label}`;
// How a run ended: Ras is happy, Mercedes is shocked.
const emote = (st) => picture("emote", { finished: "done", stopped: "stopped" }[st.state]);
const pageHead = (title, text = "") => `<header class="page-head"><h1>${title}</h1>${text ? `<p>${text}</p>` : ""}</header>`;
// A hero on a card: the game's banner of it (everyone's face is at the same place). The portrait only shows without it (style.css).
const face = (hero, big) => picture("banner", hero.iconCode) + portrait(hero, big);
const elClass = (hero) => `el-${esc(hero.element || "none")}`;

function portrait(hero, big) {
  const cls = big ? "portrait big" : "portrait";
  const initials = `<span class="${cls} initials el-${esc(hero.element || "none")}" aria-hidden="true">${esc(initialsOf(hero.displayName || hero.name))}</span>`;
  if (!hero.iconCode) return initials;
  return `<span class="portrait-wrap${big ? " big" : ""}">${initials}${icon("hero", hero.iconCode, hero.name, cls)}</span>`;
}
function initialsOf(name) {
  const words = String(name || "?").replace(/#\d+/g, "").trim().split(/\s+/).filter((w) => /^[A-Za-z0-9]/.test(w));
  return ((words[0] || "?")[0] + (words.length > 1 ? words[words.length - 1][0] : "")).toUpperCase();
}

// ---- done ticks (kept in the browser) ----
const doneKey = (hero, slot) => `done:${hero.key}:${slot.slot}:${slot.item ? slot.item.id : ""}`;
const isDone = (hero, slot) => stored(doneKey(hero, slot), false);
function setDone(hero, slot, v) { if (v) store(doneKey(hero, slot), true); else localStorage.removeItem("e7ge:" + doneKey(hero, slot)); }
const remaining = (hero) => hero.slots.filter((s) => TODO.has(s.status) && !isDone(hero, s)).length;
// builds with fewer than 6 planned pieces in Fribbels are left out of the "to equip" counts (user, 2026-12-05)
const complete = (hero) => hero.slots.length === 6 && hero.slots.every((s) => s.status !== "empty");
const leftToDo = (hero) => (complete(hero) ? remaining(hero) : 0);

// Six squares laid out like the game's gear (Weapon/Helmet/Armor left, Necklace/Ring/Boots right).
const PIP = { equipped: "on", empty: "none" };
const PIP_TIP = { on: "on", todo: "to equip", ticked: "ticked done", warn: "can't be equipped yet", none: "nothing planned" };
function pipState(hero, s) {
  if (PIP[s.status]) return PIP[s.status];
  if (s.status === "in_storage" || s.status === "missing" || s.status === "not_scanned") return "warn";
  return isDone(hero, s) ? "ticked" : "todo";
}
function slotPips(hero, big) {
  if (!hero.hasBuild || !hero.slots.some((s) => s.item)) return "";
  const pips = hero.slots.map((s) => { const st = pipState(hero, s); return `<span class="pip ${st}"></span>`; }).join("");
  let tip = hero.slots.map((s) => `${s.slot}: ${PIP_TIP[pipState(hero, s)]}`).join(", ") + ".";
  if (!complete(hero) && remaining(hero) > 0) tip += " The build in Fribbels has fewer than 6 pieces, so it's left out of the counts and of Equip several heroes. Equip on the hero's page still works.";
  return `<span class="pips${big ? " big" : ""}" title="${esc(tip)}">${pips}</span>`;
}
// An item the way the game draws it: a square in the rank's colour with the set's icon and the enhance level.
function tile(item) {
  return `<span class="tile ${rankClass(item.rank)}" title="${esc(`${item.rank || ""} ${item.set || ""} set, +${item.enhance}`)}">${icon("set", item.setKey, "")}<b>+${esc(item.enhance)}</b></span>`;
}

// ---- server calls ----
async function call(url, body, headers) {
  const opts = body === undefined ? undefined
    : { method: "POST", body: typeof body === "string" ? body : JSON.stringify(body), headers: { "Content-Type": "application/json", ...(headers || {}) } };
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}
// what a notice says about the export; nothing without a Fribbels save
const exportTip = (text) => state.overview.savePath ? text : "";
let noticeAt = ""; // the page a notice belongs to: it goes away with it
function showNotice(html) { $("noticeText").innerHTML = html; $("notice").hidden = false; noticeAt = location.hash; }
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
  const before = state.overview && state.overview.heroes.find((h) => h.key === state.selected);
  state.overview = data;
  const scan = data.scan;
  const when = scan ? whenText(scan.scannedAt) : "";
  $("scanInfo").innerHTML = data.saveError ? `<span class="warn">Can't read the Fribbels save</span>` : scan ? `Gear loaded ${esc(when)}` : `<span class="warn">No gear yet: start Epic Seven</span>`;
  $("gearStatus").title = data.saveError ? `${data.saveError}. Your builds come from the app's last copy, if it has one. Click to pick another file.` : scan
    ? `Your gear and heroes as the app last read them from the game: ${scan.heroCount} heroes and ${scan.itemCount} items. Click to load them again.`
    : "The app hasn't read your gear from the game yet. Start Epic Seven while the app is open.";
  $("gearFacts").innerHTML = scan
    ? `<b>${scan.heroCount}</b> heroes and <b>${scan.itemCount}</b> items, loaded ${esc(when)}${scan.source && scan.source !== "scanner" ? ` from ${esc(scan.source)}` : ""}`
    : "Nothing loaded yet. Start Epic Seven while the app is open.";
  $("buildFacts").innerHTML = data.saveError ? `<span class="warn">${esc(data.saveError)}</span>`
    : data.savePath ? `Reading <b title="${esc(data.savePath)}">${esc(data.savePath.split(/[\\/]/).pop())}</b>` : data.heroes.some((h) => h.heroId) ? "No Fribbels save: the plan is kept in this app." : "No Fribbels save loaded.";
  fillPath("savePathInput", data.savePathSetting || data.savePath || "");
  fillPath("exePathInput", data.fribbelsExe || "");
  const pending = (data.moveCount || 0) + (data.keepCount || 0) + (data.setupCount || 0) + (data.buildCount || 0) + (data.rankChanged ? 1 : 0), n = (count, one, many) => `${count} ${count === 1 ? one : many}`;
  const waiting = [data.moveCount ? n(data.moveCount, "moved build", "moved builds") : "",
    data.keepCount ? n(data.keepCount, "piece chosen in this app", "pieces chosen in this app") : "",
    data.setupCount ? n(data.setupCount, "hero setup", "hero setups") : "",
    data.buildCount ? n(data.buildCount, "saved build", "saved builds") : "", data.rankChanged ? "the new rank order" : ""].filter(Boolean);
  $("exportFacts").textContent = pending ? waiting.join(", ").replace(/, ([^,]*)$/, " and $1")
    + ` ${pending === 1 ? "isn't" : "aren't"} in Fribbels yet.` : "Nothing waiting to be exported.";
  $("exportBtn").classList.toggle("primary", pending > 0);
  setCount("syncBadge", pending, "Changes made here that aren't in Fribbels yet");
  setCount("severalBadge", (data.toChange || []).length, "Heroes with planned gear to put on");
  renderUpdateButton(data.update);
  if (!data.heroes.some((h) => h.key === state.selected)) {
    // A hero's key changes when the first gear load finds it in the game: stay on that hero.
    const same = before && before.heroId && data.heroes.find((h) => h.heroId === before.heroId);
    const first = same || data.heroes.find((h) => leftToDo(h) > 0) || data.heroes[0];
    state.selected = first ? first.key : null;
    if (KEY_PAGES.includes(state.route.page) && state.selected) {
      state.route = { page: same || OPT_PAGES.includes(state.route.page) ? state.route.page : "hero", key: state.selected };
      history.replaceState(null, "", `#/${state.route.page}/${encodeURIComponent(state.selected)}`);
    }
  }
  if (state.route.page === "hero" && !state.route.key && state.selected) {
    history.replaceState(null, "", "#/hero/" + encodeURIComponent(state.selected));
    state.route.key = state.selected;
  }
  render();
}

function setCount(id, count, title) {
  $(id).hidden = !count; $(id).textContent = count || ""; $(id).title = title;
}
// A path field on the Sync page: filled when the app's value changes, so a refresh never undoes typing.
function fillPath(id, value) {
  const el = $(id);
  if (el.dataset.was !== value) { el.value = value; el.dataset.was = value; }
}

// "today 20:51", "yesterday 09:12" or a date: when the gear was last loaded
function whenText(t) {
  const d = new Date(t * 1000), now = new Date();
  const time = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const days = Math.round((new Date(now.toDateString()) - new Date(d.toDateString())) / 864e5);
  return days === 0 ? `today ${time}` : days === 1 ? `yesterday ${time}` : `${d.toLocaleDateString()} ${time}`;
}

// ---- hero list ----
function sortValue(hero) {
  switch (state.sort) {
    case "name": return hero.displayName.toLowerCase();
    case "todo": return leftToDo(hero);
    case "stars": return hero.stars ?? null;
    case "reforge": return hero.toReforge;
    case "rank": return hero.rank ?? null;
    default: return hero.stats ? hero.stats[state.sort] ?? null : null;
  }
}
function visibleHeroes() {
  const q = state.search.toLowerCase();
  const list = state.overview.heroes.filter((h) =>
    (!q || h.displayName.toLowerCase().includes(q) || h.name.toLowerCase().includes(q))
    && (!state.elements.size || state.elements.has(h.element))
    && (!state.roles.size || state.roles.has(h.role))
    && (!state.onlyTodo || leftToDo(h) > 0 || h.key === state.selected));
  const dir = state.sortDesc ? -1 : 1;
  return list.sort((a, b) => {
    const va = sortValue(a), vb = sortValue(b);
    if (va === null && vb !== null) return 1;  // unknown values always last
    if (vb === null && va !== null) return -1;
    if (va !== vb && va !== null) return (va < vb ? -1 : 1) * (ASCENDING_SORTS.has(state.sort) ? -dir : dir);
    return a.displayName.localeCompare(b.displayName);
  });
}

function renderFilters() {
  const btn = (kind, [key, label], set) =>
    `<button type="button" data-kind="${kind}" data-key="${key}" class="${set.has(key) ? "on" : ""}" title="${set.has(key) ? `Showing ${label} heroes. Click to stop filtering by ${label}.` : `Show only ${label} heroes (click more icons to add them)`}">
      <img src="/icons/${kind}/${key}.png" alt="${label}" onerror="this.replaceWith(Object.assign(document.createElement('span'),{className:'fallback',textContent:'${label}'}))"></button>`;
  $("elementFilter").innerHTML = ELEMENTS.map((e) => btn("element", e, state.elements)).join("");
  $("roleFilter").innerHTML = ROLES.map((r) => btn("class", r, state.roles)).join("");
  $("elementFilter").classList.toggle("active", state.elements.size > 0);
  $("roleFilter").classList.toggle("active", state.roles.size > 0);
  $("sortSelect").value = state.sort;
  $("sortDir").textContent = state.sortDesc ? "↓" : "↑";
  $("sortDir").title = state.sort === "name"
    ? (state.sortDesc ? "A to Z. Click for Z to A." : "Z to A. Click for A to Z.")
    : state.sort === "rank" ? (state.sortDesc ? "Fribbels' rank 1 first. Click for the last rank first." : "Last rank first. Click for rank 1 first.")
    : (state.sortDesc ? "Highest first. Click for lowest first." : "Lowest first. Click for highest first.");
  $("onlyTodo").checked = state.onlyTodo;
}

function renderList() {
  const ov = state.overview;
  if (!ov) return;
  const heroes = visibleHeroes();
  const todoHeroes = ov.heroes.filter((h) => leftToDo(h) > 0).length;
  const todoItems = ov.heroes.reduce((n, h) => n + leftToDo(h), 0);
  $("summary").textContent = (heroes.length === ov.heroes.length ? `${heroes.length} heroes` : `${heroes.length} of ${ov.heroes.length} heroes`)
    + (todoItems ? `, ${todoItems} item${todoItems === 1 ? "" : "s"} to equip on ${todoHeroes}` : ", nothing left to equip");
  put($("heroList"), heroes.map((h) => {
    const left = leftToDo(h);
    const pill = left > 0 ? `<span class="left" title="${left} planned item${left === 1 ? "" : "s"} still to put on this hero in game">${left}</span>`
      : h.hasBuild && !h.assigned ? `<span class="none" title="The Fribbels build has no gear assigned">no gear</span>` : ""; // the squares show the rest
    const sub = [icon("element", h.element, ELEMENT_LABEL[h.element]), icon("class", h.role, ROLE_LABEL[h.role]),
      h.stars ? `${h.stars}★` : "", h.nickname ? esc(h.name) : "", h.notScanned ? `<span title="This optimizer hero wasn't found in your latest gear load">not in scan</span>` : ""].filter(Boolean).join(" ");
    let stat = "";
    if (SORT_LABEL[state.sort]) {
      const v = sortValue(h);
      stat = state.sort === "stars" ? `<span class="sort-val">${v === null ? "–" : v + "★"}</span>`
        : state.sort === "rank" ? `<span class="sort-val" title="Rank: the place on the Optimizer tab">${v === null ? "–" : "#" + v}</span>`
        : `<span class="sort-val"><small>${SORT_LABEL[state.sort]}</small> ${v === null ? "–" : esc(v) + (state.sort === "cd" ? "%" : "")}</span>`;
    }
    return `<li data-key="${esc(h.key)}" class="hero-card ${elClass(h)}${h.key === state.selected ? " active" : ""}">
      ${face(h)}<span class="who"><span class="name">${esc(h.displayName)}</span><span class="sub">${sub}</span></span>${stat}<span class="row-end">${slotPips(h)}${pill}</span></li>`;
  }).join("") || `<li class="list-empty">No heroes match. Clear the search or the filters above.</li>`);
}

// ---- hero detail ----
function statLine(hero) {
  const s = hero.stats || {};
  const parts = [["Atk", s.atk], ["HP", s.hp], ["Def", s.def], ["Spd", s.spd], ["CC", s.cr, "%"], ["CD", s.cd, "%"], ["Eff", s.eff, "%"], ["Res", s.res, "%"]];
  const shown = parts.filter(([, v]) => v !== null && v !== undefined);
  return shown.length ? `<div class="hero-stats" title="${hero.ownStats ? "This build's stats, worked out by the app with the gear as it is now (not reforged yet)" : "The optimizer build's stats"}">${shown.map(([k, v, u]) => `<span class="stat"><span class="k">${statName(k)}</span> <b>${esc(v)}${u || ""}</b></span>`).join("")}</div>` : "";
}

function miniGrid(index, width) {
  const row = Math.floor(index / width);
  if (row > 11 || width > 12) return "";
  let cells = "";
  for (let i = 0; i < (row + 1) * width; i++) cells += `<span class="${i === index ? "hit" : ""}"></span>`;
  return `<div class="mini-grid" style="grid-template-columns: repeat(${width}, 8px)" aria-hidden="true">${cells}</div>`;
}

function findBox(hero, slot) {
  const loc = slot.location;
  if (slot.status === "equipped") return "";
  const box = (body) => `<div class="find">${body}</div>`;
  if (slot.status === "in_storage") return box(`In <b>storage</b>: move it to the inventory, then reload gear.`);
  if (slot.status === "missing") return box(`Not in your gear: sold, extracted or in storage?`);
  if (slot.status === "not_scanned" || !loc) return box(`No in-game ID: re-import your gear into Fribbels.`);
  const row = Math.floor(loc.index / state.width) + 1;
  const col = (loc.index % state.width) + 1;
  const owner = slot.status === "on_other_hero" ? `<div class="note">Worn by <b>${esc(slot.currentOwner)}</b></div>` : "";
  return box(`${miniGrid(loc.index, state.width)}<div title="In the game's Manage Equipment, ${esc(slot.slot)} tab: set Substat 1 to ${esc(loc.sortByLabel)}. The item is then at position ${loc.index + 1} of ${loc.total}, as of your last gear load.">Sort by <b>${esc(loc.sortByLabel)}</b><br>row <b>${row}</b>, column <b>${col}</b>${owner}</div>`);
}

// Two curved arrows, like the game's mark on a substat changed with a Modification (drawn here, not Fribbels' icon).
const MODIFIED_ICON = `<svg class="mod-icon" viewBox="0 0 16 16" aria-hidden="true"><path d="M13.5 6.5A5.6 5.6 0 0 0 3.2 4.6M2.5 9.5a5.6 5.6 0 0 0 10.3 1.9" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><path d="M3.9 1.4 2.9 5.3l3.9.6M12.1 14.6l1-3.9-3.9-.6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const MODIFIED_TIP = "Changed in game with a Modification. Only one substat per item can be changed, so this item can't get another one.";
const SORT_TIP = "Sort the in-game list by this stat to find the item quickest";

function substatLine(s, sortBy) {
  if (s.swap) return `<li class="modified" title="This build counts on changing ${esc(s.text)} with a modification gem. The new value is what the gem setting of the search counts on."><s>${esc(s.text)}</s> ${esc(s.swap)}${MODIFIED_ICON}</li>`;
  const cls = [s.type === sortBy ? "sort-stat" : "", s.modified ? "modified" : ""].filter(Boolean).join(" ");
  const tip = [s.modified ? MODIFIED_TIP : "", s.type === sortBy ? SORT_TIP : ""].filter(Boolean).join(" ");
  return `<li${cls ? ` class="${cls}"` : ""}${tip ? ` title="${esc(tip)}"` : ""}>${esc(s.text)}${s.modified ? MODIFIED_ICON : ""}</li>`;
}

function itemBlock(item, sortBy) {
  const subs = item.substats.map((s) => substatLine(s, sortBy)).join("");
  return `<div class="item">${tile(item)}<div class="item-text"><div class="item-title"><span class="rank ${rankClass(item.rank)}">${esc(item.rank || "")}</span> ${esc(item.set)}${item.locked ? " 🔒" : ""}${reforgeTag(item)}</div>
    <div class="item-main" title="Main stat">${esc(item.main)}${scoreOf(item)}</div></div><ul class="subs">${subs}</ul></div>`;
}

const scoreText = (item) => item.score + (item.reforgedScore ? ` → ${item.reforgedScore}` : "");
const scoreOf = (item) => `<span class="score" title="Equipment Score, as the game shows it${item.reforgedScore ? `: ${item.score} now, ${item.reforgedScore} once reforged` : ""}">${scoreText(item)}</span>`;

// gear to reforge (overview.py: item "needs"); the game only reforges gear at +15 (user 2026-12-07)
const needsReforge = (item) => !!(item && item.needs && item.needs.includes("reforge"));
const canReforge = (item) => needsReforge(item) && item.enhance >= 15;
function reforgeTag(item) {
  // only gear the game can reforge now (+15); no tag below +15 (user 2026-12-07)
  if (!canReforge(item)) return "";
  return ` <span class="tag reforge" title="Level 85 gear at +15: reforge it in game to raise every stat (it becomes level 90)">Reforge</span>`;
}

function slotCard(hero, slot) {
  const head = (badge, cls) => `<div class="slot-head"><span class="slot-name">${icon("gear", slot.slot.toLowerCase(), slot.slot)}${esc(slot.slot)}</span><span class="badge ${cls}" title="${esc(BADGE_TIP[slot.status] || "")}">${badge}</span></div>`;
  const item = slot.item, current = slot.current;
  if (!item) {
    if (!current) return `<section class="slot bare">${head(hero.hasBuild ? BADGE.empty : "Empty", "empty")}</section>`;
    return `<section class="slot">${head(hero.hasBuild ? BADGE.empty : "Wearing now", "current")}${itemBlock(current, null)}</section>`;
  }
  const todo = TODO.has(slot.status);
  const done = todo && isDone(hero, slot);
  const sortBy = slot.location && todo ? slot.location.sortBy : null;
  const now = keepable(hero, slot)
    ? `<div class="now"><span>Wears <span class="rank ${rankClass(current.rank)}">${esc(current.rank || "")}</span> ${esc(current.set)} +${esc(current.enhance)}, ${esc(current.main)}</span>
      <button type="button" class="keep" data-keep="${esc(slot.slot)}" title="Make the ${esc(slot.slot.toLowerCase())} ${esc(hero.displayName)} wears now its planned piece instead of this one, so Equip leaves it on. Export to Fribbels writes it into Fribbels' build too.">Keep worn</button></div>` : "";
  const kept = slot.kept ? `<div class="kept-note" title="You kept this piece from the game or chose it on the Optimize page${slot.keptFrom ? `; Fribbels had it planned for ${esc(slot.keptFrom)}, so it's off that hero's plan now` : ""}. Export to Fribbels writes it into Fribbels' build.">Chosen in this app${slot.keptFrom ? ` (was ${esc(slot.keptFrom)}'s)` : ""}
      <button type="button" data-unkeep="${esc(slot.slot)}" title="Forget this and plan Fribbels' piece for this slot again">Undo</button></div>` : "";
  const swap = slot.swap ? `<div class="kept-note swap-note" title="The build you chose counts on this. Use a Greater or Epic modification gem on it in game, then load your gear again (Sync tab), so Equip knows the item's new stats."><span>Modify: ${esc(slot.swap.from)} → ${esc(slot.swap.to)}${MODIFIED_ICON}</span>
      <button type="button" data-unmod="${esc(item.ingameId)}" title="Leave this substat as it is, and don't show this again">Forget</button></div>` : "";
  const tick = todo ? `<label class="done-toggle" title="Tick when you've equipped this item yourself, to dim the card and lower the hero's count. Only kept on this PC; the app also notices equips by itself."><input type="checkbox" data-slot="${esc(slot.slot)}" ${done ? "checked" : ""}> Done</label>` : "";
  return `<section class="slot ${done ? "done" : ""}">${head(BADGE[slot.status] || esc(slot.status), esc(slot.status))}
    <div class="slot-body">${itemBlock(item, sortBy)}${findBox(hero, slot)}</div>${swap}${kept}
    ${todo ? `<div class="slot-foot">${now || "<span></span>"}${tick}</div>` : ""}</section>`;
}

// A slot whose worn piece can be kept as the build: something else than the plan is worn there.
const keepable = (hero, slot) => !!(hero.heroId && hero.unitId && slot.item && slot.current && TODO.has(slot.status)
  && slot.current.ingameId !== slot.item.ingameId);

function heroBand(hero, title) {
  const planned = hero.slots.filter((s) => s.item).length, left = remaining(hero);
  const progress = !hero.hasBuild || !planned ? ""
    : `<div class="hero-progress">${slotPips(hero, true)}<span>${left ? `<b>${planned - left} of ${planned}</b> planned pieces on` : `<b>All ${planned}</b> planned pieces on`}</span></div>`;
  return `<div class="hero-id">${face(hero, true)}<div class="hero-title">${title}</div>${statLine(hero)}${progress}</div>`;
}
// The top of a hero's pages: who it is, the planned build's stats, and tabs to its gear, the optimizer and Move build.
function heroHead(hero, page) {
  const meta = [icon("element", hero.element, ELEMENT_LABEL[hero.element]), ELEMENT_LABEL[hero.element] || "",
    icon("class", hero.role, ROLE_LABEL[hero.role]), ROLE_LABEL[hero.role] || "", hero.stars ? `${hero.stars}★` : "",
    hero.nickname || hero.duplicate ? `<span>${esc(hero.name)}${hero.unitId ? `, in-game ID ${esc(hero.unitId)}` : ""}</span>` : ""].filter(Boolean).join(" ");
  const tabs = [["hero", "Gear", "The planned gear, where to find it, and Equip"],
    (hero.heroId || hero.unitId) && ["optimize", "Optimize", "Search all your gear for the best build for this hero, like Fribbels' Optimizer tab, starting with the last search you did there"],
    hero.heroId && hero.assigned > 0 && !hero.movedTo && ["move", "Move build", "Give this hero's optimizer build to another hero (or one you don't have in Fribbels yet). Export to Fribbels afterwards to keep it there."]].filter(Boolean);
  return `<header class="hero-head el-${esc(hero.element || "none")}">${heroBand(hero, `<h1>${esc(hero.displayName)}</h1><div class="hero-meta">${meta}</div>`)}
    <nav class="hero-tabs" aria-label="${esc(hero.displayName)}">${tabs.map(([p, label, tip]) => `<a href="#/${p}/${encodeURIComponent(hero.key)}"${p === page ? ` aria-current="page"` : ""} title="${esc(tip)}">${label}</a>`).join("")}</nav></header>`;
}

const removeButton = (hero) => `<button type="button" data-remove-hero="${esc(hero.key)}" title="You added this hero to the plan in this app. Takes it off again, with its planned build, setup and saved builds. Nothing changes in the game.">Remove from plan</button>`;
// Nickname and which Fribbels hero this is: rarely needed, so folded away under the gear.
function heroDetails(hero) {
  const parts = [];
  if (hero.unitId && state.overview.scan) {
    parts.push(`<label title="A name of your own for this hero, handy for telling two copies apart (Aki #1 / Aki #2). Press Enter to save.">Nickname <input id="nicknameInput" type="text" maxlength="40" placeholder="${esc(hero.name)}" value="${esc(hero.nickname || "")}"></label>`);
  }
  if (hero.unitId && state.overview.scan && (state.overview.savePath || hero.linkOptions.length)) {
    const opts = [`<option value="">— no optimizer build —</option>`]
      .concat(hero.linkOptions.map((o) => `<option value="${esc(o.heroId)}" ${o.heroId === hero.heroId ? "selected" : ""}>${esc(o.name)} (optimizer)</option>`));
    parts.push(`<label title="Which Fribbels hero's build belongs to this hero in game. The app picks it by name; change it if it picked the wrong copy.">Optimizer build <select id="linkSelect">${opts.join("")}</select></label>`);
  }
  if (hero.createdHere) parts.push(removeButton(hero));
  return parts.length ? `<details class="more" data-open="heroDetails" ${state.open.has("heroDetails") ? "open" : ""}><summary>Nickname and optimizer build</summary><div class="hero-details">${parts.join("")}</div></details>` : "";
}
function keepAllButton(hero) {
  const keep = hero.slots.filter((s) => keepable(hero, s));
  return keep.length ? `<button type="button" data-keep-all title="You changed gear in game and want to keep it: every slot where ${esc(hero.displayName)} wears something other than the plan (${esc(keep.map((s) => s.slot.toLowerCase()).join(", "))}) gets the worn piece as its planned piece, so Equip leaves it on. Export to Fribbels writes it into Fribbels' build too.">Keep worn gear</button>` : "";
}

// ---- reading the game's gear list (only reads the screen; never clicks) ----
function gameCheck(hero) {
  if (!hero.hasBuild || !hero.slots.some((s) => s.item)) return "";
  const w = state.watch && state.watch.key === hero.key && state.watch.running ? state.watch : null;
  const q = state.equip && state.equip.key === hero.key ? state.equip : null;
  const buttons = q && q.running
    ? `<button type="button" id="equipStop" class="primary" title="Stop now. F12 or moving the mouse does the same.">■ Stop</button>`
    : w
    ? `<button type="button" id="watchStop" class="primary" title="Stop reading the game screen">■ Stop</button>`
    : `${q && q.st && q.st.canResume ? `<button type="button" id="equipResume" class="primary" title="Go on from where it stopped; finished slots are left alone">▶ Resume</button>` : ""}
       <button type="button" id="equipLive" class="${q && q.st && q.st.canResume ? "" : "primary"}" title="The app clicks in the game: it finds the hero from any screen (the lobby, the hero list or Manage Equipment), then equips the planned gear, checking each item's stats before pressing Change. F12 or moving the mouse stops it.">Equip</button>
       <button type="button" id="equipGuide" title="Open the hero's Manage Equipment screen first. Shows each step (tab, sort, scroll, item, Change); you click in the game and the app checks it. It never clicks.">Guide me</button>
       ${(state.overview.undoHeroes || []).includes(hero.key) ? `<button type="button" id="equipUndo" title="The app clicks in the game and puts back what ${esc(hero.displayName)} wore before, from any screen like Equip. Pieces from other heroes go to the inventory.">↩ Undo</button>` : ""}
       <button type="button" id="readGearList" ${state.reading && state.reading.busy ? "disabled" : ""} title="Reads the game window once: where the planned item of the open tab is, and whether the selected item is the right one. It never clicks.">Read screen</button>${keepAllButton(hero)}`;
  const frame = q ? (q.frameSeq ? `/api/equip/frame.jpg?seq=${q.frameSeq}` : null)
    : w ? (w.seq ? `/api/watch/frame.jpg?seq=${w.frameSeq}` : null) : null;
  return `<section class="game-check" aria-label="Equip in game"><div class="run-bar">${buttons}${q && q.running ? "" : mouseToggle()}</div>
    <div class="read-body">${gameCheckBody(hero)}</div>
    ${frame ? `<img class="capture" id="watchFrame" src="${frame}" alt="The game screen as read, with the next click marked">` : ""}</section>`;
}

function equipBody(q) {
  const st = q.st || {};
  const live = st.mode === "live";
  const what = st.undo ? "Undoing" : live ? "Equipping" : "Guide: you click, the app checks";
  const finding = live && st.phase === "finding" && st.running;
  const head = `<div class="read-when">${finding ? `Finding ${esc(st.hero || "the hero")} in the game` : what}. F12 stops.</div>`;
  if (!q.st) return head + `<div class="note">Starting…</div>`;
  const cls = st.state === "stopped" ? "bad" : st.state === "finished" ? "ok" : st.state === "your turn" ? "turn" : "";
  const now = st.message ? `<div class="read-msg equip-now ${cls}">${emote(st)}${st.slot && st.running ? `<b>${esc(st.slot)}:</b> ` : ""}${esc(st.message)}</div>` : "";
  const err = st.error ? `<div class="read-msg bad">${esc(st.error)}</div>` : "";
  const resume = st.canResume ? `<div class="note">Stopped. <b>▶ Resume</b> goes on from here.</div>` : "";
  const SLOTS = ["Weapon", "Helmet", "Armor", "Necklace", "Ring", "Boots"];
  const slots = `<div class="worn-check">${SLOTS.map((s) => {
    const v = st.slots[s];
    const m = v === "done" ? `<span class="ok">✓</span>` : v === "skipped" ? `<span class="muted">–</span>`
      : v === "picked" ? `<span title="Picked; one Change at the end equips every picked piece">◌</span>`
      : st.slot === s && st.running ? `<span>…</span>` : `<span class="muted">·</span>`;
    return `<span>${s} ${m}</span>`;
  }).join("")}</div>`;
  const log = (st.log || []).slice(-8).reverse().map((l) =>
    `<li>${!l.slot || l.slot === "all" ? "" : esc(l.slot) + ": "}${esc(l.why)} <span class="muted">(${l.by === "you" ? "you" : "app"})</span></li>`).join("");
  return head + now + err + resume + slots + (log ? `<ul class="read-msgs equip-log">${log}</ul>` : "");
}

function gameCheckBody(hero) {
  const q = state.equip && state.equip.key === hero.key ? state.equip : null;
  if (q) return equipBody(q);
  const w = state.watch && state.watch.key === hero.key && state.watch.running ? state.watch : null;
  if (w) {
    const head = `<div class="read-when">Watching the game${w.readMs ? ` · last read took ${w.readMs} ms` : ""}. It only reads; it never clicks.</div>${recordingLine(w.recording)}${(w.saved || []).map((r) =>
      `<div class="read-msg ok">✓ Saved in the scan: ${esc(r.gear.toLowerCase())} (item ${esc(r.ingameId)}) on this hero. Equips seen so far: ${r.equipsSeen}.</div>`).join("")}`;
    if (w.error) return head + `<div class="read-msg bad">${esc(w.error)}</div>`;
    if (!w.result) return head + `<div class="note">Starting…</div>`;
    return head + resultBlock(w.result, hero);
  }
  const r = state.reading && state.reading.key === hero.key ? state.reading : null;
  if (r && r.busy) return `<div class="note">Reading the game screen…</div>`;
  if (r && r.error) return `<div class="read-msg bad">${esc(r.error)}</div>`;
  if (r && r.result) {
    const res = r.result;
    const slot = res.screen.slot ? `<b>${esc(res.screen.slot)}</b> tab` : "the game screen";
    return `<div class="read-when">Read ${slot} at ${esc(r.at)}.</div>${resultBlock(res, hero)}
      <a href="/screens/${encodeURIComponent(res.image)}" target="_blank"><img class="capture" src="/screens/${encodeURIComponent(res.image)}" alt="The game screen as read, with the planned item marked"></a>`;
  }
  if (!hero.unitId) return `<div class="note">Open <b>${esc(hero.name)}</b>'s Manage Equipment screen in the game first (it isn't in your last gear load, so the app can't look for it).</div>`;
  return `<div class="note"><b>Equip</b> finds <b>${esc(hero.name)}</b> from any screen in the game. For <b>Guide me</b> and <b>Read screen</b>, open its Manage Equipment screen first.</div>`;
}

// Watch mode saves the frames around each change (a dialog, Change turning grey, an equip) for checking later.
function recordingLine(rec) {
  if (!rec) return "";
  if (rec.error) return `<div class="read-msg bad">${esc(rec.error)}</div>`;
  if (!rec.name) return "";
  return `<div class="read-when">Recording to <code>${esc(rec.folder)}</code>: ${rec.frames} frame${rec.frames === 1 ? "" : "s"} saved around ${rec.events} change${rec.events === 1 ? "" : "s"}.</div>`;
}

function resultBlock(res, hero) {
  const sel = res.selected;
  let check = "";
  if (sel && sel.comparison && res.planned) {
    const ok = sel.isPlanned;
    const d = sel.details || {};
    check = `<div class="read-check ${ok ? "ok" : "bad"}">${ok ? "✓" : "✗"} Selected: ${esc(d.set ? d.set.replace(/Set$/, "") : "")} ${esc(d.gear || "")}
      ${d.main ? `· ${esc(d.main.value)}${d.main.type.endsWith("Percent") ? "%" : ""}` : ""}${d.wornBy ? ` · worn by ${esc(d.wornBy)}` : ""}</div>`;
  }
  return `<ul class="read-msgs">${res.messages.map((m) => `<li class="${m.startsWith("✓") ? "ok" : m.startsWith("✗") ? "bad" : ""}">${esc(m)}</li>`).join("")}</ul>${check}${heroPanelBlock(res.heroPanel, hero)}`;
}

// ---- starting a run: one request at a time ----
// Preparing a run can take seconds; a second press used to start a second run (live, 2026-12-07).
// While a start is on its way every start button is greyed out (the .starting class survives the
// page's redraws) and further presses are ignored; the server refuses a second start as well.
const START_BUTTONS = ["watchStart", "equipLive", "equipGuide", "equipUndo", "equipResume", "fleetStart", "fleetResume", "shopStart", "shopResume"];
async function starting(button, fn) {
  if (state.starting) return;
  state.starting = true;
  $("detail").classList.add("starting");
  if (button) { button.dataset.label = button.textContent; button.textContent = "Starting…"; }
  try { await fn(); } finally {
    state.starting = false;
    $("detail").classList.remove("starting");
    if (button && button.isConnected && button.dataset.label) button.textContent = button.dataset.label;
  }
}

// ---- watch mode: the server reads the game every 0.2 s; the page asks for the latest result as often ----
async function startWatch() {
  const key = state.selected;
  state.reading = null;
  state.equip = null;
  try {
    const st = await call("/api/watch/start", { heroKey: key });
    state.watch = { key, running: st.running, seq: 0, frameSeq: 0, result: null, error: null };
    hideMessage();
    renderDetail();
    pollWatch();
  } catch (err) { showMessage(err.message); }
}
async function stopWatch() {
  if (state.watch) state.watch.running = false;
  try { await call("/api/watch/stop", {}); } catch { /* the server may be gone */ }
  if (state.selected) renderDetail();
}
async function pollWatch() {
  const w = state.watch;
  if (!w || !w.running) return;
  let st;
  try { st = await call("/api/watch/status"); } catch { st = null; }
  if (state.watch !== w || !w.running) return;
  if (!st || !st.running || st.heroKey !== w.key) {
    w.running = false;
    if (st && st.error) showMessage(st.error);
    renderDetail();
    return;
  }
  if (st.seq !== w.seq) {
    w.seq = st.seq; w.error = st.error; w.readMs = st.readMs; w.recording = st.recording || null;
    const recorded = st.result && st.result.recorded && st.result !== w.result && (!w.result || w.result.recorded !== st.result.recorded);
    if (st.result) { w.result = st.result; if (!st.error) w.frameSeq = st.seq; }
    if (recorded && st.result.recordedItem) (w.saved = w.saved || []).push(st.result.recordedItem);
    updateGameCheck();
    if (recorded) load(); // the scan changed: slot cards and the hero list show it
  }
  setTimeout(pollWatch, 200);
}
// Update the panel without rebuilding the page; swap the picture only once the new one has loaded.
function updateGameCheck() {
  const hero = selectedHero();
  const body = document.querySelector(".game-check .read-body");
  if (!hero || !body) return;
  body.innerHTML = gameCheckBody(hero);
  const w = state.watch;
  if (!w || !w.frameSeq) return;
  const url = `/api/watch/frame.jpg?seq=${w.frameSeq}`;
  let img = $("watchFrame");
  if (!img) {
    img = document.createElement("img");
    img.className = "capture"; img.id = "watchFrame"; img.alt = "The game screen as read, with the planned item marked";
    document.querySelector(".game-check").appendChild(img);
  }
  if (img.getAttribute("src") === url) return;
  const next = new Image();
  next.onload = () => { if ($("watchFrame")) $("watchFrame").src = url; };
  next.src = url;
}

// ---- equipping one hero: guide (the user clicks) or live (the app clicks, up to Change) ----
async function startEquip(mode, undo = false) {
  const key = state.selected;
  state.reading = null;
  if (state.watch) state.watch.running = false;
  try {
    const st = await call("/api/equip/start", { heroKey: key, mode, undo });
    state.equip = { key, running: st.running, seq: 0, frameSeq: 0, st: null };
    hideMessage();
    renderDetail();
    pollEquip();
  } catch (err) { showMessage(err.message); }
}
async function resumeEquip() {
  const q = state.equip;
  if (!q) return;
  try {
    const st = await call("/api/equip/resume", {});
    q.running = st.running; q.st = st; q.seq = st.seq;
    hideMessage();
    renderDetail();
    pollEquip();
  } catch (err) { showMessage(err.message); }
}
async function stopEquip() {
  try { await call("/api/equip/stop", {}); } catch { /* the server may be gone */ }
}
async function pollEquip() {
  const q = state.equip;
  if (!q) return;
  let st;
  try { st = await call("/api/equip/status"); } catch { st = null; }
  if (state.equip !== q) return;
  if (!st || st.heroKey !== q.key) { q.running = false; renderDetail(); return; }
  if (st.seq !== q.seq) {
    const recorded = q.st && Object.values(st.slots).filter((v) => v === "done").length >
      Object.values(q.st.slots).filter((v) => v === "done").length;
    q.seq = st.seq; q.st = st; q.frameSeq = st.seq;
    if (st.running !== q.running) { q.running = st.running; renderDetail(); } else updateEquip();
    if (recorded) load();
  }
  if (q.running) setTimeout(pollEquip, 300);
  else load(); // the scan and the Undo button may have changed
}
function updateEquip() {
  const hero = selectedHero();
  const body = document.querySelector(".game-check .read-body");
  const q = state.equip;
  if (!hero || !body || !q) return;
  body.innerHTML = equipBody(q);
  const url = `/api/equip/frame.jpg?seq=${q.frameSeq}`;
  let img = $("watchFrame");
  if (!img) {
    img = document.createElement("img");
    img.className = "capture"; img.id = "watchFrame"; img.alt = "The game screen as read, with the next click marked";
    document.querySelector(".game-check").appendChild(img);
  }
  if (img.getAttribute("src") === url) return;
  const next = new Image();
  next.onload = () => { if ($("watchFrame")) $("watchFrame").src = url; };
  next.onerror = () => {};
  next.src = url;
}

// What the hero wears in game (top left of the screen) and its stats next to the optimizer's.
function heroPanelBlock(panel, hero) {
  if (!panel) return "";
  const status = Object.fromEntries(hero.slots.map((s) => [s.slot, s.status]));
  // Rank and set alone can't prove it's the planned item: ✓ only when the scan agrees.
  const mark = (s) => s.matches === false ? `<span class="bad" title="Different rank or set than the planned item">✗</span>`
    : s.matches && status[s.slot] === "equipped" ? `<span class="ok" title="Equipped, and the square fits the plan">✓</span>`
    : s.matches ? `<span class="muted" title="Same rank and set as the planned item, but not confirmed">?</span>`
    : `<span class="muted" title="Nothing planned, or not readable">·</span>`;
  const slots = panel.slots.map((s) => `<span>${esc(s.slot)} ${mark(s)}</span>`).join("");
  const fmt = (v, pct) => `${Number(v).toLocaleString(undefined, { maximumFractionDigits: 1 })}${pct ? "%" : ""}`;
  const stats = !panel.stats.length ? `<div class="note">No optimizer stats for this build to compare with.</div>` : `<table class="stat-compare"><tr><th></th><th>In game</th><th>Plan</th></tr>${panel.stats.map((s) =>
    `<tr class="${s.same ? "" : "off"}"><td>${esc(s.label)}</td><td>${fmt(s.game, s.percent)}</td><td>${fmt(s.plan, s.percent)}</td></tr>`).join("")}</table>`;
  return `<div class="hero-panel"><div class="worn-check">${slots}</div>${stats}</div>`;
}

async function readGearList() {
  const key = state.selected;
  state.equip = null;
  state.reading = { key, busy: true };
  renderDetail();
  try {
    const result = await call("/api/reader/gear-list", { heroKey: key });
    state.reading = { key, result, at: new Date().toLocaleTimeString() };
  } catch (err) {
    state.reading = { key, error: err.message };
  }
  if (state.selected === key) renderDetail();
}

const GET_STARTED = $("detail").innerHTML;
function renderDetail() {
  const ov = state.overview;
  const hero = ov && ov.heroes.find((h) => h.key === state.selected);
  if (state.watch && state.watch.running && state.watch.key !== state.selected) stopWatch(); // another hero opened
  if (state.equip && state.equip.running && state.equip.key !== state.selected) stopEquip();
  if (!hero) { $("detail").innerHTML = GET_STARTED; return; }
  let note = "";
  if (hero.movedFrom) note += `<div class="move-note">Build moved here from <b>${esc(hero.movedFrom)}</b>.<button type="button" data-undo="${esc(hero.heroId)}" title="Give the build back to ${esc(hero.movedFrom)}">Undo move</button></div>`;
  if (hero.movedTo) note += `<div class="move-note">This hero's build was moved to <b>${esc(hero.movedTo)}</b>.<button type="button" data-undo="${esc(hero.heroId)}" title="Take the build back from ${esc(hero.movedTo)}">Undo move</button></div>`;
  if (hero.kept && hero.kept.length) note += `<div class="move-note"><span>${hero.kept.length === 1 ? `The ${esc(hero.kept[0].toLowerCase())} is` : `${hero.kept.length} pieces are`} chosen in this app${ov.savePath ? ` instead of Fribbels' plan. <b>Export to Fribbels</b> to save ${hero.kept.length === 1 ? "it" : "them"} there` : ""}.</span><button type="button" data-unkeep="" title="Forget these pieces, so Fribbels' plan counts again (or nothing is planned, without one)">Undo</button></div>`;
  if (hero.notScanned) note += `<div class="note-box">Not in your gear load. If you own it, link it in that hero's <b>Optimizer build</b> list.</div>`;
  else if (!hero.hasBuild && ov.scan) note += `<div class="note-box">Nothing planned for this hero: showing what it wears now. Find it a build under <b>Optimize</b>.</div>`;
  $("detail").innerHTML = `${heroHead(hero, "hero")}${note}${gameCheck(hero)}
    <div class="slots">${hero.slots.map((s) => slotCard(hero, s)).join("")}</div>${heroDetails(hero)}`;
}

// Which parts show: the hero list only next to a hero's pages, the Sync page instead of #detail.
function renderShell() {
  const page = state.route.page, hero = HERO_PAGES.includes(page);
  $("sidebar").hidden = !hero;
  $("sync").hidden = page !== "sync";
  $("detail").hidden = page === "sync";
  for (const a of $("tabs").children) {
    if (a.dataset.tab === (hero ? "hero" : OPT_PAGES.includes(page) ? "ranks" : UPGRADE_PAGES.includes(page) ? "reforge" : page)) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    if (a.dataset.tab === "hero") a.href = "#/hero" + (state.selected ? "/" + encodeURIComponent(state.selected) : "");
  }
}
// ---- behind a hero's page: a place in the game, with the hero standing in it (rig.js) ----
const roomy = matchMedia("(min-width: 1101px)"); // narrower: no room for the hero, so the page's top shows the banner
roomy.addEventListener("change", () => renderStage());
let onStage = null, figures = 0; // the hero code the figure is for, and how many were asked for
function renderStage() {
  const hero = state.route.page === "hero" && state.overview ? selectedHero() : null, stage = $("stage");
  if (hero && !stage.childElementCount) stage.innerHTML = picture("scene", "hero");
  stage.hidden = !hero;
  document.body.classList.toggle("on-stage", !!hero);
  const code = hero && roomy.matches ? hero.iconCode || null : null;
  if (code !== onStage) { onStage = code; showFigure(code); }
}
async function showFigure(code) {
  const stage = $("stage"), mine = ++figures; // back on the same hero is a new one: the first must not come too
  for (const old of stage.querySelectorAll("canvas, .art-pic")) {
    old.remove();
    if (old.getContext) old.getContext("webgl")?.getExtension("WEBGL_lose_context")?.loseContext(); // a page gets only a few
  }
  document.body.classList.toggle("with-figure", !!code); // it gets its room before it's there: nothing jumps
  if (!code) return;
  await new Promise((done) => setTimeout(done, 150)); // clicking through the list doesn't load everyone
  if (mine !== figures) return;
  try {
    const skin = new Image();
    skin.src = `/icons/skin/${code}.png`;
    const [rig] = await Promise.all([fetch(`/icons/rig/${code}.png`).then((r) => (r.ok ? r.json() : Promise.reject(new Error("no rig")))), skin.decode()]);
    if (mine !== figures) return;
    const canvas = document.createElement("canvas"), play = playRig(canvas, rig, skin);
    play.draw(0); // a rig that can't be drawn: the still drawing
    canvas.addEventListener("webglcontextlost", () => { if (canvas.isConnected) onStage = null; }); // the next redraw starts it again
    stage.append(canvas);
    animate(canvas, play);
  } catch {
    if (mine !== figures) return;
    const art = picture("art", code); // standing still
    stage.insertAdjacentHTML("beforeend", art);
    document.body.classList.toggle("with-figure", !!art);
  }
}
function animate(canvas, play) {
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  let t = 0, last = 0, drawn = "";
  const frame = (now) => {
    if (!canvas.isConnected) return;
    requestAnimationFrame(frame);
    const passed = now - last;
    if (passed < 30) return; // ~30 a second is plenty next to a running game
    last = now;
    const dpr = Math.min(devicePixelRatio, 2), w = Math.round(canvas.clientWidth * dpr), h = Math.round(canvas.clientHeight * dpr), size = `${w}x${h}`;
    const rest = still.matches || document.hidden || [state.equip, state.fleet, state.shop].some((run) => run && run.running);
    if (!w || !h || (rest && size === drawn)) return;
    if (size !== drawn) { canvas.width = w; canvas.height = h; drawn = size; }
    if (!rest) t += Math.min(passed, 100) / 1000;
    play.draw(t, { middle: 0.76 });
  };
  requestAnimationFrame(frame);
}

let pressed = 0, owed = false; // when the mouse button went down; a list opened by it never tells when it goes up
document.addEventListener("pointerdown", (e) => { pressed = e.button === 0 && !e.target.closest("select") ? Date.now() : 0; }, true);
for (const [target, type] of [[document, "pointerup"], [document, "pointercancel"], [window, "blur"]]) {
  target.addEventListener(type, (e) => {
    if (type === "blur" && e.target !== window) return; // only a field that lost the focus
    pressed = 0;
    if (owed) setTimeout(render); // after the click itself
  }, true);
}
function render() {
  owed = Date.now() - pressed < 2000; // a button replaced while it is held down would lose its click
  if (owed) return;
  renderShell(); renderFilters(); renderList(); renderStage();
  if (!state.overview || state.route.page === "sync") return;
  if (state.route.page === "settings") renderSettings();
  else if (state.route.page === "several") renderFleet();
  else if (state.route.page === "optimize-several") renderMany();
  else if (state.route.page === "reforge") renderReforge();
  else if (state.route.page === "enhance") renderEnhance();
  else if (state.route.page === "shop") renderShop();
  else if (state.route.page === "move") renderMove();
  else if (state.route.page === "ranks") renderRanks();
  else if (state.route.page === "optimize") { // a redraw would lose edits and the place in the results: only the header
    if (optShown()) put($("optBand"), optBand(selectedHero())); else renderOptimize();
  }
  else renderDetail();
}

// ---- pages and browser history (URL hash: #/hero/<key>, #/move/<key>, #/ranks/<key>, #/optimize/<key>, #/optimize-several, #/settings/<section>, #/several …) ----
function parseRoute() {
  const m = location.hash.match(/^#\/(hero|move|ranks|optimize-several|optimize|settings|several|reforge|enhance|shop|sync)(?:\/(.*))?$/);
  if (!m) return { page: "hero", key: null };
  return { page: m[1], key: m[2] ? decodeURIComponent(m[2]) : null };
}
function applyRoute() {
  if (location.hash !== noticeAt) $("notice").hidden = true;
  state.route = parseRoute();
  if (state.route.key && KEY_PAGES.includes(state.route.page)) {
    state.selected = state.route.key;
    store("selectedKey", state.selected);
  }
  if (state.route.page === "optimize") state.opt = null; // search again: the plan or the gear may have changed
  state.setup = state.setupFor = null; // read again: Fribbels may have changed it
  if (state.route.page === "enhance") state.enhance = null; // same here
  if (state.route.page === "sync") pollScan();
  if (state.many) { state.many.ctl.abort(); state.many.stale = true; } // same here, and the filters
  if (state.route.page === "shop" && state.shop && !state.shop.running) pollShop(); // the phone may have started a run
  if (state.route.page === "several" && !(state.fleet && state.fleet.running)) {
    state.fleet = state.fleet || { running: false, seq: 0, st: null };
    pollFleet(); // same here
  }
  render();
  window.scrollTo(0, 0);
}
const go = (hash) => { if (location.hash !== hash) location.hash = hash; else applyRoute(); };
window.addEventListener("hashchange", applyRoute);

// ---- gear to reforge (overview.py: item "needs", hero "toReforge") ----
function reforgeCell(item) {
  if (!canReforge(item)) return `<td></td>`;
  const tip = `${item.set} ${item.gear} · ${item.rank || ""} +${item.enhance} · ${item.main}${item.locked ? " · locked" : ""}. `
    + `+15 and level 85: reforge it now. That takes its Equipment Score from ${item.score} to ${item.reforgedScore}.`;
  return `<td class="rf-cell" title="${esc(tip)}">${tile(item)}<span class="rf-main">${esc(item.main)}<b>${scoreText(item)}</b></span></td>`;
}
const tabLinks = (name, tabs, page) => `<nav class="hero-tabs opt-tabs" aria-label="${name}">${tabs.map(([p, label, tip, key]) =>
  `<a href="#/${p}${key ? "/" + encodeURIComponent(key) : ""}"${p === page ? ` aria-current="page"` : ""} title="${tip}">${label}</a>`).join("")}</nav>`;
const upgradeTabs = (page) => tabLinks("Upgrade gear", [
  ["reforge", "Reforge", "Every hero's level 85 gear at +15 that can be reforged now"],
  ["enhance", "Enhance", "Which gear below +15 is worth enhancing, and when to stop"]], page);
const REFORGE_PAGE = 15;
function renderReforge() {
  const ov = state.overview;
  const worn = state.reforgeWorn;
  const pick = (s) => worn ? s.current : s.item;
  const left = (h) => h.slots.filter((s) => canReforge(pick(s)));
  const all = ov.heroes.map((h) => [h, left(h)]).filter(([, l]) => l.length);
  const byRank = (a, b) => (a[0].rank ?? Infinity) - (b[0].rank ?? Infinity);
  all.sort((a, b) => (state.reforgeSort === "rank" ? byRank(a, b) || b[1].length - a[1].length
    : b[1].length - a[1].length || byRank(a, b)) || a[0].displayName.localeCompare(b[0].displayName));
  const hidden = all.filter(([h]) => state.reforgeHidden.has(h.key));
  const rows = state.reforgeShowHidden ? all : all.filter(([h]) => !state.reforgeHidden.has(h.key));
  const shown = rows.slice(0, state.reforgeLimit);
  const items = rows.reduce((n, [, l]) => n + l.length, 0);
  const seg = (key, value, label, tip) => `<button type="button" data-rf="${key}" data-value="${value}" class="${state["reforge" + key] === value ? "on" : ""}" title="${tip}">${label}</button>`;
  const head = `<tr><th title="Which hero gets gear first: change it under Optimizer">Rank</th><th>Hero</th><th title="Items left to reforge on this hero">Left</th>${["Weapon", "Helmet", "Armor", "Necklace", "Ring", "Boots"].map((g) => `<th>${icon("gear", g.toLowerCase(), g)}${g}</th>`).join("")}<th></th></tr>`;
  const body = shown.map(([h, l]) => {
    const off = state.reforgeHidden.has(h.key);
    return `<tr data-hero="${esc(h.key)}" class="${off ? "rf-off" : ""}" title="Open ${esc(h.displayName)}'s page">
      <td class="rf-rank">${h.rank ? "#" + h.rank : "–"}</td>
      <td><span class="rf-hero hero-card ${elClass(h)}">${face(h)}<span class="name">${esc(h.displayName)}</span></span></td><td class="rf-count">${l.length}</td>
      ${h.slots.map((s) => reforgeCell(pick(s))).join("")}
      <td><button type="button" class="rf-hide" data-rf-hide="${esc(h.key)}" title="${off ? "Put this hero back on the list" : "Leave this hero off the list (for heroes where reforging doesn't matter much). Show hidden brings it back."}">${off ? "Show" : "Hide"}</button></td></tr>`;
  }).join("");
  const more = rows.length - shown.length;
  const missing = !worn && !ov.heroes.some((h) => h.heroId) ? "No planned builds yet."
    : worn && !ov.scan ? "No gear load from the game yet, so this is what Fribbels saw at its last import." : "";
  $("detail").innerHTML = `${upgradeTabs("reforge")}
    ${pageHead("Gear to reforge", `Level 85 gear at +15 that isn't reforged yet. Rank is the order under <a href="#/ranks">Optimizer</a>.`)}
    <div class="page-tools">
      <span class="seg">${seg("Worn", false, "Planned builds", "Gear the Fribbels builds put on each hero")}${seg("Worn", true, "Worn now", "Gear each hero wears in game right now, from your latest gear load")}</span>
      <span class="seg">${seg("Sort", "rank", "By rank", "Fribbels' hero rank: rank 1 on top. Heroes without a build go last.")}${seg("Sort", "most", "Most items", "Heroes with the most gear left to reforge on top")}</span>
    </div>
    <div class="progress">${rows.length ? `<b>${items}</b> item${items === 1 ? "" : "s"} to reforge on <b>${rows.length}</b> hero${rows.length === 1 ? "" : "es"}` : "Nothing left to reforge."}
      ${hidden.length ? ` · <button type="button" class="link" id="rfShowHidden" title="${state.reforgeShowHidden ? "Leave hidden heroes out again" : "List the heroes you hid, greyed out"}">${state.reforgeShowHidden ? "Leave out" : "Show"} ${hidden.length} hidden</button>` : ""}</div>
    ${shown.length ? `<div class="table-wrap"><table class="reforge-table"><thead>${head}</thead><tbody>${body}</tbody></table></div>` : ""}
    ${more > 0 ? `<div class="page-tools rf-more"><button type="button" id="rfMore" title="Show the next ${Math.min(more, REFORGE_PAGE)} heroes">Show ${Math.min(more, REFORGE_PAGE)} more</button>
      <button type="button" id="rfAll" title="Show every hero on the list">Show all ${rows.length}</button></div>` : ""}
    ${missing ? `<p class="note">${missing}</p>` : ""}`;
}

// ---- gear below +15: what enhancing it can bring (gearscore.py) ----
const ENHANCE_ROLES = { damage: "Damage dealer", bruiser: "Bruiser", support: "Support", debuffer: "Debuffer" };
async function loadEnhance(key) {
  const goal = state.enhanceGoal, mine = state.enhance = { key, busy: true, result: state.enhance && state.enhance.result };
  try { mine.result = await call("/api/enhance", { goal }); } catch (e) { mine.error = e.message; mine.result = null; }
  mine.busy = false;
  if (state.enhance === mine && state.route.page === "enhance") render();
}
function enhanceRow(item, result, owners) {
  const best = (a, b) => (b[1].chance - a[1].chance) || (b[1].expected - a[1].expected);
  const [role, r] = Object.entries(item.roles).filter(([k]) => !state.enhanceRole || k === state.enhanceRole).sort(best)[0];
  return { item, role, ...r, advice: r.chance >= 1 / 3 ? "enhance" : r.chance >= result.worth ? "try" : "stop", owner: owners.get(item.ingameId || item.id) };
}
const ENHANCE_ADVICE = { enhance: ["Enhance", "A good chance to reach your goal"], try: ["Try", "A small chance to reach your goal: stop as soon as the new rolls miss"],
  stop: ["Stop", "Under 1 in 10 reach your goal from here"] };
function enhanceHtml(row, useful) {
  const { item, role, owner } = row, stats = useful[role];
  const hits = Object.entries(row.hits).filter(([, n]) => n);
  const chance = row.chance < 0.01 ? "< 1%" : row.chance > 0.99 ? "> 99%" : `${Math.round(row.chance * 100)}%`;
  return `<tr${owner ? ` data-hero="${esc(owner.key)}" title="Open ${esc(owner.displayName)}'s page"` : ""}>
    <td class="rf-cell">${tile(item)}<span class="enh-piece"><b>${esc(item.set)} ${esc(item.gear.toLowerCase())}</b><span class="muted">Level ${esc(item.level)} · ${esc(item.main)}${item.storage ? " · in storage" : ""}</span>${owner ? `<span class="muted">${esc(owner.how)} ${esc(owner.displayName)}</span>` : ""}</span></td>
    <td class="enh-subs">${item.substats.map((s) => `<span${stats.includes(s.type) ? ` class="useful"` : ""}>${esc(s.text)}</span>`).join("")}</td>
    <td class="num">${item.score}</td><td>${ENHANCE_ROLES[role]}</td><td class="num">${row.expected}</td><td class="num">${chance}</td>
    <td><span class="tag enh-${row.advice}" title="${ENHANCE_ADVICE[row.advice][1]}">${ENHANCE_ADVICE[row.advice][0]}</span></td>
    <td class="enh-hits">${row.advice === "stop" ? "" : hits.map(([at, n]) => `<span>+${at}: <b>${n}</b></span>`).join("") || `<span class="muted">Always</span>`}</td></tr>`;
}
function renderEnhance() {
  const ov = state.overview, key = `${state.enhanceGoal}|${ov.scan ? ov.scan.scannedAt : ov.saveTime}`;
  if (!state.enhance || (state.enhance.key !== key && !state.enhance.busy)) loadEnhance(key); // one at a time: its answer asks for the newest goal
  if (!$("enhList")) $("detail").innerHTML = `${upgradeTabs("enhance")}
    ${pageHead("Gear to enhance", "What your gear below +15 can still become, by the game's own published chances.")}
    <div class="page-tools">
      <label title="Only the stats this kind of hero uses count. Best fit: the kind each piece suits best.">For <select id="enhRole"><option value="">Best fit</option>${Object.entries(ENHANCE_ROLES).map(([k, label]) => `<option value="${k}"${k === state.enhanceRole ? " selected" : ""}>${label}</option>`).join("")}</select></label>
      <label title="The score a piece should reach at +15 (level 85 gear: reforged), counting only its main stat and the substats that hero uses. Higher = pickier advice.">Goal at +15 <input type="range" id="enhGoal" min="60" max="110" value="${esc(state.enhanceGoal)}"> <output id="enhGoalOut" for="enhGoal">${esc(state.enhanceGoal)}</output></label>
    </div><div id="enhList" aria-live="polite"></div>`;
  const { result, busy, error } = state.enhance;
  if (!result) return put($("enhList"), error ? `<p class="message">${esc(error)}</p>` : `<p class="muted">Working out what your gear can become…</p>`);
  const owners = new Map(); // where each piece is worn (only a gear load knows) or planned
  for (const h of ov.heroes) for (const s of h.slots) for (const [item, how] of [[ov.scan && s.current, "Worn by"], [s.item, "Planned for"]]) if (item) owners.set(item.ingameId || item.id, { key: h.key, displayName: h.displayName, how });
  const rows = result.items.map((i) => enhanceRow(i, result, owners)).sort((a, b) => b.chance - a.chance || b.expected - a.expected);
  const count = (advice) => rows.filter((r) => r.advice === advice).length;
  const shown = rows.slice(0, state.enhanceLimit), more = rows.length - shown.length;
  put($("enhList"), `<div class="progress">${rows.length ? `<b>${count("enhance")}</b> to enhance, <b>${count("try")}</b> to try, <b>${count("stop")}</b> to leave` : ov.scan || ov.savePath ? "No gear below +15 that's worth a look." : "No gear yet: load it on the Sync page."}${busy ? " · Working it out…" : ""}</div>
    ${rows.length ? `<div class="table-wrap"><table class="reforge-table enh-table"><thead><tr><th>Piece</th><th title="Green: the ones the hero in the Good for column uses">Substats</th>
      <th title="The game's Equipment Score now">Score</th><th title="The kind of hero whose stats it has">Good for</th>
      <th title="The average score at +15 (level 85 gear: reforged), counting only the main stat and substats that hero uses">Useful at +15</th>
      <th title="How likely it reaches your goal">Chance</th><th>Advice</th>
      <th title="Stop at +3, +6, +9 and +12 and count: at least this many of the new rolls must have gone into a green substat (a new green one counts too). Fewer: leave the piece.">Go on with</th></tr></thead><tbody>
      ${shown.map((r) => enhanceHtml(r, result.useful)).join("")}</tbody></table></div>` : ""}
    ${more > 0 ? `<div class="page-tools rf-more"><button type="button" id="enhMore" title="Show the next ${Math.min(more, 30)} pieces">Show ${Math.min(more, 30)} more</button></div>` : ""}
    <p class="muted">Otherworldly gear rolls higher than this, but a gear load doesn't say which pieces those are.${result.leftOut ? ` ${result.leftOut} piece${result.leftOut === 1 ? "" : "s"} left out: below level 72 or below Rare.` : ""}</p>`);
}

// ---- equipping several heroes (reader/navigate.py) ----
const FLEET_MARK = { done: "✓", partly: "◐", failed: "✗", stopped: "■", going: "…", equipping: "…", queued: "·" };
function fleetHeroes() {
  // the ticked heroes with gear to change, plus those of the running/last run (they leave the list as they finish)
  const ov = state.overview;
  const byKey = Object.fromEntries(ov.heroes.map((h) => [h.key, h]));
  return ov.toChange.map((k) => byKey[k]).filter(Boolean);
}
function renderFleet() {
  const ov = state.overview;
  const heroes = fleetHeroes();
  const picked = heroes.filter((h) => !state.fleetOff.has(h.key));
  const q = state.fleet;
  const st = q && q.st;
  const running = q && q.running;
  const toPut = (h) => h.slots.filter((s) => s.status === "on_other_hero" || s.status === "in_inventory").length;
  const list = heroes.length ? `<ul class="fleet-list">${heroes.map((h) => `<li><label class="hero-card ${elClass(h)}">
      <input type="checkbox" data-fleet="${esc(h.key)}" ${state.fleetOff.has(h.key) ? "" : "checked"} ${running ? "disabled" : ""}>
      ${face(h)} <span class="name">${esc(h.displayName)}</span>
      <span class="fleet-left">${slotPips(h)}<span class="left">${toPut(h)}</span></span></label></li>`).join("")}</ul>`
    : `<div class="empty-note">${ov.scan
      ? "Every hero with a full build already wears it. Find a hero a new build on the <a href='#/ranks'>Optimizer</a> tab, or press <b>Equip</b> on one in Fribbels, and it shows up here."
      : "Load your gear first: start Epic Seven while the app is open, or reload it on the <a href='#/sync'>Sync</a> page."}</div>`;
  const byKey = Object.fromEntries(ov.heroes.map((h) => [h.key, h]));
  const skipped = (ov.incompleteBuilds || []).map((k) => byKey[k]).filter(Boolean);
  const skippedNote = skipped.length ? `<p class="muted" title="Their build in Fribbels has fewer than 6 pieces. Use Equip on the hero's page for those.">Builds under 6 pieces, left out: ${skipped.map((h) => esc(h.displayName)).join(", ")}</p>` : "";
  let run = "";
  if (st) {
    const cls = st.state === "stopped" ? "bad" : st.state === "finished" ? "ok" : st.state === "your turn" ? "turn" : "";
    const rows = st.heroes.map((h) => `<li class="fleet-${esc(h.state)}"><span class="mark">${FLEET_MARK[h.state] || "·"}</span>
      <b>${esc(h.name)}</b> ${h.message ? `<span class="muted">${esc(h.message)}</span>` : ""}</li>`).join("");
    const eq = st.equip && running && st.heroes.some((h) => h.key === st.current && h.state === "equipping") ? equipBody({ st: st.equip }) : "";
    const log = !eq ? (st.log || []).slice(-6).reverse().map((l) => `<li>${esc(l.why)}${l.note ? ` <span class="muted">(${esc(l.note)})</span>` : ""}</li>`).join("") : "";
    run = `<section class="game-check fleet-run"><div>
      ${st.message ? `<div class="read-msg equip-now ${cls}">${emote(st)}${esc(st.message)}</div>` : ""}
      ${st.canResume && !running ? `<div class="note">Stopped. <b>▶ Resume</b> goes on with the heroes left.</div>` : ""}
      ${st.error ? `<div class="read-msg bad">${esc(st.error)}</div>` : ""}
      <ol class="fleet-progress">${rows}</ol>${eq}${log ? `<ul class="read-msgs equip-log">${log}</ul>` : ""}</div>
      ${running ? `<img class="capture" id="fleetFrame" ${q.frameUrl ? `src="${q.frameUrl}"` : "hidden"} alt="The game screen as read, with the next click marked">` : ""}</section>`;
  }
  $("detail").innerHTML = `
    ${pageHead("Equip several heroes", `Open the game on the lobby, the hero screen or Manage Equipment, then press Start. F12 or moving the mouse stops.`)}
    <div class="run-bar">
      ${running ? `<button type="button" id="fleetStop" class="primary" title="Stop the run now. Pressing F12 or moving the mouse does the same.">■ Stop</button>`
        : st && st.canResume ? `<button type="button" id="fleetResume" class="primary" title="Go on with the heroes not done yet, starting with the one it stopped on">▶ Resume</button>
          <button type="button" id="fleetStart" ${picked.length ? "" : "disabled"} title="Forget the stopped run and start a new one with the ticked heroes">Start over</button>`
        : `<button type="button" id="fleetStart" class="primary" ${picked.length ? "" : "disabled"} title="${picked.length ? "The app clicks in the game: it goes to each ticked hero and equips the planned gear. F12 or moving the mouse stops it." : "Tick at least one hero first"}">Start (${picked.length})</button>`}
      <button type="button" id="fleetAll" ${running || !heroes.length ? "disabled" : ""} title="Equip every hero in the list">Tick all</button>
      <button type="button" id="fleetNone" ${running || !heroes.length ? "disabled" : ""} title="Untick everyone, then tick only the heroes you want">Untick all</button>
      ${running ? "" : mouseToggle()}
    </div>
    ${run}${list}${skippedNote}`;
  if (running) updateFleetFrame();
}
async function startFleet() {
  const keys = fleetHeroes().filter((h) => !state.fleetOff.has(h.key)).map((h) => h.key);
  if (state.watch) state.watch.running = false;
  state.equip = null;
  try {
    const st = await call("/api/fleet/start", { heroKeys: keys });
    state.fleet = { running: st.running, seq: 0, st: null };
    hideMessage();
    renderFleet();
    pollFleet();
  } catch (err) { showMessage(err.message); }
}
async function resumeFleet() {
  const q = state.fleet;
  if (!q) return;
  try {
    const st = await call("/api/fleet/resume", {});
    q.running = st.running; q.st = st; q.seq = st.seq;
    hideMessage();
    renderFleet();
    pollFleet();
  } catch (err) { showMessage(err.message); }
}
async function stopFleet() {
  try { await call("/api/fleet/stop", {}); } catch { /* the server may be gone */ }
}
async function pollFleet() {
  const q = state.fleet;
  if (!q) return;
  let st;
  try { st = await call("/api/fleet/status"); } catch { st = null; }
  if (state.fleet !== q) return;
  if (!st) { q.running = false; if (state.route.page === "several") renderFleet(); return; }
  if (st.seq !== q.seq || (st.equip && q.st && st.equip.seq !== (q.st.equip || {}).seq) || st.running !== q.running) {
    const finishedOne = q.st && st.heroes.filter((h) => h.state === "done").length > q.st.heroes.filter((h) => h.state === "done").length;
    q.seq = st.seq; q.st = st; q.running = st.running;
    if (finishedOne || !st.running) await load(); // the scan changed
    else if (state.route.page === "several") renderFleet();
  }
  if (q.running) setTimeout(pollFleet, 400);
}
function updateFleetFrame() {
  const img = $("fleetFrame");
  if (!img) return;
  const url = `/api/fleet/frame.jpg?seq=${state.fleet.seq}.${(state.fleet.st && state.fleet.st.equip && state.fleet.st.equip.seq) || 0}`;
  if (img.dataset.want === url) return;
  img.dataset.want = url;
  const next = new Image();
  next.onload = () => { state.fleet.frameUrl = url; const el = $("fleetFrame"); if (el) { el.src = url; el.hidden = false; } };
  next.onerror = () => {};
  next.src = url;
}

// ---- refreshing the Secret Shop (reader/shoprun.py) ----
const SHOP_ITEMS = [["covenant", "Covenant Bookmarks", "184,000 gold"], ["mystic", "Mystic Medals", "280,000 gold"],
  ["friendship", "Friendship Points", "18,000 gold"]];
function renderShop() {
  const q = state.shop;
  const st = q && q.st;
  const running = q && q.running;
  if (!q) pollShop(); // the stopped run and the totals, once
  const num = (v) => (v == null ? "?" : Number(v).toLocaleString("en-US"));
  // One table (Henwei 2026-12-21: minimal): what to buy, what this run bought and spent, and every run added up.
  const ran = !!(st && st.state), b = (ran && st.bought) || {};
  const t = st && st.totals && st.totals.runs ? st.totals : null;
  const cells = (now, all, expected = "") => `${ran ? `<td>${now}</td>` : ""}${t ? `<td>${all}</td><td class="muted">${expected}</td>` : ""}`;
  const items = SHOP_ITEMS.map(([key, name, price]) => `<tr><th scope="row"><label title="Buy ${name} whenever a row shows it for exactly ${price}">
    <input type="checkbox" data-shop-want="${key}" ${state.shopWant.has(key) ? "checked" : ""} ${running ? "disabled" : ""}> ${picture("item", key)}${name}</label></th><td class="muted">${price}</td>${cells(num(b[key] || 0), t && num(t.bought[key] || 0), t && t.expected[key] != null ? num(t.expected[key]) : "")}</tr>`).join("");
  const spent = ran || t ? `<tbody class="shop-spent">${[["Refreshes", ran && num(st.refreshes), t && num(t.refreshes)],
    [`${picture("item", "skystone")}Skystones spent`, ran && `${num(st.spent)} of ${num(st.budget)}`, t && num(t.skystones)], [`${picture("item", "gold")}Gold spent`, ran && num(st.goldSpent), t && num(t.gold)]]
    .map(([label, now, all]) => `<tr><th scope="row" colspan="2">${label}</th>${cells(now, all)}</tr>`).join("")}</tbody>` : "";
  const why = !ran ? "" : st.state === "stopped" ? (st.error || st.message) : running ? st.message : "";
  const can = state.shopWant.size && state.shopBudget >= 3;
  $("detail").innerHTML = `
    ${pageHead("Refresh the Secret Shop", `Works from any screen, even with the game closed. The app refreshes and buys the ticked items until the budget is spent. F12 or moving the mouse stops.`)}
    <div class="shop"><label class="shop-budget" title="Skystones to spend on refreshes in this run (3 per refresh). The run also stops when fewer than 3 are left or the gold runs out.">Spend up to
      <input type="number" id="shopBudget" min="3" step="3" value="${esc(state.shopBudget)}" ${running ? "disabled" : ""}> ${picture("item", "skystone")}skystones
      <span class="muted">(${Math.floor(state.shopBudget / 3)} refreshes)</span></label>
    <table class="shop-table"><thead><tr><th scope="col">Buy</th><th scope="col">Price</th>${ran ? `<th scope="col">${running ? "This run" : "Last run"}</th>` : ""}${t ? `<th scope="col">All runs</th><th scope="col" title="What the drop rates would give: about one Covenant per 25 refreshes and one Mystic per 98 (from Asgarrrr's e7-shop-refresher)">Expected</th>` : ""}</tr></thead>
      <tbody>${items}</tbody>${spent}</table>
    ${why ? `<div class="equip-now ${st.state === "stopped" ? "bad" : ""}" role="status">${emote(st)}${esc(why)}${st.canResume && !running ? " <b>▶ Resume</b> goes on." : ""}</div>` : ""}
    <div class="run-bar">
      ${running ? `<button type="button" id="shopStop" class="primary" title="Stop the run now. Pressing F12 or moving the mouse does the same.">■ Stop</button>`
        : st && st.canResume ? `<button type="button" id="shopResume" class="primary" title="Go on with the same budget and counts">▶ Resume</button>
          <button type="button" id="shopStart" ${can ? "" : "disabled"} title="Forget the stopped run and start a new one">Start over</button>`
        : `<button type="button" id="shopStart" class="primary" ${can ? "" : "disabled"} title="${can ? "Starts Epic Seven if it's closed (through Steam), gets past the title screen and popups with Esc and taps, opens the Secret Shop from the lobby, then buys the ticked items, scrolls, refreshes and repeats. It only presses the shop's own Buy and Refresh dialogs and Cancel on the game's quit question; any other dialog stops it." : "Tick at least one item and set a budget of 3 or more"}">Open game and refresh</button>`}
      ${running ? "" : mouseToggle()}
    </div></div>`;
}
async function startShop() {
  try {
    const st = await call("/api/shop/start", { want: [...state.shopWant], budget: Number(state.shopBudget) });
    state.shop = { running: st.running, seq: 0, st };
    hideMessage();
    renderShop();
    pollShop();
  } catch (err) { showMessage(err.message); }
}
async function resumeShop() {
  const q = state.shop;
  if (!q) return;
  try {
    const st = await call("/api/shop/resume", {});
    q.running = st.running; q.st = st; q.seq = st.seq;
    hideMessage();
    renderShop();
    pollShop();
  } catch (err) { showMessage(err.message); }
}
async function stopShop() {
  try { await call("/api/shop/stop", {}); } catch { /* the server may be gone */ }
}
async function pollShop() {
  if (!state.shop) state.shop = { running: false, seq: -1, st: null };
  const q = state.shop;
  let st;
  try { st = await call("/api/shop/status"); } catch { st = null; }
  if (state.shop !== q) return;
  if (!st) { q.running = false; return; }
  if (st.seq !== q.seq || st.running !== q.running || !q.st) {
    q.seq = st.seq; q.st = st; q.running = st.running;
    if (state.route.page === "shop" && !(document.activeElement && document.activeElement.id === "shopBudget")) renderShop();
  }
  if (q.running) setTimeout(pollShop, 400);
}

// ---- the gear optimizer (optimizer.py): search the best builds for one hero ----
const OPT_STATS = [["atk", "Atk", "Attack"], ["hp", "HP", "Health"], ["def", "Def", "Defense"], ["spd", "Spd", "Speed"],
  ["cr", "CC", "Crit chance %"], ["cd", "CD", "Crit damage %"], ["eff", "Eff", "Effectiveness %"], ["res", "Res", "Effect resistance %"]];
const OPT_RATINGS = [["ehp", "EHP", "Effective HP: health × (defense ÷ 300 + 1)"], ["hpps", "HP/s", "Health × speed ÷ 1000"],
  ["ehpps", "EHP/s", "Effective HP × speed ÷ 1000"], ["dmg", "Dmg", "Average damage: attack with crit chance and crit damage counted, and damage sets"],
  ["dmgps", "Dmg/s", "Average damage × speed ÷ 1000"], ["mcdmg", "MaxCrit", "Damage when every hit crits: attack × crit damage, and damage sets"],
  ["mcdmgps", "MaxCrit/s", "Damage when every hit crits × speed ÷ 1000"], ["dmgh", "HP dmg", "For damage from health: health ÷ 10 × crit damage"],
  ["dmgd", "Def dmg", "For damage from defense: defense × crit damage"],
  ...[1, 2, 3].map((n) => [`s${n}`, `S${n}`, `Skill ${n} damage: one crit with the skill fully enhanced on a target with 1,500 defense, damage sets included. Buffs, elements, soulburn and artifacts aren't counted. A skill that can't crit counts as a normal hit`]),
  ["cp", "CP", "Combat power: from the stats alone. The game adds a share for skill levels, artifact and exclusive equipment, the same for every build"]];
const OPT_COLUMNS = [...OPT_STATS, ...OPT_RATINGS];
const optFits = (hero) => ([k]) => !/^s\d$/.test(k) || !hero || hero.skills.includes(k); // no column for a skill without damage
const OPT_LABEL = Object.fromEntries(OPT_COLUMNS.map(([k, , tip]) => [k, tip.split(":")[0]]));
const SLOT_NAMES = ["Weapon", "Helmet", "Armor", "Necklace", "Ring", "Boots"];
const SETS_4 = ["Speed", "Attack", "Destruction", "Lifesteal", "Counter", "Rage", "Revenge", "Injury", "Protection", "Reversal", "Riposte", "Warfare", "Weakening"];
const SETS_2 = ["Health", "Defense", "Critical", "Hit", "Resist", "Unity", "Immunity", "Penetration", "Torrent", "Pursuit", "Fervor"];
const MAIN_LABEL = { AttackPercent: "Attack %", HealthPercent: "Health %", DefensePercent: "Defense %", Speed: "Speed",
  CriticalHitChancePercent: "Crit chance", CriticalHitDamagePercent: "Crit damage", EffectivenessPercent: "Effectiveness",
  EffectResistancePercent: "Resistance", Attack: "Attack", Health: "Health", Defense: "Defense" };
const FLAT = ["Attack", "Health", "Defense"], SHARE = ["AttackPercent", "HealthPercent", "DefensePercent"];
const MAINS = { Necklace: ["CriticalHitChancePercent", "CriticalHitDamagePercent", ...SHARE, ...FLAT],
  Ring: [...SHARE, "EffectivenessPercent", "EffectResistancePercent", ...FLAT], Boots: ["Speed", ...SHARE, ...FLAT] };
const FORCED_TIP = "Every piece must have one of these substats, or as many of them as you ask for, each with at least the value you type. The main stat counts too, so boots with Speed as main stat have Speed. With Modify on, this must be so before and after the swap.";
const setName = (key) => key.replace(/Set$/, "");
const heroLabel = (id) => (state.overview.optimizerHeroes.find((h) => h.heroId === id) || {}).label || "a hero that's gone";
function setIcons(items) { // full sets only, like the game counts them
  const count = {};
  for (const i of items) if (i.setKey) (count[i.set] = count[i.set] || { n: 0, key: i.setKey }).n++;
  return Object.entries(count).flatMap(([name, c]) => Array(Math.floor(c.n / (SETS_4.includes(name) ? 4 : 2))).fill(icon("set", c.key, name + " set"))).join("");
}
const optDiff = (d) => d ? ` <span class="${d > 0 ? "up" : "down"}">${d > 0 ? "+" : "−"}${optNum(Math.abs(d))}</span>` : "";
const optNum = (v) => Number(v).toLocaleString("en-US");

// The search runs as the page opens (most take under a tenth of a second) and again on Search, Reset or a column.
async function searchBuilds(hero, form) {
  const same = state.opt && state.opt.heroId === hero.heroId;
  const o = state.opt = { heroId: hero.heroId, form, result: same ? state.opt.result : null, busy: true, error: null, pick: "0",
    fromFribbels: same && state.opt.fromFribbels, own: !!form };
  if (form) store("optimize:" + hero.heroId, form); else renderFilterForm();
  renderBuilds();
  try {
    await state.saving; // a setup changed just now counts
    const r = await call("/api/optimize", { heroId: hero.heroId, form });
    if (state.opt !== o) return; // a newer search
    o.fromFribbels = r.fromFribbels;
    o.form = form || r.form;
    o.result = r;
    o.error = r.error || null;
    if (o.filter) o.pick = "0"; // Filter pressed meanwhile picked a row of the old list
  } catch (err) {
    if (state.opt !== o) return;
    o.result = null; o.error = err.message;
  }
  o.busy = false;
  if (state.route.page !== "optimize") return;
  if (!form) renderFilterForm(); // it came with the answer
  renderBuilds();
}

const optShown = () => !!($("optForm") && state.opt && selectedHero() && state.opt.heroId === selectedHero().heroId);

function renderOptimize() {
  const hero = selectedHero();
  if (!hero) { $("detail").innerHTML = GET_STARTED; return; }
  if (!hero.heroId) { $("detail").innerHTML = `${optTabs("optimize")}${optBand(hero)}${addToPlan(hero)}`; return; }
  if (!state.opt || state.opt.heroId !== hero.heroId) searchBuilds(hero, stored("optimize:" + hero.heroId, null));
  $("detail").innerHTML = `${optTabs("optimize")}<div id="optBand"></div><form id="optForm"></form><section id="optBuilds"></section>`;
  put($("optBand"), optBand(hero));
  renderFilterForm();
  renderBuilds();
}

// Heroes that aren't in the plan: in the game, but not in Fribbels and not added here.
const outsidePlan = () => state.overview.heroes.filter((h) => !h.heroId && h.unitId);
function addToPlan(hero) {
  const all = outsidePlan().filter((h) => h.wearing === 6).length;
  return `<p class="muted">${esc(hero.displayName)} isn't in your plan yet. It joins with the lowest rank and the gear it wears now. Gear worn by heroes outside the plan counts as free, so another hero's build can take it.</p>
    <div class="page-tools"><button type="button" class="primary" data-add-hero="${esc(hero.unitId)}" title="Plan gear for this hero in the app. Nothing changes in the game or in Fribbels.">Add to plan</button>
    ${all > 1 ? `<button type="button" data-add-hero="" title="${ADD_ALL_TIP}">Add all ${all} heroes that wear six pieces</button>` : ""}</div>`;
}
const ADD_ALL_TIP = "Takes every hero that wears six pieces and isn't in the plan yet into it, so their gear isn't given away for free. Nothing changes in the game or in Fribbels.";

// ---- the Optimizer tab: rank and setup, one hero's builds, several heroes ----
const optTabs = (page) => tabLinks("Optimizer", [
  ["ranks", "Rank and setup", "Which hero gets gear first, and what each one has besides gear: artifact, imprint, exclusive equipment"],
  ["optimize", "Find a build", "Search all your gear for the best build for one hero, starting with its last search", state.selected],
  ["optimize-several", "Several heroes", "Search a build for a list of heroes in one go, the highest rank first"]], page);
const rankHeroes = () => state.overview.heroes.filter((h) => h.heroId).sort((a, b) => a.rank - b.rank);
// Redraws `el` only when its content changed: a field being used or an open list stays as it is.
function put(el, html) { if (el.shown !== html) { el.innerHTML = html; el.shown = html; } }

const setupAmount = (v, stat) => /%$/.test(stat || "") ? `${v}% ${stat.slice(0, -2)}` : `${v} ${stat || ""}`;
function setupLines(s) { // what's filled in: [artifact, the rest]
  const extras = Object.keys(s.extra).length;
  return [s.artifact ? `${s.artifact}${s.level === null ? "" : ` +${s.level}`}` : "",
    [s.imprint === null ? "" : `Imprint ${setupAmount(s.imprint, s.imprintStat)}`, s.ee === null ? "" : `Exclusive ${setupAmount(s.ee, s.eeStat)}`,
      extras ? `${extras} extra stat${extras > 1 ? "s" : ""}` : ""].filter(Boolean).join(", ")];
}
function optBand(hero) {
  const lines = hero.setup ? setupLines(hero.setup).filter(Boolean) : [];
  return `<header class="hero-head el-${esc(hero.element || "none")}">${heroBand(hero, `<select id="optHero" aria-label="Hero" title="The hero to find a build for, in rank order">
      ${hero.heroId ? "" : `<option>${esc(hero.displayName)}</option>`}${rankHeroes().map((h) => `<option value="${esc(h.key)}" ${h.key === hero.key ? "selected" : ""}>#${h.rank} ${esc(h.displayName)}</option>`).join("")}</select>
    <div class="hero-meta">${hero.setup ? `<span>${esc(lines.join(", ")) || "No artifact or imprint filled in"}</span> <a href="#/ranks/${encodeURIComponent(hero.key)}" title="Change its rank, artifact, imprint and exclusive equipment. They count in every number here.">Change setup</a>` : ""}
      <a href="#/hero/${encodeURIComponent(hero.key)}" title="The planned gear, where to find it, and Equip">Gear and Equip</a></div>`)}</header>`;
}

// A list to add one hero, or every hero that wears six pieces.
const rankAdd = (outside, six) => !outside.length ? "" : `<select id="rankAddHero" aria-label="Add a hero to the plan" title="Heroes in your gear load that aren't in the plan. They join with the lowest rank and the gear they wear now. Until then their gear counts as free.">
  <option value="">Add a hero…</option>${six > 1 ? `<option value="all">All ${six} that wear six pieces</option>` : ""}
  ${[...outside].sort((a, b) => a.displayName.localeCompare(b.displayName)).map((h) => `<option value="${esc(h.key)}">${esc(h.displayName)}</option>`).join("")}</select>`;
function renderRanks() {
  const all = rankHeroes(), hero = all.find((h) => h.key === state.selected) || all[0], q = state.rankSearch.toLowerCase();
  const outside = outsidePlan(), six = outside.filter((h) => h.wearing === 6).length;
  if (!all.length) {
    $("detail").innerHTML = `${optTabs("ranks")}${outside.length ? `<p class="muted">Your plan is empty. Add the heroes you want builds for: each joins with the gear it wears now, and you can rank them afterwards.</p>${rankAdd(outside, six)}` : GET_STARTED}`;
    return;
  }
  if (!$("rankList")) {
    $("detail").innerHTML = `${optTabs("ranks")}<div class="ranks"><section><div class="page-tools">
        <input id="rankSearch" type="search" placeholder="Search heroes" aria-label="Search heroes" value="${esc(state.rankSearch)}"><span id="rankAdd"></span><span id="rankReset"></span></div>
      <div id="rankList" class="table-wrap"></div></section><aside id="rankPanel"></aside></div>`;
  }
  put($("rankAdd"), rankAdd(outside, six));
  put($("rankReset"), state.overview.rankChanged ? `<button type="button" id="rankUndo" title="Forget the ranks changed here and use the order of Fribbels' Heroes tab again">Back to Fribbels' order</button>` : "");
  const stats = ["atk", "hp", "def", "spd", "cr", "cd", "eff", "res"];
  const row = (h) => { const [artifact, rest] = setupLines(h.setup);
    return `<tr data-rank-hero="${esc(h.key)}" class="${h === hero ? "on" : ""}">
      <td><input type="number" min="1" max="${all.length}" value="${h.rank}" data-rank="${esc(h.heroId)}" aria-label="Rank of ${esc(h.displayName)}" title="Type another place and press Enter. 1 gets its gear first."></td>
      <td><span class="rf-hero hero-card ${elClass(h)}">${face(h)}<button type="button" class="link name" title="Show ${esc(h.displayName)}'s setup on the right">${esc(h.displayName)}</button></span></td>
      <td class="rank-setup" title="${esc([artifact, rest].filter(Boolean).join(", "))}">${h.setup ? picture("artifact", h.setup.artifact) : ""}${artifact || rest ? `${esc(artifact || "No artifact")}<span class="muted">${esc(rest)}</span>` : `<span class="muted">Not filled in</span>`}</td>
      ${stats.map((k) => `<td class="rank-stat">${h.stats[k] === undefined || h.stats[k] === null ? "" : optNum(h.stats[k])}</td>`).join("")}
      <td><button type="button" data-rank-go="${esc(h.key)}" title="Find a build for ${esc(h.displayName)}">Optimize</button></td></tr>`; };
  const shown = all.filter((h) => !q || h.displayName.toLowerCase().includes(q) || h.name.toLowerCase().includes(q));
  const at = $("rankList").contains(document.activeElement) ? document.activeElement : null;
  if (!at || !at.matches("input") || at.value === at.defaultValue) put($("rankList"), !shown.length ? `<p class="muted">No hero called that.</p>` : `<table class="reforge-table rank-table"><thead><tr><th title="1 gets its gear first. Changing one moves the others along.">Rank</th><th>Hero</th><th>Setup</th>
    ${["Atk", "HP", "Def", "Spd", "CC", "CD", "Eff", "Res"].map((n) => `<th class="rank-stat">${statName(n)}</th>`).join("")}<th></th></tr></thead><tbody>${shown.map(row).join("")}</tbody></table>`); // not while a rank is being typed
  if (at && !at.isConnected) { // the focus goes with the hero's row
    const now = document.querySelector(`tr[data-rank-hero="${CSS.escape(at.closest("tr").dataset.rankHero)}"] ${at.matches("input") ? "input" : at.matches(".name") ? ".name" : "[data-rank-go]"}`);
    if (now) { now.focus(); if (now.select) now.select(); }
  }
  renderSetup(hero);
}
function pickRank(key) { // stays in place: no new page, so no jump to the top
  state.selected = state.route.key = key;
  store("selectedKey", key);
  history.replaceState(null, "", "#/ranks/" + encodeURIComponent(key));
  render();
}
async function setRank(body) {
  let data = state.overview;
  try { data = await call("/api/settings", { rank: body }); hideMessage(); } catch (err) { showMessage(err.message); }
  if ($("rankList")) $("rankList").shown = null; // the number typed may not be the one it got
  setOverview(data);
}

// The picked hero's artifact, imprint, exclusive equipment and extra stats (setups.py). Drawn once per hero, so a
// redraw never throws away what is being typed.
function renderSetup(hero) {
  const box = $("rankPanel");
  // `seen`: the overview's setup it was read with. Another one now = changed in Fribbels: read it again.
  const s = state.setup && state.setup.heroId === hero.heroId && state.setup.seen === JSON.stringify(hero.setup) ? state.setup : null;
  if (!s) loadSetup(hero);
  if (box.dataset.hero !== hero.heroId || box.setup !== s) {
    box.dataset.hero = hero.heroId; box.setup = s;
    const list = (name, label, tip, chosen, options) => { // options: [value, text]; one the save has but the hero data doesn't stays
      if (chosen !== null && !options.some(([v]) => v === chosen)) options = [[chosen, String(chosen)], ...options];
      return `<label title="${esc(tip)}"><span>${label}</span><select name="${name}" ${options.length ? "" : "disabled"}><option value="">none</option>
        ${options.map(([v, text]) => `<option value="${esc(v)}" ${v === chosen ? "selected" : ""}>${esc(text)}</option>`).join("")}</select></label>`; };
    const extras = s && Object.keys(s.extra).length;
    box.innerHTML = `<div class="rank-hero hero-card ${elClass(hero)}">${face(hero)}<h2>${esc(hero.displayName)}</h2></div>${!s ? `<p class="muted">Loading…</p>` : `<form id="optSetup">${picture("card", s.artifact)}
      ${list("artifact", "Artifact", "The artifact the hero carries. Only its attack, health and defense count, not its skill.", s.artifact, s.artifacts.map((n) => [n, n]))}
      <label title="0 to 30"><span>Artifact level</span><input type="number" name="level" min="0" max="30" value="${esc(s.level)}"></label>
      ${list("imprint", "Imprint", s.imprintStat ? "The hero's own imprint (Imprint Concentration), not the one for its team" : "This hero's imprint isn't in the hero data", s.imprint, s.imprints.map(([v, g]) => [v, `${g}: ${setupAmount(v, s.imprintStat)}`]))}
      ${list("ee", "Exclusive equipment", s.eeStat ? "The main stat on the hero's exclusive equipment" : "This hero has no exclusive equipment in the hero data", s.ee, s.ees.map((v) => [v, setupAmount(v, s.eeStat)]))}
      <details ${extras ? "open" : ""}><summary title="For anything else that changes the stats, like a skill that raises attack. 'Final' ones multiply the total, gear included.">Extra stats</summary>
        <div class="extra-stats">${Object.entries(s.extras).map(([k, label]) => `<label><span>${esc(label)}</span><input type="number" step="${/^bonus(Atk|Def|Hp|Speed)$/.test(k) ? 1 : "any"}" min="0" name="${k}" value="${esc(s.extra[k])}"></label>`).join("")}</div></details>
      <button type="button" data-rank-go="${esc(hero.key)}" class="primary" title="Find a build for ${esc(hero.displayName)} with this setup">Optimize ${esc(hero.displayName)}</button>
      <p id="setupOwn"></p>${hero.createdHere ? removeButton(hero) : ""}</form>`}`;
  }
  if (s) put($("setupOwn"), s.own ? `<span class="muted">Changed in this app.</span> <button type="button" id="optSetupReset" class="link" title="Forget the setup made here${hero.createdHere || !state.overview.savePath ? "" : " and use the one in Fribbels again"}">${hero.createdHere || !state.overview.savePath ? "Clear" : "Back to Fribbels' setup"}</button>` : `<span class="muted">Changes are saved as you make them.</span>`);
}
const seenSetup = (data, heroId) => JSON.stringify((data.heroes.find((h) => h.heroId === heroId) || {}).setup);
async function loadSetup(hero) {
  if (state.setupFor === hero.heroId) return; // on its way
  state.setupFor = hero.heroId;
  try {
    await state.saving;
    const s = await call("/api/hero-setup", { heroId: hero.heroId });
    if (state.setupFor === hero.heroId) state.setup = { ...s, seen: seenSetup(state.overview, hero.heroId) };
  } catch (err) { showMessage(err.message); return; } // setupFor stays: no asking again on every redraw
  if (state.setupFor === hero.heroId) state.setupFor = null;
  if (state.route.page === "ranks") render();
}
// One after the other, so the last change made is the last one saved.
function saveSetup(s, setup) {
  state.saving = state.saving.then(async () => {
    try {
      const data = await call("/api/settings", { setup: { heroId: s.heroId, ...setup } });
      hideMessage();
      if (setup.reset) { if (state.setup === s) state.setup = null; } else { s.own = true; s.seen = seenSetup(data, s.heroId); }
      setOverview(data);
    } catch (err) { showMessage(err.message); }
  });
}
function submitSetup(form) { // also as the page goes away, when a number was still being typed
  const s = form.parentNode.setup;
  const value = (name) => form.elements[name].value === "" ? null : Number(form.elements[name].value);
  const extra = Object.fromEntries(Object.keys(s.extras).map((k) => [k, value(k)]).filter(([, v]) => v !== null));
  saveSetup(s, { artifact: form.elements.artifact.value || null, level: value("level"), imprint: value("imprint"), ee: value("ee"), extra });
}

function searchAgain(hero) {
  if (state.route.page === "optimize" && state.opt && state.opt.heroId === hero.heroId) searchBuilds(hero, state.opt.form);
}
// Chosen values as chips, and a list to add one more. `path`: where they are in the form ("sets.0", "mains.Ring").
function optPicker(path, label, chosen, options, name, tip, any = "any") {
  const option = (v) => `<option value="${esc(v)}">${esc(name(v))}</option>`;
  const left = options.map(([group, values]) => [group, values.filter((v) => !chosen.includes(v))]);
  return `<div class="opt-pick" title="${esc(tip)}"><span class="opt-label">${label}</span>
    ${chosen.map((v) => optChip(path, v, name(v))).join("")}
    <select data-opt-add="${path}" aria-label="${esc(label)}: add"><option value="">${chosen.length ? "or…" : any}</option>
    ${left.map(([group, values]) => group ? `<optgroup label="${group}">${values.map(option).join("")}</optgroup>` : values.map(option).join("")).join("")}</select></div>`;
}
const optChip = (path, value, text) => `<button type="button" class="opt-chip" data-opt-del="${path}" data-value="${esc(value)}" title="Remove ${esc(text)}">${esc(text)} ✕</button>`;

function renderFilterForm() {
  const box = $("optForm"), f = state.opt && state.opt.form;
  if (!box) return;
  if (!f) { box.innerHTML = `<p class="muted">${state.opt && state.opt.busy ? "Searching…" : ""}</p>`; return; }
  while (f.sets.length < 3) f.sets.push([]);
  Object.assign(f, { mods: 0, gem: "mid", mod_rolls: 2, mod_to: [], mod_keep: [], forced: {}, ...f }); // a search stored before there were these
  const sets = [["4 pieces", SETS_4.map((s) => s + "Set")], ["2 pieces", SETS_2.map((s) => s + "Set")]];
  const num = (path, value, tip, extra = "") => `<input type="number" step="any" data-opt-num="${path}" value="${esc(value)}" aria-label="${esc(tip)}" title="${esc(tip)}" ${extra}>`;
  const slide = (path, value, tip, min, max, step) => `<span class="opt-slide" title="${esc(tip)}"><input type="range" data-opt-num="${path}" class="${Number(value) ? "" : "zero"}" min="${Math.min(min, value)}" max="${Math.max(max, value)}" step="${step}" value="${esc(value)}" aria-label="${esc(tip)}"><output>${esc(value)}</output></span>`;
  const limit = ([key, label, tip]) => { const [lo, hi] = f.limits[key] || [];
    return `<th scope="row" title="${esc(tip)}">${statName(label)}</th><td>${num(`limits.${key}.0`, lo, `Lowest ${OPT_LABEL[key]} allowed`)}</td><td>${num(`limits.${key}.1`, hi, `Highest ${OPT_LABEL[key]} allowed`)}</td>`; };
  const check = (key, label, tip) => `<label title="${tip}"><input type="checkbox" data-opt-check="${key}" ${f[key] ? "checked" : ""}> ${label}</label>`;
  const without = [...f.exclude_sets.map((s) => optChip("exclude_sets", s, `no ${setName(s)}`)),
    ...f.exclude_heroes.map((h) => optChip("exclude_heroes", h, `not from ${heroLabel(h)}`)),
    ...(f.min_enhance > 0 ? [optChip("min_enhance", "", `only +${f.min_enhance} or higher`)] : [])];
  const forced = Object.keys(f.forced).length;
  const choose = (attr, value, options, tip) => `<select ${attr} aria-label="${esc(tip)}" title="${esc(tip)}">${options.map(([v, text]) => `<option value="${v}" ${String(v) === String(value) ? "selected" : ""}>${text}</option>`).join("")}</select>`;
  const kinds = [["", Object.keys(MAIN_LABEL)]], kindName = (k) => MAIN_LABEL[k];
  const modify = `<div class="opt-pick" title="Count on swapping one substat of a piece with a modification gem. Only for +15 gear. A piece that was modified before can only change that same substat again."><span class="opt-label">Modify</span>
      ${choose(`data-opt-num="mods"`, f.mods, [[0, "no pieces"], [1, "1 piece at most"], ...[2, 3, 4, 5, 6].map((n) => [n, `${n} pieces at most`])], "How many pieces of the build may get a substat modification")}</div>
    ${!f.mods ? "" : `<div class="opt-pick"><span class="opt-label">Gem gives</span>${choose(`data-opt-text="gem"`, f.gem, [["low", "lowest value"], ["mid", "average value"], ["high", "highest value (Epic gem)"]], "What to count on. A Greater gem gives a random value in a range, an Epic gem always the highest.")}</div>
    <div class="opt-pick"><span class="opt-label">Substats with</span>${choose(`data-opt-num="mod_rolls"`, f.mod_rolls, [[1, "1 roll"], ...[2, 3, 4, 5].map((n) => [n, `up to ${n} rolls`])], "Only swap substats that were rolled this often, the first roll included. The more rolls a substat has, the more a swap loses.")}</div>
    ${optPicker("mod_to", "Swap to", f.mod_to, kinds, kindName, "The new substat: one of these. Any: whatever makes the build better.")}
    ${optPicker("mod_keep", "Never swap", f.mod_keep, kinds, kindName, "Substats to leave alone. Without a choice these are the ones with a priority above 0, but not flat Attack, Health and Defense.", "those with a priority")}`}`;
  box.innerHTML = `<div class="opt-grid">
    <div class="opt-col">
      ${[0, 1, 2].map((n) => optPicker(`sets.${n}`, n ? "and" : "Sets", f.sets[n], sets, setName, "The build must have one of these sets. Pick the same 2-piece set in two rows for 4 pieces of it. Leave a row on any for free pieces.")).join("")}
      ${Object.entries(MAINS).map(([slot, kinds]) => optPicker(`mains.${slot}`, slot, f.mains[slot] || [], [["", kinds]], (k) => MAIN_LABEL[k] || k, `Main stat of the ${slot.toLowerCase()}: one of these`)).join("")}
      <div class="opt-pick" title="${FORCED_TIP}"><span class="opt-label">Substats</span>
        ${Object.entries(f.forced).map(([s, least]) => `<span class="opt-forced">${optChip("forced", s, MAIN_LABEL[s])}${num(`forced.${s}`, least, `Lowest ${MAIN_LABEL[s]} on a piece. Empty = any.`, `min="0" placeholder="any"`)}</span>`).join("")}
        <select data-opt-add="forced" aria-label="Substats every piece must have: add"><option value="">${forced ? "or…" : "any"}</option>${Object.entries(MAIN_LABEL).filter(([s]) => !(s in f.forced)).map(([s, label]) => `<option value="${s}">${label}</option>`).join("")}</select>
        ${forced > 1 ? `<label>at least <select data-opt-num="forced_count" aria-label="How many of these substats every piece must have">${Array.from({ length: Math.min(forced, 5) }, (_, n) => `<option ${n + 1 === Math.min(f.forced_count || 1, forced) ? "selected" : ""}>${n + 1}</option>`).join("")}</select> per piece</label>` : ""}</div>
      <div class="opt-checks">
        ${check("reforge", "Count gear as reforged", "Level 85 gear at +15 counts with the stats it gets once you reforge it")}
        ${check("equipped", "Use gear planned for other heroes", "Off: only gear that isn't in any hero's build")}
        ${check("lower_ranked_only", "but only from lower-ranked heroes", "Heroes with a higher rank keep their gear")}
        ${check("locked", "Use gear locked in Fribbels", "Gear you locked in Fribbels' Gear tab")}
        ${check("keep_current", "Keep the planned pieces", "Keep the pieces this hero's build has now and search only the empty slots")}
      </div>
      ${modify}
      ${without.length ? `<div class="opt-pick"><span class="opt-label">Without</span>${without.join("")}</div>` : ""}
    </div>
    <table class="opt-limits"><thead><tr><th></th><th>Min</th><th>Max</th><th title="How much each substat is worth when the gear is ranked for Top %. 0 = nothing, negative = unwanted.">Priority</th></tr></thead>
      <tbody>${OPT_STATS.map((s) => `<tr>${limit(s)}<td>${slide(`priority.${s[0]}`, f.priority[s[0]] || 0, `How much ${s[2]} counts when the gear is ranked for the top %. 0 = nothing, below 0 = unwanted.`, -1, 3, 0.1)}</td></tr>`).join("")}
      <tr><th scope="row" colspan="3" title="Only the best part of each slot's gear is searched, ranked by the priorities above. At 100 all gear is searched and the priorities make no difference.">Search the top % by priority</th><td>${slide("top", f.top, "Top % of each slot's gear to search", 1, 100, 1)}</td></tr></tbody></table>
    <table class="opt-limits"><thead><tr><th></th><th>Min</th><th>Max</th></tr></thead><tbody>${OPT_RATINGS.filter(optFits(selectedHero())).map((s) => `<tr>${limit(s)}</tr>`).join("")}</tbody></table>
  </div>
  <div class="page-tools"><button type="submit" class="primary" title="Find the best builds with these filters. It never changes anything in Fribbels or the game.">Search</button>
    <button type="button" id="optFilter" title="Hide the builds below that don't fit Min and Max, without a new search. Every other setting needs a Search.">Filter</button>
    <span id="optFrom" class="page-tools"></span></div>`;
}

const fitsLimits = (stats, limits) => Object.entries(limits).every(([k, [lo, hi]]) => (lo === null || stats[k] >= lo) && (hi === null || stats[k] <= hi));

function renderBuilds() {
  const box = $("optBuilds"), o = state.opt;
  if (!box || !o) return;
  if ($("optFrom") && !o.busy) $("optFrom").innerHTML = `<button type="button" id="optReset" title="${o.fromFribbels ? "Fill the filters in from this hero's last search in Fribbels again" : "Clear every filter"}">${o.fromFribbels ? "Reset to Fribbels' search" : "Clear filters"}</button>
    <span class="muted">${o.own ? "Your last search here." : o.fromFribbels
      ? "Filled in from this hero's last search in Fribbels. Not copied: his filters on gear score, CP, skill damage, forced substats and substat modifications."
      : "No saved search in Fribbels for this hero."}</span>`;
  const r = o.result;
  if (o.busy && (!r || !o.form)) { box.innerHTML = o.form ? `<p class="muted">Searching…</p>` : ""; return; }
  const problem = o.error ? `<div class="read-msg bad">${esc(o.error)}</div>` : "";
  if (!r) { box.innerHTML = problem; return; }
  const builds = r.builds || [];
  const fits = builds.map((b, n) => n).filter((n) => !o.filter || fitsLimits(builds[n].stats, o.filter));
  const out = r.leftOut ? ` <span title="Sold, extracted or in storage since Fribbels' last import, or entered in Fribbels by hand: Equip couldn't find them.">${optNum(r.leftOut)} that aren't in your gear load left out.</span>` : "";
  const gone = !r.savedGone.length ? "" : `<div class="opt-pick opt-gone" title="They use gear that isn't in your gear load, or were saved in Fribbels with substat modifications, which the app can't read. Without a ✕: change it in Fribbels."><span class="muted">Saved builds that can't be used here:</span>
    ${r.savedGone.map((b, n) => b.key ? `<button type="button" class="opt-chip" data-opt-gone="${n}" title="Remove ${esc(b.name)}">${esc(b.name)} ✕</button>` : `<span>${esc(b.name)}</span>`).join("")}</div>`;
  const waiting = o.busy && !r.candidates; // the search before this one gave an error
  const late = o.error || waiting || r.complete ? "" : `<div class="note-box">Stopped after ${Math.round(r.seconds)} seconds, so there may be better builds. A higher minimum or a lower Top % makes the search faster.</div>`;
  const sort = o.form.sort;
  const found = waiting ? `<p class="muted">Searching…</p>` : o.error ? problem : builds.length && o.filter
    ? `<p class="muted"><b>${fits.length || "None"} of the ${builds.length} builds found</b> ${fits.length === 1 ? "fits" : "fit"} Min and Max.${out} <b>Search</b> looks for more that do.${o.busy ? " Searching…" : ""}</p>` : builds.length
    ? `<p class="muted">The ${builds.length === 1 ? "only build that fits" : `best ${builds.length} builds by <b>${esc(OPT_LABEL[sort])}</b>`}, from ${optNum(Object.values(r.candidates).reduce((n, c) => n + c, 0))} of ${optNum(r.itemCount)} items.${out} Click a column to find the best builds by it.${o.busy ? " Searching…" : ""}</p>`
    : `<div class="empty-note"><b>No build fits these filters.</b> Gear left to choose from: ${SLOT_NAMES.map((s) => `${s} ${r.candidates[s]}`).join(", ")}. Lower a minimum, allow more main stats or raise Top %.${out}</div>`;
  if (!fits.length && !r.saved.length && !r.current) { box.innerHTML = late + found + gone; return; }
  const columns = OPT_COLUMNS.filter(optFits(selectedHero()));
  const cells = (stats) => columns.map(([k]) => `<td class="${k === sort ? "by" : ""}">${optNum(stats[k])}</td>`).join("");
  const taken = (b) => b.items.filter((id) => { const w = r.items[id].ownerId; return w && w !== selectedHero().heroId; }).length;
  const swaps = builds.some(swapCount);
  const row = (pick, b, label, tip, cls = "") => `<tr data-opt-pick="${pick}" class="${cls}"><td><button type="button" class="link" title="${esc(tip)}">${esc(label)}</button></td><td>${setIcons(b.items.map((id) => r.items[id]))}</td>${cells(b.stats)}<td>${taken(b) || ""}</td>${swaps ? `<td>${swapCount(b) || ""}</td>` : ""}</tr>`;
  if (!pickedBuild() || (builds[o.pick] && !fits.includes(Number(o.pick)))) o.pick = fits.length ? String(fits[0]) : r.current ? "now" : "s0";
  box.innerHTML = `${late}${found}${gone}
    <div class="table-wrap opt-results"><table class="reforge-table"><thead><tr><th></th><th>Sets</th>${columns.map(([k, label, tip]) => `<th aria-sort="${k === sort ? "descending" : "none"}"><button type="button" class="link" data-opt-sort="${k}" title="${esc(tip)}. Click to find the best builds by this.">${label}${k === sort ? " ↓" : ""}</button></th>`).join("")}<th title="Pieces planned for other heroes now">Taken</th>${swaps ? `<th title="Pieces this build wants a substat modification on">Modify</th>` : ""}</tr>
      ${r.current ? row("now", r.current, "Now", `The build this hero has planned now${r.current.items.length < 6 ? ` (${r.current.items.length} of 6 pieces)` : ""}. Click to show its gear below.`, "opt-current") : ""}</thead>
      <tbody>${r.saved.map((b, n) => row("s" + n, b, "★ " + b.name, "A build you saved. Click to show its gear below.", "opt-saved")).join("")}
      ${fits.map((n) => row(n, builds[n], n + 1, "Show this build's gear below")).join("")}</tbody></table></div>
    <div id="optBuild"></div>`;
  renderBuild();
}

// The build shown below the table. `pick`: "now", "s0" (saved) or "0" (found).
function pickedBuild() {
  const { result: r, pick } = state.opt;
  return pick === "now" ? r.current : pick[0] === "s" ? r.saved[pick.slice(1)] : (r.builds || [])[pick];
}
const swapCount = (b) => Object.keys(b.mods || {}).length;
// The chosen build's modifications by in-game item ID, for the plan (server.py: _plan_swaps). `items`: with their ID.
const buildMods = (b, items) => Object.fromEntries(items.filter((i) => b.mods && b.mods[i.id]).map((i) => [i.ingameId, b.mods[i.id]]));
const buildGear = (b) => Object.fromEntries(b.items.map((id) => { const i = state.opt.result.items[id]; return [i.gear, i.ingameId]; }));
const savedLike = (b) => state.opt.result.saved.findIndex((s) => b.items.length === 6 && s.items.every((id) => b.items.includes(id)));

// Who has the piece on in the game right now (the plan can say something else).
function wornBy(item) {
  if (!state.overview.scan) return ""; // without a gear load, which hero a game unit is would be a guess from the plan
  const hero = item.ingameId && state.overview.heroes.find((h) => h.slots.some((s) => s.current && s.current.ingameId === item.ingameId));
  if (hero) return `<div class="note worn-by" title="${esc(hero.displayName)} has this piece on in the game now, by your latest gear load">${portrait(hero)}<span>Worn by <b>${esc(hero.displayName)}</b></span></div>`;
  return !item.storage ? `<div class="note worn-by" title="This piece is in your inventory, by your latest gear load">Nobody wears it</div>` : "";
}

function renderBuild() {
  const { result: r, pick } = state.opt, hero = selectedHero(), b = pickedBuild();
  document.querySelectorAll("[data-opt-pick]").forEach((row) => row.classList.toggle("on", row.dataset.optPick === pick));
  const now = r.current;
  const planned = pick === "now" || (!swapCount(b) && now && now.items.length === 6 && b.items.every((id) => now.items.includes(id)));
  const saved = r.saved[savedLike(b)];
  const stats = OPT_COLUMNS.filter(optFits(hero)).map(([k, label, tip]) => { const d = now ? b.stats[k] - now.stats[k] : 0;
    return `<span class="stat" title="${esc(tip)}${now ? `. Planned now: ${optNum(now.stats[k])}` : ""}"><span class="k">${label}</span> <b>${optNum(b.stats[k])}</b>${optDiff(d)}</span>`; }).join("");
  const cards = b.items.map((id) => { const i = { ...r.items[id] }, swap = (b.mods || {})[id];
    if (swap) i.substats = i.substats.map((s) => s.type === swap.from ? { ...s, swap: swap.text } : s);
    const note = i.ownerId === hero.heroId ? `<span class="badge equipped">Planned now</span>` : i.ownerId ? `<span class="badge on_other_hero" title="It comes off that hero's build if you use this one">Planned for ${esc(heroLabel(i.ownerId))}</span>` : "";
    return `<section class="slot"><div class="slot-head"><span class="slot-name">${icon("gear", i.gear.toLowerCase(), i.gear)}${esc(i.gear)}</span><span>${i.storage ? `<span class="badge in_storage" title="Move it to your inventory in game before you equip">In storage</span> ` : ""}${note}</span></div>${itemBlock(i, null)}${wornBy(i)}</section>`; }).join("");
  $("optBuild").innerHTML = `<div class="page-tools opt-chosen"><h2 class="box-title">${pick === "now" ? "Planned now" : saved ? esc(saved.name) : `Build ${Number(pick) + 1}`}</h2>
      <button type="button" id="optUse" class="primary" ${planned ? "disabled" : ""} title="${planned ? "This is the build the hero has planned already" : `Make this ${esc(hero.displayName)}'s planned build in the app. Nothing changes in the game until you press Equip, and nothing in Fribbels until you export.`}">${planned ? "Planned already" : "Use this build"}</button>
      ${b.items.length < 6 ? "" : `<form id="optSave"><input type="text" name="name" maxlength="40" placeholder="${esc(hero.name)}" value="${esc(saved && saved.name)}" aria-label="Name of the saved build" title="A name for this build">
        <button type="submit" title="${saved ? "Give this saved build the name on the left" : `Keep this build in the list of this hero's saved builds, to use it later. It doesn't reserve the gear${swapCount(b) ? ", and it's saved without the modifications" : ""}. Export to Fribbels saves it there too.`}">${saved ? "Rename" : "Save build"}</button>
        ${saved ? `<button type="button" id="optUnsave" title="Take this build off the saved builds. The gear and the plan don't change.">Remove</button>` : ""}</form>`}</div>
    <div class="hero-stats">${stats}</div><div class="slots">${cards}</div>`;
}

// `name` null = remove it from the saved builds.
async function saveBuild(name) {
  const hero = selectedHero(), o = state.opt, r = o.result, b = pickedBuild(), busy = o.busy, at = savedLike(b);
  try {
    const data = await call("/api/settings", { saveBuild: { heroId: hero.heroId, gear: buildGear(b), name } });
    hideMessage();
    setOverview(data);
    if (swapCount(b)) return searchAgain(hero); // it's saved without its modifications, so with other stats
    const entry = { ...b, name: (name || "").trim() || hero.name };
    if (name === null) r.saved.splice(at, 1);
    else if (at < 0) r.saved.push(entry); else r.saved[at] = entry;
    if (name === null && o.pick[0] === "s") o.pick = "now"; // its row is gone
    if (busy || state.opt !== o) searchAgain(hero); else renderBuilds(); // a search under way may not know this change
  } catch (err) { showMessage(err.message); }
}
async function removeGone(key) {
  const hero = selectedHero();
  try {
    setOverview(await call("/api/settings", { saveBuild: { heroId: hero.heroId, key, name: null } }));
    hideMessage();
    searchAgain(hero);
  } catch (err) { showMessage(err.message); }
}

async function useBuild() {
  const hero = selectedHero(), { result: r } = state.opt, b = pickedBuild();
  const losers = [...new Set(b.items.map((id) => r.items[id].ownerId).filter((id) => id && id !== hero.heroId))].map((id) => esc(heroLabel(id)));
  try {
    const data = await call("/api/settings", { keep: { heroId: hero.heroId, gear: buildGear(b), mods: buildMods(b, Object.values(r.items)) } });
    hideMessage();
    go("#/hero/" + encodeURIComponent(hero.key));
    setOverview(data);
    showNotice(`This is ${esc(hero.displayName)}'s build now. Press <b>Equip</b> to put it on${exportTip("; <b>Export to Fribbels</b> saves it there")}.${losers.length ? ` It takes gear from ${losers.join(", ")}.` : ""}${swapCount(b) ? ` It counts on a modification of ${swapCount(b)} substat${swapCount(b) === 1 ? "" : "s"}, marked <b>Modify</b> below. Do that in game and load your gear again before you equip.` : ""}`);
  } catch (err) { showMessage(err.message); }
}

// ---- the best build for several heroes, by rank (server.py: optimize_several) ----
const manyForm = (h) => stored("optimize:" + h.heroId, null); // the last search on the hero's Optimize page
const manyHeroes = () => state.overview.heroes.filter((h) => h.heroId && (h.searched || manyForm(h))).sort((a, b) => a.rank - b.rank);

function renderMany() {
  const m = state.many, heroes = manyHeroes(), on = heroes.filter((h) => state.manyOn.has(h.heroId));
  const busy = m && m.busy, usable = m && m.losers && !m.stale && m.rows.some((r) => r.stats);
  const row = (r) => {
    const hero = state.overview.heroes.find((h) => h.heroId === r.heroId), sort = r.form && r.form.sort;
    const name = `<td><a href="#/optimize/${encodeURIComponent(hero ? hero.key : "")}" title="Open this hero under Find a build, to change its filters or pick another build">${esc(heroLabel(r.heroId))}</a></td>`;
    const by = `<td>${r.form ? `<select data-many-sort="${esc(r.heroId)}" ${busy ? "disabled" : ""} aria-label="Best by" title="What the best build is picked by. After a change, search again.">
      ${OPT_COLUMNS.filter(optFits(hero)).map(([k]) => `<option value="${k}" ${k === sort ? "selected" : ""}>${esc(OPT_LABEL[k])}</option>`).join("")}</select>` : ""}</td>`;
    if (r.error) return `<tr>${name}${by}<td colspan="${OPT_STATS.length + 3}" class="many-note"><span class="down">${esc(r.error)}</span></td></tr>`;
    const stored = r.items.filter((i) => i.storage).length;
    const note = [r.same ? "planned already" : "", stored ? `${stored} in storage` : "", swapCount(r) ? `${swapCount(r)} to modify` : "", r.complete ? "" : "stopped early, there may be better"].filter(Boolean).join(", ");
    return `<tr>${name}${by}<td class="by" title="${r.now ? `Planned now: ${optNum(r.now[sort])}` : "No gear planned now"}">${optNum(r.stats[sort])}${r.now ? optDiff(r.stats[sort] - r.now[sort]) : ""}</td>
      <td>${setIcons(r.items)}</td>${OPT_STATS.map(([k]) => `<td>${optNum(r.stats[k])}</td>`).join("")}<td class="many-note muted">${note}</td></tr>`; };
  const losers = m && m.losers && m.losers.length ? `<div class="note-box">Loses planned gear to these builds: ${m.losers.map((l) => `${esc(heroLabel(l.heroId))} (${l.left} piece${l.left === 1 ? "" : "s"} left)`).join(", ")}.${m.losers.some((l) => !m.rows.some((r) => r.heroId === l.heroId)) ? " Tick the others too to find them new builds." : ""}</div>` : "";
  const results = !m ? "" : `
    ${m.error ? `<div class="read-msg bad">${esc(m.error)}</div>` : ""}
    ${busy ? `<p class="muted">Searching… ${m.rows.length} of ${m.total} heroes done.</p>` : ""}
    ${m.stale && m.rows.length ? `<p class="muted">Something may have changed since this search. Search again to use the builds.</p>` : ""}
    ${m.rows.length ? `<div id="manyTable" class="table-wrap opt-results"><table class="reforge-table many"><thead><tr><th>Hero</th><th>Best by</th><th title="The stat it was picked by, and the difference with the build planned now">Result</th><th>Sets</th>
      ${OPT_STATS.map(([, label, tip]) => `<th title="${esc(tip)}">${label}</th>`).join("")}<th></th></tr></thead><tbody>${m.rows.map(row).join("")}</tbody></table></div>` : ""}${losers}`;
  const none = state.overview.heroes.filter((h) => h.heroId && !h.searched && !manyForm(h));
  const at = $("manyTable") && $("manyTable").scrollTop; // the page redraws every few seconds
  $("detail").innerHTML = `
    ${optTabs("optimize-several")}
    <p class="muted">Finds the best build for each ticked hero, the highest rank first. Gear that one hero gets is left alone by the next. The filters are the hero's last search under <b>Find a build</b>, or else in Fribbels.</p>
    <div class="page-tools">
      ${busy ? `<button type="button" id="manyStop" class="primary" title="Stop searching. Nothing has changed yet.">■ Stop</button>`
        : `<button type="button" id="manySearch" class="${usable ? "" : "primary"}" ${on.length ? "" : "disabled"} title="${on.length ? "Search a build for each ticked hero. Nothing changes until you press Use these builds." : "Tick at least one hero first"}">Search (${on.length})</button>`}
      <button type="button" id="manyUse" class="${usable ? "primary" : ""}" ${usable ? "" : "disabled"} title="Make these the heroes' planned builds in the app, and go to Equip several heroes with them ticked. Nothing changes in the game until you press Start there, and nothing in Fribbels until you export.">Use these builds</button>
      <button type="button" id="manyAll" ${busy || !heroes.length ? "disabled" : ""} title="Tick every hero in the list">Tick all</button>
      <button type="button" id="manyNone" ${busy || !on.length ? "disabled" : ""} title="Untick everyone">Untick all</button>
    </div>${results}
    ${heroes.length ? `<ul class="fleet-list">${heroes.map((h) => `<li><label class="hero-card ${elClass(h)}"><input type="checkbox" data-many="${esc(h.heroId)}" ${state.manyOn.has(h.heroId) ? "checked" : ""} ${busy ? "disabled" : ""}>
      ${face(h)} <span class="name">${esc(h.displayName)}</span> <span class="muted" title="Rank: change it under Rank and setup">#${h.rank}</span></label></li>`).join("")}</ul>`
      : `<div class="empty-note">No hero has filters yet. Search once under <b>Find a build</b>, or in Fribbels.</div>`}
    ${heroes.length && none.length ? `<p class="note" title="Search once under Find a build, and they show up here">Without filters, left out: ${none.map((h) => esc(h.displayName)).join(", ")}</p>` : ""}`;
  if (at && $("manyTable")) $("manyTable").scrollTop = at;
}
function tickMany(ids) {
  state.manyOn = new Set(ids);
  store("manyOn", [...state.manyOn]);
  renderMany();
}

// The answer comes one line per hero, so the page fills up as the searches end.
async function searchMany() {
  const forms = Object.fromEntries(manyHeroes().filter((h) => state.manyOn.has(h.heroId)).map((h) => [h.heroId, manyForm(h)]));
  const m = state.many = { rows: [], total: Object.keys(forms).length, busy: true, stale: false, losers: null, error: null, ctl: new AbortController() };
  renderMany();
  const take = (line) => { const r = JSON.parse(line); if (r.losers) m.losers = r.losers; else m.rows.push(r); };
  try {
    const res = await fetch("/api/optimize/several", { method: "POST", body: JSON.stringify({ forms }), headers: { "Content-Type": "application/json" }, signal: m.ctl.signal });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `Request failed (${res.status})`);
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    for (let rest = "", part; !(part = await reader.read()).done;) {
      const lines = (rest + part.value).split("\n");
      rest = lines.pop();
      lines.forEach(take);
      if (state.many === m && state.route.page === "optimize-several") renderMany();
    }
    if (!m.losers) throw new Error("The search broke off. Search again.");
  } catch (err) { m.error = m.ctl.signal.aborted ? "Stopped. Search again to use the builds." : err.message; }
  m.busy = false;
  if (state.many === m && state.route.page === "optimize-several") renderMany();
}
function sortMany(heroId, sort) {
  const r = state.many.rows.find((x) => x.heroId === heroId);
  store("optimize:" + heroId, r.form = { ...r.form, sort });
  state.many.stale = true;
  renderMany();
  document.querySelector(`[data-many-sort="${CSS.escape(heroId)}"]`).focus();
}
async function useMany() {
  const found = state.many.rows.filter((r) => r.stats), ids = new Set(found.map((r) => r.heroId));
  const fresh = found.filter((r) => !r.same).length;
  const keeps = found.map((r) => ({ heroId: r.heroId, gear: Object.fromEntries(r.items.map((i) => [i.gear, i.ingameId])), mods: buildMods(r, r.items) }));
  try {
    const data = await call("/api/settings", { keeps });
    hideMessage();
    state.many = null;
    state.fleetOff = new Set(data.heroes.filter((h) => data.toChange.includes(h.key) && !ids.has(h.heroId)).map((h) => h.key));
    store("fleetOff", [...state.fleetOff]);
    go("#/several");
    setOverview(data);
    const missing = data.heroes.filter((h) => ids.has(h.heroId) && h.toEquip && !data.toChange.includes(h.key)).map((h) => esc(h.displayName));
    showNotice(`${fresh} new build${fresh === 1 ? "" : "s"} planned, and their heroes are ticked here.${found.some(swapCount) ? " Some count on substat modifications, marked <b>Modify</b> on the hero's page: do those in game and load your gear again before you equip." : ""}${exportTip(" <b>Export to Fribbels</b> saves the builds there.")}${missing.length
      ? ` Not in this list, because the hero or the gear isn't within reach (not in your gear load, not linked, or in storage): ${missing.join(", ")}.` : ""}`);
  } catch (err) { showMessage(err.message); }
}

// The form's lists by path: "sets.0", "mains.Ring", "exclude_sets".
function optList(path) {
  const [key, sub] = path.split("."), f = state.opt.form;
  return sub === undefined ? f[key] : (f[key][sub] = f[key][sub] || []);
}
function optChange(el) {
  const f = state.opt.form;
  if (el.dataset.optCheck) f[el.dataset.optCheck] = el.checked;
  else if (el.dataset.optAdd) {
    if (el.dataset.optAdd === "forced") f.forced[el.value] = null; else optList(el.dataset.optAdd).push(el.value);
    renderFilterForm();
    document.querySelector(`[data-opt-add="${el.dataset.optAdd}"]`).focus();
  } else if (el.dataset.optText) f[el.dataset.optText] = el.value;
  else {
    const [key, sub, at] = el.dataset.optNum.split("."), v = el.value === "" ? null : Number(el.value);
    if (at !== undefined) (f[key][sub] = f[key][sub] || [null, null])[at] = v;
    else if (sub) f[key][sub] = v;
    else f[key] = v;
    if (key === "mods") { // shows or hides the rows below it
      renderFilterForm();
      document.querySelector(`[data-opt-num="mods"]`).focus();
    }
  }
}
function optClick(t) {
  if (t.id === "optUse") return useBuild();
  if (t.id === "optUnsave") return saveBuild(null);
  if (t.dataset.optGone) return removeGone(state.opt.result.savedGone[t.dataset.optGone].key);
  if (t.id === "optSetupReset") return saveSetup($("rankPanel").setup, { reset: true });
  if (t.id === "optReset") {
    localStorage.removeItem("e7ge:optimize:" + selectedHero().heroId);
    return searchBuilds(selectedHero(), null);
  }
  if (t.id === "optFilter") { // like Fribbels' Filter button: a Search shows every build again
    const o = state.opt;
    o.filter = Object.values(o.form.limits).flat().some((v) => v !== null) ? structuredClone(o.form.limits) : null;
    o.own = true;
    store("optimize:" + o.heroId, o.form);
    return renderBuilds();
  }
  if (t.dataset.optDel === "min_enhance") { state.opt.form.min_enhance = 0; return renderFilterForm(); }
  if (t.dataset.optDel === "forced") { delete state.opt.form.forced[t.dataset.value]; return renderFilterForm(); }
  if (t.dataset.optDel) {
    const list = optList(t.dataset.optDel);
    list.splice(list.indexOf(t.dataset.value), 1);
    return renderFilterForm();
  }
  if (t.dataset.optSort) { state.opt.form.sort = t.dataset.optSort; return searchBuilds(selectedHero(), state.opt.form); }
  state.opt.pick = t.dataset.optPick;
  renderBuild();
}

// ---- move build page ----
function pickFilters(prefix) {
  const btn = (kind, [key, label], set) =>
    `<button type="button" data-pick="${kind}" data-key="${key}" class="${set.has(key) ? "on" : ""}" title="${label}">
      <img src="/icons/${kind}/${key}.png" alt="${label}" onerror="this.replaceWith(Object.assign(document.createElement('span'),{className:'fallback',textContent:'${label}'}))"></button>`;
  return `<div class="filter-row ${state.pick.elements.size ? "active" : ""}">${ELEMENTS.map((e) => btn("element", e, state.pick.elements)).join("")}</div>
    <div class="filter-row ${state.pick.roles.size ? "active" : ""}">${ROLES.map((r) => btn("class", r, state.pick.roles)).join("")}</div>`;
}
const pickMatches = (h, q) => (!q || (h.displayName || h.name).toLowerCase().includes(q) || h.name.toLowerCase().includes(q))
  && (!state.pick.elements.size || state.pick.elements.has(h.element)) && (!state.pick.roles.size || state.pick.roles.has(h.role));

function renderMove() {
  const ov = state.overview;
  const source = ov.heroes.find((h) => h.key === state.route.key);
  if (!source || !source.heroId || source.assigned === 0) {
    $("detail").innerHTML = `${source ? heroHead(source, "move") : ""}<p class="muted">This hero has no optimizer build to move.</p>`;
    return;
  }
  const q = state.pick.search.toLowerCase();
  const candidates = ov.heroes.filter((h) => h.key !== source.key && (h.unitId || h.heroId) && pickMatches(h, q))
    .sort((a, b) => a.displayName.localeCompare(b.displayName));
  const card = (h) => {
    const tags = [];
    if (!h.heroId) tags.push(`<span class="tag new" title="Fribbels doesn't have this hero yet; the export adds it">new in Fribbels</span>`);
    else if (h.createdHere) tags.push(`<span class="tag new">added here</span>`);
    if (h.assigned > 0) tags.push(`<span class="tag build" title="This hero's own build is taken off the plan">replaces build</span>`);
    if (h.notScanned) tags.push(`<span class="tag">not in scan</span>`);
    return `<button type="button" class="pick hero-card ${elClass(h)}" data-target="${esc(h.key)}" title="Give ${esc(source.displayName)}'s build to ${esc(h.displayName)}${h.assigned > 0 ? ` (replaces ${esc(h.displayName)}'s own build)` : ""}">${face(h)}
      <span class="who"><span class="name">${esc(h.displayName)}</span>
      <span class="sub">${icon("element", h.element, ELEMENT_LABEL[h.element])}${icon("class", h.role, ROLE_LABEL[h.role])}${h.stars ? h.stars + "★" : ""} ${tags.join(" ")}</span></span></button>`;
  };
  const nq = state.pick.newSearch.toLowerCase();
  let newList = "";
  if (state.gameHeroes === null) newList = `<p class="muted">Loading heroes…</p>`;
  else if (nq) {
    const matches = state.gameHeroes.filter((h) => pickMatches(h, nq)).slice(0, 40);
    newList = matches.length ? `<div class="pick-grid">${matches.map((h) => `<button type="button" class="pick" data-new="${esc(h.name)}" title="Add ${esc(h.name)} as a new hero and give it ${esc(source.displayName)}'s build. The export adds the hero to Fribbels.">
        ${h.hasIcon ? icon("hero", h.code, h.name, "portrait") : `<span class="portrait"></span>`}
        <span class="who"><span class="name">${esc(h.name)}</span><span class="sub">${icon("element", h.element, ELEMENT_LABEL[h.element])}${icon("class", h.role, ROLE_LABEL[h.role])}${h.rarity ? h.rarity + "★ hero" : ""}</span></span></button>`).join("")}</div>`
      : `<p class="muted">No hero called that.</p>`;
  }
  $("detail").innerHTML = `
    ${heroHead(source, "move")}
    <h2>Give this build to one of your heroes (${candidates.length})</h2>
    <div class="page-tools"><input id="pickSearch" type="search" placeholder="Search your heroes" value="${esc(state.pick.search)}" autocomplete="off">${pickFilters()}</div>
    <div class="pick-grid">${candidates.map(card).join("") || `<p class="muted">No heroes match.</p>`}</div>
    <h2>Or to a hero Fribbels doesn't have yet</h2>
    <div class="page-tools"><input id="newHeroSearch" type="search" placeholder="Search all game heroes" value="${esc(state.pick.newSearch)}" autocomplete="off"></div>
    <div id="newHeroList">${newList}</div>`;
  if (state.gameHeroes === null) {
    state.gameHeroes = [];
    call("/api/gamedata/heroes").then((list) => { state.gameHeroes = list; if (state.route.page === "move") rerenderMoveKeepingFocus(); })
      .catch(() => { state.gameHeroes = null; });
  }
}
function rerenderMoveKeepingFocus() {
  const active = document.activeElement && document.activeElement.id;
  const pos = active && document.activeElement.selectionStart;
  renderMove();
  if (active && $(active)) { $(active).focus(); if (pos !== undefined && pos !== null) $(active).setSelectionRange(pos, pos); }
}
async function moveTo(body) {
  const source = state.overview.heroes.find((h) => h.key === state.route.key);
  try {
    const data = await call("/api/settings", { move: { fromHeroId: source.heroId, ...body } });
    hideMessage();
    state.overview = data;
    const target = data.heroes.find((h) => h.heroId === data.moveTargetHeroId);
    // Replace the move page in history, so Back goes to the hero the build came from.
    if (target) location.replace("#/hero/" + encodeURIComponent(target.key));
    setOverview(data);
  } catch (err) { showMessage(err.message); }
}

// ---- the mouse during runs: normal arrow or the animated helper (settings chibi.on) ----
function figureName() {
  const f = state.overview.chibiFigure || {};
  return f.builtin || !f.name ? "the stickman" : f.name;  // the stickman: the figure the app ships
}
function mouseToggle() {
  const on = !!(state.overview.chibi && state.overview.chibi.on);
  const f = state.overview.chibiFigure || {};
  const btn = (animated, label, tip) => `<button type="button" data-mouse="${animated ? "animated" : "normal"}" class="${on === animated ? "on" : ""}" aria-pressed="${on === animated}" title="${esc(tip)}">${label}</button>`;
  return `<span class="seg mouse-mode" role="group" aria-label="Mouse during runs">${btn(false, "Normal mouse", "During runs the app moves your normal arrow and clicks with it. Also switches a run that is going.")}${btn(true, "Animated", `During runs ${figureName()} walks to each spot and clicks, and the arrow is hidden while the app has the mouse.${f.problem ? " " + f.problem : ""} Also switches a run that is going.`)}</span>`;
}
async function setMouseMode(animated) {
  if (!!(state.overview.chibi && state.overview.chibi.on) === animated) return;
  try {
    setOverview(await call("/api/settings", { chibi: { on: animated } }));
  } catch (err) { showMessage(err.message); }
}
function mouseSetting() {
  const f = state.overview.chibiFigure || {};
  return `<div class="setting"><h3>Mouse</h3>
    <div><p>${state.overview.chibi && state.overview.chibi.on
      ? `Animated: ${figureName() === "the stickman" ? figureName() : `<b>${esc(figureName())}</b>`} walks to each spot and clicks; the arrow is hidden while the app has the mouse.`
      : "Normal: the app moves your arrow and clicks with it."} Changes here also reach a run that is going.</p>
    ${f.problem ? `<p class="warn">${esc(f.problem)} The stickman is used instead.</p>` : ""}
    ${mouseToggle()}${state.overview.chibi && state.overview.chibi.on ? chibiSliders() : ""}</div></div>`;
}
// The animated figure's size, speed and walk/dash cut-off (settings chibi.size, .speed, .dashAt; null dashAt =
// the figure's own). Shown only while Animated is on. Saved when a slider is let go.
const CHIBI_SLIDERS = [
  { key: "size", label: "Size", min: 0.25, max: 2, step: 0.05, def: 1,
    tip: "How big the figure is drawn over the game. 1× is its own size." },
  { key: "speed", label: "Speed", min: 0.25, max: 3, step: 0.05, def: 1,
    tip: "How fast it walks, dashes and clicks. Faster makes runs quicker; 1× is its normal pace." },
  { key: "dashAt", label: "Dash after", min: 0.05, max: 1, step: 0.05, def: null,
    tip: "Short trips are walked. Trips longer than this share of the game window's width are dashed (or ridden). Higher means more walking." },
];
function chibiValueText(key, v) {
  return key === "dashAt" ? `${Math.round(v * 100)}% of the width` : `${Number(v).toFixed(2)}×`;
}
function chibiSliders() {
  const c = state.overview.chibi;
  const f = state.overview.chibiFigure || {};
  const rows = CHIBI_SLIDERS.map((d) => {
    const own = d.key === "dashAt" && c.dashAt == null;
    const v = own ? (f.dashAt ?? 1 / 3) : c[d.key];
    return `<label class="chibi-slider" title="${esc(d.tip)}"><span class="chibi-label">${d.label}</span>
      <input type="range" data-chibi="${d.key}" min="${d.min}" max="${Math.max(d.max, v)}" step="${d.step}" value="${esc(v)}" aria-label="${d.label}">
      <output id="chibiOut-${d.key}">${esc(chibiValueText(d.key, v))}${own ? " (default)" : ""}</output></label>`;
  }).join("");
  const changed = c.size !== 1 || c.speed !== 1 || c.dashAt != null;
  const impact = c.impact !== false;
  return `<div class="chibi-sliders">${rows}
    <label class="chibi-check" title="Each kind of button gets its own effect where it's clicked (a ring on a tab, a glint on a gear item, a shockwave on Change, a starburst on the confirm dialog…), and the figure holds its click a moment with a little shake. Off: the figure only clicks."><input type="checkbox" id="chibiImpact" ${impact ? "checked" : ""}> Click impacts</label>
    <button type="button" id="chibiReset" ${changed ? "" : "disabled"} title="Size 1×, speed 1× and the figure's own walk/dash distance">Reset to default</button></div>`;
}
async function saveChibi(body) {
  try { setOverview(await call("/api/settings", { chibi: body })); }
  catch (err) { showMessage(err.message); }
}

// ---- settings page ----
const SETTINGS = [["game", "Game"], ["mouse", "Mouse during runs"], ["phone", "Phone"], ["app", "App and updates"]];
function renderSettings() {
  const ov = state.overview;
  const section = SETTINGS.some(([k]) => k === state.route.key) ? state.route.key : "game";
  const body = { game: gameSettings, mouse: () => mouseSetting() + chibiSetting(ov), phone: () => remoteSetting(ov.remote),
    app: () => `${updateSetting(ov.update)}<div class="setting"><h3>App data</h3><div><p>Settings, your last gear load and the pictures runs keep are in <code>${esc(ov.dataDir || "")}</code>.</p></div></div>
      <div class="setting"><h3>Pictures</h3><div><p>The art is Epic Seven's, © Smilegate and Super Creative, through <a href="https://e7codex.com" target="_blank" rel="noopener">E7 Codex</a>, CeciliaBot and Fribbels' optimizer.</p></div></div>` }[section](ov);
  $("detail").innerHTML = `
    ${pageHead("Settings")}
    <div class="settings-page"><nav class="subnav" aria-label="Settings">${SETTINGS.map(([k, label]) => `<a href="#/settings/${k}"${k === section ? ` aria-current="page"` : ""}>${label}</a>`).join("")}
      <span class="muted">${esc(updateInfo(ov.update).text)}</span></nav>
    <div class="settings">${body}</div></div>`;
}
function gameSettings(ov) {
  return `
      <div class="setting"><h3>Game window</h3>
        <div><p title="Without the window border. Full screen on a 1920 × 1080 monitor is 1920 × 1080.">Size of the game's picture in pixels. Runs resize the window to this when they start.</p>
        <form id="gameScreenForm" class="size-form"><input name="width" type="number" min="320" max="7680" value="${esc(ov.gameScreen.width)}" aria-label="Width"> ×
          <input name="height" type="number" min="160" max="7680" value="${esc(ov.gameScreen.height)}" aria-label="Height">
          <button type="submit" title="Save this size">Save</button><button type="button" id="detectGameSize" title="Measure the open Epic Seven window and save its size">Use the game's current size</button><button type="button" id="fitGameSize" title="Resize the Epic Seven window to the saved size now. Runs do this by themselves when they start, so the app can read the game.">Resize the game</button></form></div></div>
      <div class="setting"><h3>Items per row</h3>
        <div><p>In the game's gear list.</p>
        <input id="widthInput" type="number" min="1" max="20" value="${esc(state.width)}" aria-label="Items per row" title="Saved as you type"></div></div>
      <div class="setting"><h3>Where Epic Seven is</h3>
        <div><p title="Reload gear closes the game and starts it again this way. The app finds the game in your Steam libraries by itself; set the path only if that fails.">${gameHow(ov.game)}</p>
        <form id="gameExeForm" class="path-form"><input name="path" type="text" placeholder="Empty: find it in Steam" aria-label="Path to Epic Seven" value="${esc((ov.game && ov.game.exe) || "")}" title="Shift + right-click the game's exe → Copy as path, and paste it here. Empty: find the game in Steam."><button type="submit" title="Remember this path for Reload gear (empty: find the game in Steam)">Save</button></form></div></div>
      <div class="setting"><h3>Troubleshooting</h3>
        <div><p>Both only look at the game; they never click.</p>
        <div class="buttons"><button type="button" id="captureBtn" title="Saves a picture of the Epic Seven window as a PNG in the app's screens folder. Useful to report a problem.">Screenshot the game</button>
          <button type="button" id="readShopBtn" title="Reads the Secret Shop on screen once: gold, skystones, each whole row's item, price and whether it's sold, or the Buy / Refresh dialog when one is open.">Read the Secret Shop</button></div></div></div>`;
}
// ---- chibi packs: the figure that walks to each click during runs ----
function chibiSetting(ov) {
  const packs = ov.chibiPacks || [], want = (ov.chibi && ov.chibi.pack) || "";
  const chosen = packs.find((p) => !p.builtin && p.id === want);
  const inUse = chosen && !chosen.error ? chosen.id : (packs.find((p) => p.builtin) || {}).id;
  // a chosen pack that can't be used: Mouse during runs says so. The last failed install or removal stays here
  // until the next try (the page's 5 s refresh clears the message bar).
  const problem = [ov.chibiPacksError, state.packError].filter(Boolean).map((t) => `<p class="warn pack-problem">${esc(t)}</p>`).join("");
  const rows = packs.map((p) => `<li class="pack-row${p.id === inUse ? " on" : ""}">
      <span class="pack-name" title="${esc(p.builtin ? "Comes with the app" : `Folder ${ov.chibiPacksDir || ""}\\${p.id}${p.inside ? `, pack inside ${p.inside}` : ""}`)}">${esc(p.name)}${p.author ? ` <span class="muted">by ${esc(p.author)}</span>` : ""}${p.error ? `<span class="warn pack-error">${esc(p.error)}</span>` : ""}</span>
      ${p.id === inUse ? `<span class="tag new" title="This one walks to the clicks in runs">In use</span>`
        : p.error ? "" : `<button type="button" data-pack-use="${esc(p.builtin ? "" : p.id)}" title="Use ${esc(p.name)} in runs from now on">Use</button>`}
      ${p.builtin ? "" : `<button type="button" data-pack-remove="${esc(p.id)}" title="Delete this pack from the packs folder (click twice). Your own copy elsewhere stays.">Remove</button>`}
    </li>`).join("");
  return `<div class="setting"><h3>Chibi packs</h3>
    <div><p title="A pack is a folder with pack.json and one picture strip per animation. It may sit deeper inside the folder you pick: the app takes the folder with pack.json nearest the top (folders starting with _ are skipped) and copies only the pack.">The figure that walks to each click when the mouse is set to Animated.</p>
    ${problem}<ul class="pack-list">${rows}</ul>
    <div id="packDrop" class="pack-drop${state.packDrag ? " over" : ""}${state.packBusy ? " busy" : ""}" role="button" tabindex="0"
      title="Drag a pack folder (or a folder that holds one) or a .zip from Explorer onto this box, or click to pick a folder. The new pack is used in runs right away.">
      ${state.packBusy ? "Installing…" : `<b>Drop a pack folder or .zip here</b><span class="muted">or click to pick a folder</span>`}</div>
    <div class="update-actions pack-actions">
      <button type="button" id="packPickZip" title="Pick a .zip that holds a pack">Pick a .zip…</button>
      <button type="button" id="packOpenFolder" title="Open ${esc(ov.chibiPacksDir || "the packs folder")} in Explorer. A folder copied in there shows up here by itself within a few seconds.">Open packs folder</button>
    </div>
    <form id="packPathForm" class="path-form"><input name="path" type="text" placeholder="Or paste the path to a pack folder or .zip" title="Shift + right-click the folder or .zip → Copy as path, and paste it here"><button type="submit" title="Install the pack from this folder or .zip">Install</button></form>
  </div></div>`;
}
const PACK_DEPTH = 4; // folders deep pack.json is looked for (pack.MAX_DEPTH)
const packSkipped = (name) => name.startsWith(".") || name.startsWith("_");
// The folder holding the pack among the picked files' paths (arrays of parts): the same rule as
// pack.find_pack on the app's side, so only that folder's files are sent.
function findPackDir(paths) {
  const found = new Map();
  for (const parts of paths) {
    if (!parts.length || parts[parts.length - 1].toLowerCase() !== "pack.json") continue;
    const dir = parts.slice(0, -1);
    if (dir.length <= PACK_DEPTH && !dir.some(packSkipped)) found.set(dir.join("/"), dir);
  }
  if (!found.size) return null;
  const top = Math.min(...[...found.values()].map((d) => d.length));
  const nearest = [...found.values()].filter((d) => d.length === top);
  if (nearest.length > 1) throw new Error(`Found ${nearest.length} packs in there (${nearest.slice(0, 5).map((d) => d.join("/")).join(", ")}): pick one of those folders.`);
  return nearest[0];
}
async function toBase64(file) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let text = "";
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(text);
}
// list: [{path: "pack-test/idle.png", file}], paths relative to what was picked
async function installPackFiles(list, name) {
  const parts = list.map((x) => x.path.split("/").filter(Boolean));
  const dir = findPackDir(parts);
  let send;
  if (dir) {
    send = list.filter((x, i) => parts[i].length === dir.length + 1 && dir.every((d, j) => parts[i][j] === d)
      && /\.(png|json)$/i.test(x.file.name));
    name = dir.length ? dir[dir.length - 1] : name;
  } else {
    const zips = list.filter((x) => /\.zip$/i.test(x.file.name));
    if (zips.length !== 1) throw new Error(zips.length ? "That's several .zip files: pick one." : "No pack.json found in there. A pack is a folder with pack.json and one picture per animation.");
    send = zips;
  }
  if (send.reduce((n, x) => n + x.file.size, 0) > 40 * 1024 * 1024) throw new Error("That's too big for a pack (a pack is a few MB).");
  const files = [];
  for (const x of send) files.push({ path: x.path, data: await toBase64(x.file) });
  return call("/api/chibi/install", { name, files });
}
async function installPack(work) {
  if (state.packBusy) return;
  state.packBusy = true; state.packError = null; hideMessage();
  if (state.route.page === "settings") renderSettings();
  let error = null;
  try {
    const r = await work();
    const p = r.installed, missing = p.missing && p.missing.length
      ? ` It has no ${p.missing.join(", ")}: something close plays instead.` : "";
    showNotice(`Installed <b>${esc(p.name)}</b>${p.author ? ` by ${esc(p.author)}` : ""}. It walks to the clicks in runs from now on.${missing}${r.chibi && !r.chibi.on ? " To see it, set Mouse during runs to Animated." : ""}`);
  } catch (err) { error = err.message; }
  state.packBusy = false;
  state.packError = error;
  await load();
}
// Files of a dropped folder or .zip. The drop's items must be taken before the first await.
async function droppedFiles(dt) {
  const entries = [...dt.items].map((i) => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
  if (!entries.length) return { list: [...dt.files].map((f) => ({ path: f.name, file: f })), name: "" };
  const one = entries.length === 1 && entries[0].isDirectory;
  const list = [];
  const walk = async (entry, prefix, depth) => {
    if (list.length > 5000) throw new Error("That folder holds too many files: pick the pack's own folder.");
    if (entry.isFile) {
      if (!entry.name.startsWith(".")) list.push({ path: prefix + entry.name, file: await new Promise((ok, bad) => entry.file(ok, bad)) });
      return;
    }
    if (depth > PACK_DEPTH || (depth > 0 && packSkipped(entry.name))) return;
    const reader = entry.createReader(), inside = one && depth === 0 ? "" : prefix + entry.name + "/";
    for (;;) {
      const batch = await new Promise((ok, bad) => reader.readEntries(ok, bad));
      if (!batch.length) break;
      for (const e of batch) await walk(e, inside, depth + 1);
    }
  };
  for (const e of entries) await walk(e, "", one ? 0 : 1);
  return { list, name: one ? entries[0].name : "" };
}
function setPackDrag(on) {
  if (state.packDrag === on) return;
  state.packDrag = on;
  const zone = $("packDrop");
  if (zone) zone.classList.toggle("over", on);
}
const draggingFiles = (e) => e.dataTransfer && [...e.dataTransfer.types].includes("Files");
// Files dropped anywhere else must not open in the window (it would leave the app).
document.addEventListener("dragover", (e) => {
  if (!draggingFiles(e)) return;
  e.preventDefault();
  const over = !!(e.target.closest && e.target.closest("#packDrop")) && !state.packBusy;
  e.dataTransfer.dropEffect = over ? "copy" : "none";
  setPackDrag(over);
});
document.addEventListener("dragleave", (e) => { if (!e.relatedTarget) setPackDrag(false); });
document.addEventListener("drop", (e) => {
  if (!draggingFiles(e)) return;
  e.preventDefault();
  setPackDrag(false);
  if (!(e.target.closest && e.target.closest("#packDrop"))) return;
  const got = droppedFiles(e.dataTransfer);
  installPack(async () => { const { list, name } = await got; return installPackFiles(list, name); });
});
$("packFolderInput").addEventListener("change", (e) => {
  const files = [...e.target.files];
  e.target.value = "";
  if (!files.length) return;
  // webkitRelativePath starts with the picked folder's own name: paths go from inside it
  const root = (files[0].webkitRelativePath || "").split("/")[0];
  const list = files.map((f) => ({ path: (f.webkitRelativePath || f.name).split("/").slice(root ? 1 : 0).join("/"), file: f }));
  installPack(() => installPackFiles(list, root));
});
$("packZipInput").addEventListener("change", (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (file) installPack(() => installPackFiles([{ path: file.name, file }], ""));
});
const packTarget = (e) => e.target.closest("#packDrop, #packPickZip, #packOpenFolder, [data-pack-use], [data-pack-remove]");
async function packClick(t) {
  if (t.id === "packDrop") { if (!state.packBusy) $("packFolderInput").click(); return; }
  if (t.id === "packPickZip") return $("packZipInput").click();
  if (t.id === "packOpenFolder") {
    try { await call("/api/chibi/open-folder", {}); } catch (err) { showMessage(err.message); }
    return;
  }
  if (t.dataset.packUse !== undefined) { state.packError = null; return load("/api/settings", { chibi: { pack: t.dataset.packUse } }); }
  if (!t.dataset.sure) { // Remove: a second click within 4 s deletes it
    t.dataset.sure = "1"; t.textContent = "Click again to remove"; t.classList.add("danger");
    setTimeout(() => { if (t.isConnected) { delete t.dataset.sure; t.textContent = "Remove"; t.classList.remove("danger"); } }, 4000);
    return;
  }
  state.packError = null;
  try { await call("/api/chibi/remove", { id: t.dataset.packRemove }); showNotice("Pack removed."); } catch (err) { state.packError = err.message; }
  await load();
}

// ---- the phone page (remote.py): reached through Tailscale ----
function remoteSetting(r) {
  const error = state.remoteError
    ? `<p class="warn" role="alert">${esc(state.remoteError).replace(/https:\/\/[^\s,]+/, (u) => `<a href="${u}" target="_blank" rel="noopener">${u}</a>`)}</p>` : "";
  return `<div class="setting"><h3>Phone page</h3>
    <div><p title="The page only equips heroes and refreshes the shop; the rest of the app stays on this PC. The PC must be on, awake and unlocked, with this app open.">Equip your heroes and refresh the Secret Shop from your phone, wherever you are. Needs the free <a href="https://tailscale.com/download" target="_blank" rel="noopener">Tailscale</a> app on this PC and your phone, signed in with the same account.</p>
    ${error}${r.url ? `<p>On your phone, with Tailscale on, open <a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.url)}</a> and add it to your home screen.</p>` : ""}
    <div class="update-actions">
      <button type="button" id="remoteToggle" data-on="${r.url ? "" : "1"}"${state.remoteBusy ? " disabled" : ""} title="${r.url ? "The page can't be opened from your phone anymore" : "Lets only devices signed in to your own Tailscale account open the page"}">${state.remoteBusy ? "Asking Tailscale…" : r.url ? "Turn off" : "Turn on"}</button>
      ${r.startup == null ? "" : `<label class="toggle" title="Opens the app minimised when you sign in to Windows, so your phone always finds it"><input id="startupToggle" type="checkbox"${r.startup ? " checked" : ""}> Start the app with Windows</label>`}
    </div></div></div>`;
}
async function toggleRemote(on) {
  state.remoteBusy = true; state.remoteError = null;
  renderSettings();
  try { state.overview = await call("/api/remote", { on }); } catch (err) { state.remoteError = err.message; }
  state.remoteBusy = false;
  await load();
}

function updateSetting(u) {
  if (!u || !u.enabled) return `<div class="setting"><h3>Updates</h3><div><p>Running from source: update with <code>git pull</code>. The app from the GitHub release updates itself.</p></div></div>`;
  const version = `Version ${esc(u.version)}${u.build ? `, build ${esc(u.build)}` : ""}${u.commit ? ` (${esc(u.commit)})` : ""}`;
  const checked = u.checkedAt ? ` Last checked ${esc(new Date(u.checkedAt * 1000).toLocaleString())}.` : "";
  const notes = u.offer && u.offer.notes ? `<p class="update-notes" title="What changed">${esc(u.offer.notes)}</p>` : "";
  return `<div class="setting"><h3>Updates</h3>
    <div><p>${version}.${checked}</p>
    <p id="updateMessage">${esc(u.message || "")}${u.progress != null ? ` ${Math.round(u.progress * 100)} %` : ""}</p>${notes}
    <div class="update-actions">
      <label class="toggle" title="Check GitHub when the app starts and every 6 hours. Small updates download by themselves and are used from the next start; a new app version waits for you to press Update."><input id="autoUpdate" type="checkbox"${u.auto ? " checked" : ""}> Update by itself</label>
      <button type="button" id="updateCheck" title="Ask GitHub for a newer version now"${["checking", "downloading", "restarting"].includes(u.state) ? " disabled" : ""}>Check now</button>
      ${updateAction(u) ? `<button type="button" class="primary" id="updateApply" title="${esc(updateAction(u).tip)}">${esc(updateAction(u).label)}</button>` : ""}
    </div></div></div>`;
}
function updateAction(u) {
  if (!u || !u.enabled) return null;
  if (u.state === "ready") return { label: "Restart to update", tip: "Closes the app and opens it again with the update (build " + (u.offer.build ?? "") + "). Your settings and gear stay." };
  if (u.state === "available") return { label: `Update to ${u.offer.version}`, tip: "Downloads the new app version from GitHub, replaces E7GearEquipper.exe with it and restarts the app. Your settings and gear stay." };
  if (u.state === "downloading" && u.offer.kind === "exe") return { label: `Downloading ${u.progress != null ? Math.round(u.progress * 100) + " %" : "…"}`, tip: u.message, busy: true };
  if (u.state === "restarting") return { label: "Restarting…", tip: "The app opens again in a moment", busy: true };
  return null;
}
// The version line in Settings, also in the top bar while something goes on: which build runs and what the updater is doing, so "still checking" and
// "nothing new" look different.
function updateInfo(u) {
  if (!u) return { text: "–", tip: "" };
  if (!u.enabled) return { text: "from source", tip: "Running from source: update with git pull. The app from the GitHub release updates itself." };
  const build = `v${u.version}${u.build ? ` build ${u.build}` : ""}`;
  const checked = u.checkedAt ? ` Last checked ${new Date(u.checkedAt * 1000).toLocaleString()}.` : "";
  const more = " Details and Check now in Settings → App and updates.";
  const pct = u.progress != null ? ` ${Math.round(u.progress * 100)} %` : "";
  switch (u.state) {
    case "checking": return { text: `${build} · checking for updates…`, tip: `Asking GitHub for a newer version.${more}` };
    case "downloading": return { text: `${build} · downloading update${pct}…`, tip: `${u.message}${more}` };
    case "ready": return { text: `${build} · update ready`, tip: `${u.message}${checked}${more}` };
    case "available": return { text: `${build} · v${u.offer.version} available`, tip: `${u.message}${checked}${more}` };
    case "restarting": return { text: `${build} · restarting…`, tip: "The app opens again in a moment." };
    case "uptodate": return { text: `${build} · up to date`, tip: `${u.message}${checked} The app checks again every 6 hours.${more}` };
    case "error": return { text: `${build} · update check failed`, warn: true, tip: `${u.message}${checked}${more}` };
    default: return u.auto
      ? { text: `${build} · checks for updates shortly`, tip: `The first check runs 10 seconds after the app starts.${more}` }
      : { text: `${build} · updates off`, tip: `"Update by itself" is off.${more}` };
  }
}
function renderUpdateButton(u) {
  const info = updateInfo(u);
  $("updateInfo").hidden = !(u && u.enabled && ["checking", "downloading", "restarting", "error"].includes(u.state));
  $("updateInfo").innerHTML = info.warn ? `<span class="warn">${esc(info.text)}</span>` : esc(info.text);
  $("updateInfo").title = info.tip;
  if (u && ["checking", "downloading"].includes(u.state) && !state.updatePoll) pollUpdateInfo();
  const a = updateAction(u), b = $("updateBtn");
  b.hidden = !a;
  if (!a) return;
  b.textContent = a.label; b.disabled = !!a.busy;
  b.dataset.tip = a.tip; b.setAttribute("aria-description", a.tip);
}
async function applyUpdate() {
  try {
    const u = await call("/api/update/apply", {});
    state.overview.update = u; renderUpdateButton(u);
    if (state.route.page === "settings") renderSettings();
    if (u.state === "downloading") pollUpdate();
  } catch (err) { showMessage(err.message); }
}
async function checkUpdate() {
  try {
    const u = await call("/api/update/check", {});
    state.overview.update = u; renderUpdateButton(u);
    if (state.route.page === "settings") renderSettings();
    showNotice(esc(u.message || "Checked."));
  } catch (err) { showMessage(err.message); }
}
// While the updater works, follow it every second instead of waiting for the page's 5 s refresh.
function pollUpdateInfo() {
  state.updatePoll = setTimeout(async () => {
    state.updatePoll = null;
    try {
      const was = state.overview.update && state.overview.update.state;
      const u = await call("/api/update/status");
      state.overview.update = u; renderUpdateButton(u);
      if (state.route.page === "settings" && u.state !== was) renderSettings();
    } catch {}
  }, 1000);
}
function pollUpdate() {
  setTimeout(async () => {
    try {
      const u = await call("/api/update/status");
      state.overview.update = u; renderUpdateButton(u);
      if (state.route.page === "settings") renderSettings();
      if (u.state === "downloading" || u.state === "restarting") pollUpdate();
    } catch { pollUpdate(); } // the app is restarting
  }, 500);
}
function gameHow(game) {
  if (!game || !game.how) return `<span class="warn">Not found in Steam.</span> Start the game once while the app is open, or paste the path to its exe.`;
  if (game.how === "steam") return `Reload gear starts it through Steam (app ${esc(game.appId)}).`;
  return `Reload gear starts <code>${esc(game.exe)}</code>.`;
}
const selectedHero = () => state.overview && state.overview.heroes.find((h) => h.key === state.selected);

// ---- events ----
$("heroList").addEventListener("click", (e) => {
  const li = e.target.closest("li[data-key]");
  if (!li) return;
  go("#/hero/" + encodeURIComponent(li.dataset.key));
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
  state.sortDesc = true;
  store("sort", state.sort); store("sortDesc", state.sortDesc);
  renderFilters(); renderList();
});
$("sortDir").addEventListener("click", () => { state.sortDesc = !state.sortDesc; store("sortDesc", state.sortDesc); renderFilters(); renderList(); });
$("search").addEventListener("input", (e) => { state.search = e.target.value; renderList(); });
$("onlyTodo").addEventListener("change", (e) => { state.onlyTodo = e.target.checked; store("onlyTodo", state.onlyTodo); renderList(); });
$("detail").addEventListener("input", (e) => {
  if (e.target.id === "rankSearch") { state.rankSearch = e.target.value; renderRanks(); }
  else if (e.target.id === "widthInput") {
    const w = parseInt(e.target.value, 10);
    if (w >= 1 && w <= 20) { state.width = w; store("width", w); }
  } else if (e.target.id === "pickSearch") { state.pick.search = e.target.value; rerenderMoveKeepingFocus(); }
  else if (e.target.id === "newHeroSearch") { state.pick.newSearch = e.target.value; rerenderMoveKeepingFocus(); }
});
$("detail").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (e.target.id === "optSetup") return; // saved as it changes
  if (e.target.id === "optSave") return saveBuild(e.target.elements.name.value);
  if (e.target.id === "optForm") return searchBuilds(selectedHero(), state.opt.form);
  if (e.target.id === "gameScreenForm") return saveGameSize(e.target.width.value, e.target.height.value);
  const path = e.target.path && e.target.path.value.trim();
  if (e.target.id === "gameExeForm") {
    try { setOverview(await call("/api/game/path", { path })); showNotice(path ? "Game location saved." : "The game will be found in Steam."); } catch (err) { showMessage(err.message); }
    return;
  }
  if (path && e.target.id === "packPathForm") return installPack(() => call("/api/chibi/install", { path }));
});
$("detail").addEventListener("toggle", (e) => { // kept open through redraws; toggle doesn't bubble
  const key = e.target.dataset.open;
  if (key && e.target.isConnected) { if (e.target.open) state.open.add(key); else state.open.delete(key); }
}, true);
$("detail").addEventListener("input", (e) => {
  const key = e.target.dataset && e.target.dataset.chibi;
  if (e.target.id === "enhGoal") $("enhGoalOut").textContent = e.target.value;
  if (e.target.matches(".opt-slide input")) {
    e.target.nextElementSibling.textContent = e.target.value;
    e.target.classList.toggle("zero", !Number(e.target.value));
  }
  if (key) { const out = $("chibiOut-" + key); if (out) out.textContent = chibiValueText(key, Number(e.target.value)); }
});
$("detail").addEventListener("change", async (e) => {
  if (e.target.closest("#optForm")) return optChange(e.target);
  if (e.target.closest("#optSetup")) { // a newly chosen artifact starts at the highest level
    const level = e.target.name === "artifact" && e.target.form.elements.level;
    if (level) level.value = e.target.value ? level.value || 30 : "";
    return submitSetup(e.target.form);
  }
  if (e.target.id === "enhGoal" || e.target.id === "enhRole") {
    if (e.target.id === "enhGoal") store("enhanceGoal", state.enhanceGoal = Number(e.target.value));
    else store("enhanceRole", state.enhanceRole = e.target.value);
    state.enhanceLimit = 15;
    return renderEnhance();
  }
  if (e.target.id === "rankAddHero") {
    const hero = state.overview.heroes.find((h) => h.key === e.target.value);
    e.target.disabled = true;
    await load("/api/settings", { addHero: hero ? { unitId: hero.unitId } : { all: true } });
    if ($("rankAdd")) $("rankAdd").shown = null; // the list is off: draw it again, also when it failed
    const added = hero && rankHeroes().find((h) => h.key === hero.key);
    return added ? pickRank(added.key) : render();
  }
  if (e.target.id === "optHero") return go("#/optimize/" + encodeURIComponent(e.target.value));
  if (e.target.dataset && e.target.dataset.rank) {
    const rank = parseInt(e.target.value, 10);
    e.target.defaultValue = e.target.value; // done typing
    if (rank > 0) return setRank({ heroId: e.target.dataset.rank, rank });
    $("rankList").shown = null;
    return render();
  }
  if (e.target.dataset && e.target.dataset.chibi) return saveChibi({ [e.target.dataset.chibi]: Number(e.target.value) });
  if (e.target.id === "chibiImpact") return saveChibi({ impact: e.target.checked });
  const hero = selectedHero();
  if (e.target.matches("input[data-shop-want]")) {
    if (e.target.checked) state.shopWant.add(e.target.dataset.shopWant); else state.shopWant.delete(e.target.dataset.shopWant);
    store("shopWant", [...state.shopWant]);
    return renderShop();
  }
  if (e.target.id === "shopBudget") {
    state.shopBudget = Math.max(0, Math.floor(Number(e.target.value) || 0));
    store("shopBudget", state.shopBudget);
    return renderShop();
  }
  if (e.target.matches("input[data-many]")) {
    const id = e.target.dataset.many;
    return tickMany(e.target.checked ? [...state.manyOn, id] : [...state.manyOn].filter((x) => x !== id));
  }
  if (e.target.dataset && e.target.dataset.manySort) return sortMany(e.target.dataset.manySort, e.target.value);
  if (e.target.matches("input[data-fleet]")) {
    if (e.target.checked) state.fleetOff.delete(e.target.dataset.fleet); else state.fleetOff.add(e.target.dataset.fleet);
    store("fleetOff", [...state.fleetOff]);
    return renderFleet();
  }
  if (e.target.id === "startupToggle") {
    try { state.overview = await call("/api/startup", { on: e.target.checked }); } catch (err) { showMessage(err.message); }
    return render();
  }
  if (e.target.id === "autoUpdate") {
    try { state.overview.update = await call("/api/update/auto", { on: e.target.checked }); } catch (err) { showMessage(err.message); }
    return;
  }
  if (e.target.matches("input[data-slot]")) {
    setDone(hero, hero.slots.find((s) => s.slot === e.target.dataset.slot), e.target.checked);
    renderList(); renderDetail();
  } else if (e.target.id === "nicknameInput") {
    await load("/api/settings", { nickname: { unitId: hero.unitId, name: e.target.value } });
  } else if (e.target.id === "linkSelect") {
    await load("/api/settings", { link: { unitId: hero.unitId, heroId: e.target.value || null, previousHeroId: hero.heroId } });
  }
});
$("detail").addEventListener("click", (e) => {
  if (state.route.page === "settings" && packTarget(e)) return packClick(packTarget(e));
  if (START_BUTTONS.includes(e.target.id)) {
    if (state.starting) return;
    const t = e.target;
    return starting(t, () => t.id === "watchStart" ? startWatch()
      : t.id === "equipLive" ? startEquip("live")
      : t.id === "equipGuide" ? startEquip("guide")
      : t.id === "equipUndo" ? startEquip("live", true)
      : t.id === "equipResume" ? resumeEquip()
      : t.id === "fleetStart" ? startFleet()
      : t.id === "shopStart" ? startShop()
      : t.id === "shopResume" ? resumeShop()
      : resumeFleet());
  }
  const rankGo = e.target.closest("button[data-rank-go]");
  if (rankGo) return go("#/optimize/" + encodeURIComponent(rankGo.dataset.rankGo));
  if (e.target.id === "rankUndo") return setRank({ reset: true });
  const rankRow = e.target.closest("tr[data-rank-hero]");
  if (rankRow && !e.target.matches("input")) return pickRank(rankRow.dataset.rankHero);
  const opt = e.target.closest("#optUse, #optUnsave, #optSetupReset, #optReset, #optFilter, [data-opt-gone], [data-opt-del], [data-opt-sort], [data-opt-pick]");
  if (opt) return optClick(opt);
  if (e.target.id === "chibiReset") return saveChibi({ size: 1, speed: 1, dashAt: null });
  const mouse = e.target.closest("button[data-mouse]");
  if (mouse) return setMouseMode(mouse.dataset.mouse === "animated");
  if (e.target.id === "captureBtn") return captureScreen();
  if (e.target.id === "readShopBtn") return readShop();
  if (e.target.id === "detectGameSize") return detectGameSize();
  if (e.target.id === "fitGameSize") return fitGameSize();
  if (e.target.id === "updateCheck") return checkUpdate();
  if (e.target.id === "updateApply") return applyUpdate();
  if (e.target.id === "readGearList") return readGearList();
  if (e.target.id === "watchStop") return stopWatch();
  if (e.target.id === "equipStop") return stopEquip();
  const rf = e.target.closest("button[data-rf]");
  if (rf) {
    const key = "reforge" + rf.dataset.rf;
    state[key] = rf.dataset.rf === "Worn" ? rf.dataset.value === "true" : rf.dataset.value;
    store(key, state[key]);
    return renderReforge();
  }
  const rfHide = e.target.closest("button[data-rf-hide]");
  if (rfHide) {
    const k = rfHide.dataset.rfHide;
    if (state.reforgeHidden.has(k)) state.reforgeHidden.delete(k); else state.reforgeHidden.add(k);
    store("reforgeHidden", [...state.reforgeHidden]);
    return renderReforge();
  }
  if (e.target.id === "rfShowHidden") { state.reforgeShowHidden = !state.reforgeShowHidden; return renderReforge(); }
  if (e.target.id === "enhMore") { state.enhanceLimit += 30; return renderEnhance(); }
  if (e.target.id === "rfMore") { state.reforgeLimit += REFORGE_PAGE; return renderReforge(); }
  if (e.target.id === "rfAll") { state.reforgeLimit = Infinity; return renderReforge(); }
  const rh = e.target.closest("tr[data-hero]");
  if (rh) return go("#/hero/" + encodeURIComponent(rh.dataset.hero));
  if (e.target.id === "manySearch") return searchMany();
  if (e.target.id === "manyStop") return state.many.ctl.abort();
  if (e.target.id === "manyUse") return useMany();
  if (e.target.id === "manyAll") return tickMany(manyHeroes().map((h) => h.heroId));
  if (e.target.id === "manyNone") return tickMany([]);
  if (e.target.id === "fleetStop") return stopFleet();
  if (e.target.id === "shopStop") return stopShop();
  if (e.target.id === "remoteToggle") return toggleRemote(!!e.target.dataset.on);
  if (e.target.id === "fleetAll" || e.target.id === "fleetNone") {
    state.fleetOff = new Set(e.target.id === "fleetAll" ? [] : state.overview.toChange);
    store("fleetOff", [...state.fleetOff]);
    return renderFleet();
  }
  const add = e.target.closest("button[data-add-hero]");
  if (add) { add.disabled = true; return load("/api/settings", { addHero: add.dataset.addHero ? { unitId: add.dataset.addHero } : { all: true } }).then(render); }
  if (e.target.dataset.removeHero) {
    const hero = state.overview.heroes.find((h) => h.key === e.target.dataset.removeHero);
    if (confirm(`Take ${hero.displayName} off the plan, with its planned build, setup and saved builds?`)) load("/api/settings", { removeHero: { heroId: hero.heroId } });
    return;
  }
  const keepBtn = e.target.closest("button[data-keep], button[data-keep-all]");
  if (keepBtn) return keepWorn(keepBtn.dataset.keep ? [keepBtn.dataset.keep] : null);
  const unmod = e.target.closest("button[data-unmod]");
  if (unmod) return load("/api/settings", { undoMod: { ingameId: unmod.dataset.unmod } });
  const unkeep = e.target.closest("button[data-unkeep]");
  if (unkeep) {
    const hero = selectedHero();
    return load("/api/settings", { undoKeep: { heroId: hero.heroId, slot: unkeep.dataset.unkeep || null } });
  }
  const undo = e.target.closest("button[data-undo]");
  if (undo) return load("/api/settings", { undoMove: { heroId: undo.dataset.undo } });
  const f = e.target.closest("button[data-pick]");
  if (f) {
    const set = f.dataset.pick === "element" ? state.pick.elements : state.pick.roles;
    if (set.has(f.dataset.key)) set.delete(f.dataset.key); else set.add(f.dataset.key);
    return rerenderMoveKeepingFocus();
  }
  const t = e.target.closest("button[data-target]");
  if (t) {
    const target = state.overview.heroes.find((h) => h.key === t.dataset.target);
    return moveTo(target.heroId ? { toHeroId: target.heroId } : { toUnitId: target.unitId });
  }
  const n = e.target.closest("button[data-new]");
  if (n) return moveTo({ toNewHeroName: n.dataset.new });
});
$("detail").addEventListener("keydown", (e) => {
  if (e.target.id === "nicknameInput" && e.key === "Enter") e.target.blur();
  if (e.target.id === "packDrop" && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); if (!state.packBusy) $("packFolderInput").click(); }
});
$("fileInput").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (file) await load("/api/upload", await file.text(), { "X-File-Name": file.name });
  e.target.value = "";
});

// ---- keeping gear changed in game as the build ----
async function keepWorn(slots) {
  const hero = selectedHero();
  if (!hero) return;
  const picked = slots || hero.slots.filter((s) => keepable(hero, s)).map((s) => s.slot);
  await load("/api/settings", { keep: { heroId: hero.heroId, unitId: hero.unitId, slots: picked } });
  const now = selectedHero();
  if (!now || !now.slots.some((s) => picked.includes(s.slot) && s.kept)) return; // refused: the message says why
  const from = now.slots.filter((s) => picked.includes(s.slot) && s.keptFrom).map((s) => `the ${s.slot.toLowerCase()} is off ${esc(s.keptFrom)}'s plan`);
  showNotice(`Kept what ${esc(now.displayName)} wears (${esc(picked.map((s) => s.toLowerCase()).join(", "))}) as its build${from.length ? `; ${from.join(", ")}` : ""}.${exportTip(" <b>Export to Fribbels</b> to save it there.")}`);
}

// ---- Fribbels: export and open ----
async function exportToFribbels() {
  try {
    const r = await call("/api/export/fribbels-save", {});
    showNotice(`Saved (replacing the last export) <code>${esc(r.path)}</code> (${r.heroes} heroes, ${r.items} items${r.moves ? `, ${r.moves} moved build${r.moves > 1 ? "s" : ""}` : ""}${r.kept ? `, ${r.kept} piece${r.kept > 1 ? "s" : ""} chosen in this app` : ""}${r.setups ? `, ${r.setups} hero setup${r.setups > 1 ? "s" : ""}` : ""}${r.builds ? `, ${r.builds} change${r.builds > 1 ? "s" : ""} to saved builds` : ""}).
      In Fribbels: <b>Importer</b> tab → <b>Save / Load optimizer data</b> → <b>Load data</b>, and pick this file. What you changed here stops counting as not exported by itself once Fribbels has them.`);
  } catch (err) { showMessage(err.message); }
}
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
// ---- loading gear when the game starts ----
const AUTO_TEXT = {
  waiting: "Listening: your gear loads when you start Epic Seven.",
  capturing: "Epic Seven is open: your gear loads once you're in the lobby.",
  decoding: "Reading your gear…",
  loaded: "Gear loaded from the game.",
  missed: "Epic Seven was already open when the app started. Use Reload to load your gear.",
  off: "Not listening for the game: tick the box below, or scan by hand.",
  unavailable: "Only in the app started with run.bat.",
};
function autoText(st) {
  if (st.reload === "closing" || st.reload === "starting" || st.reload === "error") return st.reloadMessage;
  if (st.state === "error") return st.message;
  return (AUTO_TEXT[st.state] || st.state) + (st.message && st.state !== "loaded" ? " " + st.message : "");
}
function renderAuto(st) {
  state.auto = st;
  // The top bar says only what isn't obvious: listening and loaded are the normal cases.
  const short = !st.enabled ? "" : st.state === "error" ? "can't listen for the game"
    : st.reload === "closing" || st.reload === "starting" ? "reloading…"
    : { capturing: "game open, loading…", decoding: "reading gear…", missed: "game opened before the app: reload" }[st.state] || "";
  $("autoInfo").innerHTML = st.state === "error" || st.state === "missed" ? `<span class="warn">${esc(short)}</span>` : esc(short);
  $("autoToggle").checked = !!st.enabled;
  $("autoToggle").disabled = st.state === "unavailable";
  $("autoReload").disabled = st.state === "unavailable" || st.reload === "closing" || st.reload === "starting";
  const el = $("autoStatus");
  el.className = "scan-status " + (st.state === "error" || st.reload === "error" ? "error" : st.state === "loaded" ? "done" : "");
  el.textContent = st.enabled || st.reload ? autoText(st) : AUTO_TEXT.off;
  $("gearTxtInfo").innerHTML = st.gearTxt
    ? `For Fribbels: every load also writes <code>${esc(st.gearTxt)}</code>. In Fribbels: Importer → <b>Merge</b> → pick that file.`
    : "";
}
async function pollAuto() {
  try {
    const st = await call("/api/auto/status");
    const before = state.auto;
    renderAuto(st);
    if (before && st.scannedAt && st.scannedAt !== before.scannedAt) {
      load();
      if (st.gearTxt) showNotice(`Gear loaded from the game. Fribbels file updated: <code>${esc(st.gearTxt)}</code> (Importer → Merge).`);
    }
  } catch { /* the next poll tries again */ }
}
async function gameReload() {
  if (!confirm("Force quit Epic Seven and start it again to load your gear? Don't do this in the middle of a battle.")) return;
  try { renderAuto(await call("/api/auto/reload", {})); }
  catch (err) { showMessage(err.message); }
}
$("autoToggle").addEventListener("change", async (e) => {
  try { renderAuto(await call("/api/auto/enable", { on: e.target.checked })); }
  catch (err) { showMessage(err.message); }
});
$("autoReload").addEventListener("click", gameReload);
setInterval(pollAuto, 2000);
pollAuto();

// ---- game screen ----
async function saveGameSize(width, height) {
  try {
    setOverview(await call("/api/settings", { gameScreen: { width, height } }));
    showNotice(`Game screen size set to ${esc(width)} × ${esc(height)}.`);
  } catch (err) { showMessage(err.message); }
}
async function detectGameSize() {
  try {
    const r = await call("/api/screen/size");
    const form = $("gameScreenForm");
    if (form) { form.width.value = r.width; form.height.value = r.height; }
    await saveGameSize(r.width, r.height);
  } catch (err) { showMessage(err.message); }
}
async function fitGameSize() {
  try {
    const r = await call("/api/screen/fit", {});
    const want = state.overview.gameScreen, size = `${r.width} × ${r.height}`;
    hideMessage();
    if (Math.abs(r.width - want.width) <= 2 && Math.abs(r.height - want.height) <= 2) showNotice(`The game is ${size}${r.changed ? " now" : " already"}.`);
    else showNotice(`<span class="warn">The game is ${size}, not ${want.width} × ${want.height}: ${r.fullScreen
      ? "it's in full screen, so the app leaves it alone." : "the monitor is too small for it, or the game kept its own size."}</span>`);
  } catch (err) { showMessage(err.message); }
}
async function captureScreen() {
  try {
    const r = await call("/api/screen/capture", {});
    hideMessage();
    const size = `${r.width} × ${r.height}`;
    const warn = r.matches ? "" : `<span class="notice-line warn">The game is ${size}, but Settings say ${r.expected[0]} × ${r.expected[1]}.
      <button type="button" data-use-size="${r.width}x${r.height}">Use ${size}</button></span>`;
    showNotice(`Saved a ${size} screenshot: <code>${esc(r.path)}</code>${warn}
      <a href="/screens/${encodeURIComponent(r.name)}" target="_blank"><img class="capture" src="/screens/${encodeURIComponent(r.name)}" alt="The captured game screen"></a>`);
  } catch (err) { showMessage(err.message); }
}
async function readShop() {
  try {
    showNotice("Reading the Secret Shop…");
    const r = await call("/api/reader/shop", {});
    hideMessage();
    const num = (v) => (v == null ? "?" : Number(v).toLocaleString("en-US"));
    const img = `<a href="/screens/${encodeURIComponent(r.image)}" target="_blank"><img class="capture" src="/screens/${encodeURIComponent(r.image)}" alt="The game screen that was read"></a>`;
    const d = r.dialog;
    let body;
    if (d && d.kind === "buy") body = `Buy dialog: ${esc(d.category || "?")} · <b>${esc(d.name || "?")}</b> for ${num(d.price)} gold.`;
    else if (d && d.kind === "refresh") body = "Refresh dialog: “Use Skystone to refresh?”";
    else if (d) body = "A dialog is open, but its text doesn't say whether it's Buy or Refresh.";
    else if (!r.isShop) body = "The game isn't showing the Secret Shop (read the title as “" + esc(r.title || "nothing") + "”).";
    else body = `Gold ${num(r.gold)} · skystones ${num(r.skystones)}<ul>${r.rows.map((row) => `<li>${esc(row.category || "?")} · <b>${esc(row.name || "?")}</b> · ${num(row.price)} gold${row.sold ? " · sold" : ""}${row.wanted ? ` · <b>wanted (${esc(row.wanted)})</b>` : ""}</li>`).join("") || "<li>No whole row on screen.</li>"}</ul>`;
    showNotice(`${body}${img}`);
  } catch (err) { $("notice").hidden = true; showMessage(err.message); }
}
$("notice").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-use-size]");
  if (b) { const [w, h] = b.dataset.useSize.split("x"); saveGameSize(w, h); }
});

// ---- the Sync page's buttons ----
$("exportBtn").addEventListener("click", exportToFribbels);
$("openFribbelsBtn").addEventListener("click", () => openFribbels());
$("loadSave").addEventListener("click", () => $("fileInput").click());
$("gearTxtPick").addEventListener("click", () => $("gearTxtInput").click());
$("sync").addEventListener("submit", async (e) => {
  e.preventDefault();
  const path = e.target.path.value.trim();
  if (e.target.id === "settingsSaveForm") return path && load("/api/save-path", { path });
  try { setOverview(await call("/api/fribbels/path", { path })); showNotice(path ? "Fribbels location saved." : "Open Fribbels looks in the default install folder."); } catch (err) { showMessage(err.message); }
});
$("updateBtn").addEventListener("click", applyUpdate);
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

// ---- hover descriptions: every title="" becomes a quick, readable tooltip ----
const tip = { el: null, anchor: null, timer: null, x: 0, y: 0 };
function tipText(target) {
  if (target.hasAttribute("title")) {
    const t = target.getAttribute("title");
    target.removeAttribute("title"); // no second, native tooltip
    if (t) { target.dataset.tip = t; if (!target.hasAttribute("aria-description")) target.setAttribute("aria-description", t); }
  }
  return target.dataset.tip || "";
}
function tipAnchor(node) { return node && node.closest ? node.closest("[title], [data-tip]") : null; }
function placeTip() {
  const r = tip.anchor.getBoundingClientRect(), t = tip.el.getBoundingClientRect();
  let top = r.bottom + 6;
  if (top + t.height > innerHeight - 4) top = r.top - t.height - 6;
  const left = Math.max(4, Math.min(r.left + r.width / 2 - t.width / 2, innerWidth - t.width - 4));
  tip.el.style.top = `${Math.max(4, top)}px`; tip.el.style.left = `${left}px`;
}
function showTip(anchor) {
  const text = tipText(anchor);
  if (!text) return hideTip();
  if (!tip.el) {
    tip.el = document.createElement("div"); tip.el.className = "tip"; tip.el.setAttribute("role", "tooltip");
    if ("popover" in tip.el) tip.el.popover = "manual"; // the top layer: above open dialogs too
    document.body.appendChild(tip.el);
  }
  tip.anchor = anchor;
  tip.el.textContent = text;
  if (tip.el.popover) { if (tip.el.matches(":popover-open")) tip.el.hidePopover(); tip.el.showPopover(); }
  placeTip();
  tip.el.classList.add("show");
}
function hideTip() { clearTimeout(tip.timer); tip.anchor = null; if (tip.el) tip.el.classList.remove("show"); }
document.addEventListener("mouseover", (e) => {
  tip.x = e.clientX; tip.y = e.clientY;
  const a = tipAnchor(e.target);
  if (a === tip.anchor) return;
  clearTimeout(tip.timer);
  if (!a) return hideTip();
  tipText(a);
  const showing = tip.el && tip.el.classList.contains("show");
  tip.timer = setTimeout(() => showTip(a), showing ? 0 : 350);
});
document.addEventListener("mousemove", (e) => { tip.x = e.clientX; tip.y = e.clientY; }, { passive: true });
document.addEventListener("focusin", (e) => { const a = tipAnchor(e.target); if (a && e.target.matches(":focus-visible")) showTip(a); });
document.addEventListener("focusout", hideTip);
for (const ev of ["mousedown", "scroll", "keydown"]) document.addEventListener(ev, hideTip, true);
// The page redraws itself every few seconds: keep the tooltip on the button that took the old one's place.
setInterval(() => {
  if (!tip.anchor || tip.anchor.isConnected) return;
  const a = tipAnchor(document.elementFromPoint(tip.x, tip.y));
  if (a) showTip(a); else hideTip();
}, 200);

state.route = parseRoute();
if (state.route.key && KEY_PAGES.includes(state.route.page)) state.selected = state.route.key;
renderShell();
if (state.route.page === "sync") pollScan();
// Still running from before the page was reloaded? Pick it up again, once there are heroes to show it on.
load().then(() => {
  call("/api/watch/status").then((st) => {
    if (st.running && st.heroKey) { state.watch = { key: st.heroKey, running: true, seq: 0, frameSeq: 0, result: null }; render(); pollWatch(); }
  }).catch(() => {});
  call("/api/fleet/status").then((st) => {
    if (st.running || st.canResume) { state.fleet = { running: st.running, seq: 0, st: null }; pollFleet(); }
  }).catch(() => {});
  call("/api/equip/status").then((st) => {
    if ((st.running || st.canResume) && st.heroKey) { state.equip = { key: st.heroKey, running: st.running, seq: 0, frameSeq: 0, st: null }; render(); pollEquip(); }
  }).catch(() => {});
});
// Pick up new optimizer saves automatically (the server only re-reads the file when it changed).
setInterval(() => {
  if (state.fleet && state.fleet.running) return; // the page polls the run; the list changes as heroes finish
  const typing = document.activeElement && document.activeElement.closest("#detail") && document.activeElement.matches("input, select");
  if (!document.hidden && state.overview && !$("fribbelsDialog").open && !typing) {
    if (state.enhance && state.enhance.error) state.enhance = null; // try again
    load();
  }
}, 5000);
