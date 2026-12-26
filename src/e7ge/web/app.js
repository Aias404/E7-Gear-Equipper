"use strict";

const ELEMENTS = [["fire", "Fire"], ["ice", "Ice"], ["earth", "Earth"], ["light", "Light"], ["dark", "Dark"], ["aether", "Aether"]];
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
  empty: "The planned build has no item for this slot.",
};
const BADGE = {
  equipped: "Equipped", on_other_hero: "On another hero", in_inventory: "In inventory",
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
  renaming: null, // key of the hero whose name is a field now
  open: new Set(), // <details> the user opened (their data-open), kept through the page's redraws
  pick: { search: "", newSearch: "", elements: new Set(), roles: new Set() },
  gameHeroes: null, gameHeroesAt: 0, // every hero of the game, and when it was last asked for
  reading: null, // last gear-list read: { key, busy | result + at | error }
  watch: null, // watch mode: { key, running, seq, frameSeq, result, error, readMs }
  equip: null, // equipping one hero: { key, running, seq, frameSeq, st }
  fleet: null, // equipping several heroes: { running, seq, st }
  fleetOff: new Set(stored("fleetOff", [])), // heroes unticked on the "Equip several heroes" page
  setup: null, // the hero setup on the Rank and setup page, and what can be chosen (server.py: hero_setup)
  saving: Promise.resolve(), // the last change made there
  rankSearch: "",
  rankSort: { by: "rank", up: true }, // a stat sorts highest first (up: false) until its column is clicked again
  rankOrder: null, // hero IDs as just ranked, until that is saved: a refresh meanwhile still has the old order
  rankCols: stored("rankCols", ["setup", ...OPT_STATS.map(([k]) => k)]), // the columns shown there
  rankDrag: null, // the hero being dragged to another rank: { key, over: the row it goes next to, after, x, y }
  opt: null, // the Optimize page: { heroId, form, result, busy, error, pick, fromFribbels, id, cancelled, drawn }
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

const HERO_PAGES = ["hero", "move"], OPT_PAGES = ["ranks", "optimize", "builds", "optimize-several"], UPGRADE_PAGES = ["reforge", "enhance"];
const BUILD_PAGES = ["optimize", "builds"]; // Find a build, and the saved ones in the same table
const KEY_PAGES = [...HERO_PAGES, ...BUILD_PAGES, "ranks"]; // their address holds a hero's key
const $ = (id) => document.getElementById(id);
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

// ---- done ticks (kept in the browser) ----
const doneKey = (hero, slot) => `done:${hero.key}:${slot.slot}:${slot.item ? slot.item.id : ""}`;
const isDone = (hero, slot) => stored(doneKey(hero, slot), false);
function setDone(hero, slot, v) { if (v) store(doneKey(hero, slot), true); else localStorage.removeItem("e7ge:" + doneKey(hero, slot)); }
const remaining = (hero) => hero.slots.filter((s) => TODO.has(s.status) && !isDone(hero, s)).length;
// builds with fewer than 6 planned pieces in Fribbels are left out of the "to equip" counts (user, 2026-12-05)
const complete = (hero) => hero.slots.length === 6 && hero.slots.every((s) => s.status !== "empty");
const leftToDo = (hero) => (hero.owned && complete(hero) ? remaining(hero) : 0);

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
  if (state.rankOrder) for (const h of data.heroes) if (h.heroId) { h.savedRank ??= h.rank; h.rank = state.rankOrder.indexOf(h.heroId) + 1; }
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
  const removed = data.savePath ? data.removedHeroes.length : 0;
  const pending = (data.createdCount || 0) + removed + (data.moveCount || 0) + (data.keepCount || 0) + (data.setupCount || 0) + (data.buildCount || 0) + (data.rankChanged ? 1 : 0), n = (count, one, many) => `${count} ${count === 1 ? one : many}`;
  const waiting = [data.createdCount ? n(data.createdCount, "added hero", "added heroes") : "", removed ? `the removal of ${n(removed, "hero", "heroes")}` : "",
    data.moveCount ? n(data.moveCount, "moved build", "moved builds") : "",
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
    const first = same || data.heroes.find((h) => leftToDo(h) > 0) || data.heroes.find(onHeroesTab) || data.heroes[0];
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
// Not here: heroes you don't own, and ones you removed (a search still finds those).
const onHeroesTab = (h) => h.owned && !h.removed;
function visibleHeroes() {
  const q = state.search.toLowerCase();
  const list = state.overview.heroes.filter((h) => (q ? h.owned : onHeroesTab(h))
    && (!q || h.displayName.toLowerCase().includes(q) || h.name.toLowerCase().includes(q))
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
  const heroes = visibleHeroes(), all = ov.heroes.filter(onHeroesTab).length;
  const todoHeroes = ov.heroes.filter((h) => leftToDo(h) > 0).length;
  const todoItems = ov.heroes.reduce((n, h) => n + leftToDo(h), 0);
  $("summary").textContent = (heroes.length === all ? `${all} heroes` : `${heroes.length} of ${all} heroes`)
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
const statTip = (hero) => hero.ownStats ? "This build's stats, worked out by the app with the gear as it is now (not reforged yet)" : "The optimizer build's stats";
function statLine(hero) {
  const s = hero.stats || {};
  const parts = [["Atk", s.atk], ["Def", s.def], ["HP", s.hp], ["Spd", s.spd], ["CC", s.cr, "%"], ["CD", s.cd, "%"], ["Eff", s.eff, "%"], ["Res", s.res, "%"]];
  const shown = parts.filter(([, v]) => v !== null && v !== undefined);
  return shown.length ? `<div class="hero-stats" title="${statTip(hero)}">${shown.map(([k, v, u]) => `<span class="stat"><span class="k">${statName(k)}</span> <b>${esc(v)}${u || ""}</b></span>`).join("")}</div>` : "";
}

// The Gear page's biggest part: the stats with the planned gear on, in the order of the game's own hero screen,
// and what changes from the gear worn now.
const SHEET = [["Attack", "atk", "Atk"], ["Defense", "def", "Def"], ["Health", "hp", "HP"], ["Speed", "spd", "Spd"],
  ["Crit chance", "cr", "CC", "%"], ["Crit damage", "cd", "CD", "%"], ["Effectiveness", "eff", "Eff", "%"], ["Effect resistance", "res", "Res", "%"]];
function statSheet(hero) {
  const s = hero.stats || {}, worn = hero.wornStats || {}, gain = hero.modGain || {};
  const rows = SHEET.filter(([, k]) => typeof s[k] === "number").map(([label, k, short, unit]) => {
    const change = k in worn ? optDiff(s[k] - worn[k]) : "";
    return `<div><dt>${picture("stat", STAT_KEY[short])}${label}</dt><dd>${change ? `<span class="change" title="With the gear ${esc(hero.displayName)} wears now, and what the planned gear changes. When Fribbels' stats count gear as reforged, so do these.">${change}<span>now ${optNum(worn[k])}</span></span>` : ""}
      ${gain[k] ? `<span class="change" title="What the modifications this build counts on (Modify, on the pieces) still change. The big number is without them.">${optDiff(gain[k])}<span class="modified">modified</span></span>` : ""}
      <span>${optNum(s[k])}${unit ? `<small>${unit}</small>` : ""}</span></dd></div>`; });
  return rows.length ? `<dl class="stat-sheet" title="${statTip(hero)}">${rows.join("")}</dl>` : "";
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

// The hero that has the piece on in the game now.
const wearer = (item) => item.ingameId && state.overview.heroes.find((h) => h.slots.some((s) => s.current && s.current.ingameId === item.ingameId));
// One piece as a short row; a click opens the rest: substats, where to find it, what's worn now.
function slotCard(hero, slot) {
  const row = (item, badge, cls) => `${item ? tile(item) : `<span class="tile none"></span>`}<span class="slot-text"><span class="slot-name">${icon("gear", slot.slot.toLowerCase(), "")}${esc(slot.slot)}${item ? `, ${esc(item.set)}` : ""}</span>
    ${item ? `<span class="item-main" title="Main stat">${esc(item.main)}${slot.swap ? MODIFIED_ICON : ""}</span>` : ""}</span><span class="badge ${cls}" title="${esc(BADGE_TIP[slot.status] || "")}">${badge}</span>`;
  const key = "slot:" + slot.slot;
  const card = (cls, head, body) => `<details class="slot ${cls}" data-open="${key}" ${state.open.has(key) ? "open" : ""}><summary title="Click for this piece's substats and where to find it">${head}</summary>${body}</details>`;
  const more = (item, sortBy) => `<div class="slot-about"><span class="rank ${rankClass(item.rank)}">${esc(item.rank || "")}</span>${scoreOf(item)}${item.locked ? " 🔒" : ""}${reforgeTag(item)}</div>
    <ul class="subs">${item.substats.map((s) => substatLine(s, sortBy)).join("")}</ul>`;
  const item = slot.item, current = slot.current;
  if (!item) {
    if (!current) return `<div class="slot bare">${row(null, hero.hasBuild ? BADGE.empty : "Empty", "empty")}</div>`;
    return card("", row(current, hero.hasBuild ? BADGE.empty : "Wearing now", "current"), more(current, null));
  }
  const todo = TODO.has(slot.status);
  const done = todo && isDone(hero, slot);
  const sortBy = slot.location && todo ? slot.location.sortBy : null;
  const now = keepable(hero, slot)
    ? `<div class="now"><span>Wears <span class="rank ${rankClass(current.rank)}">${esc(current.rank || "")}</span> ${esc(current.set)} +${esc(current.enhance)}, ${esc(current.main)}</span>
      <button type="button" class="keep" data-keep="${esc(slot.slot)}" title="Make the ${esc(slot.slot.toLowerCase())} ${esc(hero.displayName)} wears now its planned piece instead of this one, so Equip leaves it on. Export to Fribbels writes it into Fribbels' build too.">Keep worn</button></div>` : "";
  const kept = slot.kept ? `<div class="kept-note" title="You kept this piece from the game or chose it on the Optimize page${slot.keptFrom ? `; Fribbels had it planned for ${esc(slot.keptFrom)}, so it's off that hero's plan now` : ""}. Export to Fribbels writes it into Fribbels' build.">Chosen in this app${slot.keptFrom ? ` (was ${esc(slot.keptFrom)}'s)` : ""}
      <button type="button" data-unkeep="${esc(slot.slot)}" title="Forget this and plan Fribbels' piece for this slot again">Undo</button></div>` : "";
  const swap = slot.swap ? `<div class="kept-note swap-note" title="The build you chose counts on this new value. A range is what the gem can give: that build was chosen before the app kept the value. Use a Greater or Epic modification gem on it in game, then load your gear again (Sync tab), so Equip knows the item's new stats."><span>Modify: ${esc(slot.swap.from)} → ${esc(slot.swap.to)}${MODIFIED_ICON}</span>
      <button type="button" data-unmod="${esc(item.ingameId)}" title="Leave this substat as it is, and don't show this again">Forget</button></div>` : "";
  const tick = todo ? `<label class="done-toggle" title="Tick when you've equipped this item yourself, to dim the card and lower the hero's count. Only kept on this PC; the app also notices equips by itself."><input type="checkbox" data-slot="${esc(slot.slot)}" ${done ? "checked" : ""}> Done</label>` : "";
  const owner = slot.status === "on_other_hero" && wearer(item);
  const badge = done ? "Done" : owner ? `<span role="img" aria-label="Worn by ${esc(owner.displayName)}" title="${esc(owner.displayName)} wears this now. Equipping it takes it off them.">${portrait(owner)}</span>` : BADGE[slot.status] || esc(slot.status);
  return card(done ? "done" : "", row(item, badge, done ? "equipped" : esc(slot.status)),
    `${more(item, sortBy)}${findBox(hero, slot)}${swap}${kept}${todo ? `<div class="slot-foot">${now || "<span></span>"}${tick}</div>` : ""}`);
}

// A slot whose worn piece can be kept as the build: something else than the plan is worn there.
const keepable = (hero, slot) => !!(hero.heroId && hero.unitId && slot.item && slot.current && TODO.has(slot.status)
  && slot.current.ingameId !== slot.item.ingameId);

function heroBand(hero, title, stats = statLine(hero)) {
  const planned = hero.slots.filter((s) => s.item).length, left = remaining(hero);
  const progress = !hero.hasBuild || !planned ? ""
    : `<div class="hero-progress">${slotPips(hero, true)}<span>${left ? `<b>${planned - left} of ${planned}</b> planned pieces on` : `<b>All ${planned}</b> planned pieces on`}</span></div>`;
  return `<div class="hero-id">${face(hero, true)}<div class="hero-title">${title}</div>${stats}${progress}</div>`;
}
const PENCIL = `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 13.5l.7-3L10.6 3a1.4 1.4 0 0 1 2 0l.4.4a1.4 1.4 0 0 1 0 2l-7.5 7.4z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>`;
// The hero's name; the pencil turns it into a field for a nickname (state.renaming: that hero's key).
function heroName(hero, page) {
  if (page !== "hero" || !hero.unitId || !state.overview.scan) return `<h1>${esc(hero.displayName)}</h1>`;
  return state.renaming === hero.key
    ? `<input id="nicknameInput" type="text" maxlength="40" aria-label="Nickname" placeholder="${esc(hero.name)}" value="${esc(hero.nickname || "")}" title="A name of your own for this hero. Enter saves, Esc leaves it as it was, empty goes back to ${esc(hero.name)}.">`
    : `<h1>${esc(hero.displayName)}<button type="button" class="rename" data-rename aria-label="Nickname" title="Give this hero a name of your own, handy for telling two copies apart">${PENCIL}</button></h1>`;
}
const SAVED_TIP = "Every build saved for this hero, in Fribbels or here: its stats and its gear";
// The top of a hero's pages: who it is, the planned build's stats, and tabs to its gear, the optimizer and Move build.
function heroHead(hero, page) {
  const meta = [icon("element", hero.element, ELEMENT_LABEL[hero.element]), ELEMENT_LABEL[hero.element] || "",
    icon("class", hero.role, ROLE_LABEL[hero.role]), ROLE_LABEL[hero.role] || "", hero.stars ? `${hero.stars}★` : "",
    hero.nickname || hero.duplicate ? `<span>${esc(hero.name)}${hero.unitId ? `, in-game ID ${esc(hero.unitId)}` : ""}</span>` : ""].filter(Boolean).join(" ");
  const tabs = [["hero", "Gear", "The planned gear, where to find it, and Equip"],
    (hero.heroId || hero.unitId) && ["optimize", "Optimize", "Search all your gear for the best build for this hero, like Fribbels' Optimizer tab, starting with the last search you did there"],
    hero.heroId && ["builds", "Saved builds", SAVED_TIP],
    hero.heroId && hero.assigned > 0 && !hero.movedTo && ["move", "Move build", "Give this hero's optimizer build to another hero (or one you don't have in Fribbels yet). Export to Fribbels afterwards to keep it there."]].filter(Boolean);
  return `<header class="hero-head el-${esc(hero.element || "none")}">${heroBand(hero, `${heroName(hero, page)}<div class="hero-meta">${meta}</div>`, page === "hero" ? "" : undefined)}
    <nav class="hero-tabs" aria-label="${esc(hero.displayName)}">${tabs.map(([p, label, tip]) => `<a href="#/${p}/${encodeURIComponent(hero.key)}"${p === page ? ` aria-current="page"` : ""} title="${esc(tip)}">${label}</a>`).join("")}</nav></header>`;
}

const removeButton = (hero) => `<button type="button" data-remove-hero="${esc(hero.key)}" title="Takes this hero off the plan, so its gear is free for other heroes. Nothing changes in the game.">Remove hero</button>`;
async function removeHero(hero) {
  const fribbels = hero.createdHere ? "" : `\n\nAdd a hero brings it back with what it has in Fribbels. The next Export to Fribbels leaves it out there too.`;
  if (!confirm(`Remove ${hero.displayName} from the plan? Its planned gear becomes free, it leaves the Heroes tab, and what you set for it in this app (chosen gear, setup, saved builds) is forgotten.${fribbels}`)) return;
  const rows = [...document.querySelectorAll("tr[data-rank-hero]")].map((r) => r.dataset.rankHero), at = rows.indexOf(hero.key);
  const picked = hero.key === state.selected;
  await state.saving; // a rank or setup changed just now
  await load("/api/settings", { removeHero: { heroId: hero.heroId } });
  const gone = !rankHeroes().some((h) => h.heroId === hero.heroId), next = rows[at + 1] || rows[at - 1];
  if (gone && picked && next && state.route.page === "ranks") pickRank(next); // the list stays where it is
}
function keepAllButton(hero) {
  const keep = hero.slots.filter((s) => keepable(hero, s));
  return keep.length ? `<button type="button" data-keep-all title="You changed gear in game and want to keep it: every slot where ${esc(hero.displayName)} wears something other than the plan (${esc(keep.map((s) => s.slot.toLowerCase()).join(", "))}) gets the worn piece as its planned piece, so Equip leaves it on. Export to Fribbels writes it into Fribbels' build too.">Keep worn gear</button>` : "";
}

// ---- reading the game's gear list (only reads the screen; never clicks) ----
function gameCheck(hero) {
  if (!hero.owned || !hero.hasBuild || !hero.slots.some((s) => s.item)) return "";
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
const START_BUTTONS = ["watchStart", "equipLive", "equipGuide", "equipUndo", "equipResume", "fleetStart", "fleetResume", "shopStart", "shopResume", "shopCheck"];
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
  if (state.renaming === hero.key && document.activeElement === $("nicknameInput")) return; // a redraw would lose what is typed
  let note = "";
  if (hero.movedFrom) note += `<div class="move-note">Build moved here from <b>${esc(hero.movedFrom)}</b>.<button type="button" data-undo="${esc(hero.heroId)}" title="Give the build back to ${esc(hero.movedFrom)}">Undo move</button></div>`;
  if (hero.movedTo) note += `<div class="move-note">This hero's build was moved to <b>${esc(hero.movedTo)}</b>.<button type="button" data-undo="${esc(hero.heroId)}" title="Take the build back from ${esc(hero.movedTo)}">Undo move</button></div>`;
  if (hero.kept && hero.kept.length) note += `<div class="move-note"><span>${hero.kept.length === 1 ? `The ${esc(hero.kept[0].toLowerCase())} is` : `${hero.kept.length} pieces are`} chosen in this app${ov.savePath ? ` instead of Fribbels' plan. <b>Export to Fribbels</b> to save ${hero.kept.length === 1 ? "it" : "them"} there` : ""}.</span><button type="button" data-unkeep="" title="Forget these pieces, so Fribbels' plan counts again (or nothing is planned, without one)">Undo</button></div>`;
  if (hero.notScanned) note += !hero.owned ? `<div class="note-box">Not in your gear load. Once you own it, the next gear load finds it by its name.</div>`
    : `<div class="note-box">Not in your gear load. If you own it, ${hero.assigned > 0 ? "" : "find it a build under <b>Optimize</b> first, then "}give this build to it under <b>Move build</b>.</div>`;
  else if (!hero.hasBuild && ov.scan) note += `<div class="note-box">Nothing planned for this hero: showing what it wears now. Find it a build under <b>Optimize</b>.</div>`;
  const row = document.activeElement?.closest("#detail details[data-open] > summary"); // keep the keyboard's place
  $("detail").innerHTML = `${heroHead(hero, "hero")}${note}${gameCheck(hero)}
    <div class="build">${statSheet(hero)}<div class="slots">${hero.slots.map((s) => slotCard(hero, s)).join("")}</div></div>`;
  const again = row && document.querySelector(`#detail [data-open="${row.parentElement.dataset.open}"] > summary`);
  if (again) again.focus({ preventScroll: true });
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

let pressed = 0, owed = false; // when the mouse button went down; the browser's own list never tells when it goes up
document.addEventListener("pointerdown", (e) => { pressed = e.button === 0 && (typable(e.target) || !e.target.closest("select")) ? Date.now() : 0; }, true);
for (const [target, type] of [[document, "pointerup"], [document, "pointercancel"], [window, "blur"]]) {
  target.addEventListener(type, (e) => {
    if (type === "blur" && e.target !== window) return; // only a field that lost the focus
    pressed = 0;
    if (owed) setTimeout(render); // after the click itself
  }, true);
}
function render() {
  owed = Date.now() - pressed < 2000 || typeBox.matches(":popover-open"); // a button replaced while it is held down would lose its click, an open list its select
  if (owed) return;
  renderShell(); renderFilters(); renderList(); renderStage();
  if (!state.overview || state.route.page === "sync") return;
  if (state.route.page === "settings") renderSettings();
  else if (state.route.page === "several") renderFleet();
  else if (state.route.page === "optimize-several") renderMany();
  else if (state.route.page === "gear") renderGear();
  else if (state.route.page === "reforge") renderReforge();
  else if (state.route.page === "enhance") renderEnhance();
  else if (state.route.page === "shop") renderShop();
  else if (state.route.page === "move") renderMove();
  else if (state.route.page === "ranks") renderRanks();
  else if (BUILD_PAGES.includes(state.route.page)) { // a redraw would lose edits and the place in the results: only the header
    if (optShown()) put($("optBand"), optBand(selectedHero())); else renderOptimize();
  }
  else renderDetail();
}

// ---- pages and browser history (URL hash: #/hero/<key>, #/move/<key>, #/ranks/<key>, #/optimize/<key>, #/builds/<key>, #/optimize-several, #/settings/<section>, #/several …) ----
function parseRoute() {
  const m = location.hash.match(/^#\/(hero|move|ranks|optimize-several|optimize|builds|settings|several|gear|reforge|enhance|shop|sync)(?:\/(.*))?$/);
  if (!m) return { page: "hero", key: null };
  return { page: m[1], key: m[2] ? decodeURIComponent(m[2]) : null };
}
function applyRoute() {
  if (location.hash !== noticeAt) $("notice").hidden = true;
  state.route = parseRoute();
  typeBox.hidePopover();
  state.rankDrag = null; // a row that's gone never tells that its drag ended
  if (state.route.key && KEY_PAGES.includes(state.route.page)) {
    state.selected = state.route.key;
    store("selectedKey", state.selected);
  }
  if (state.opt && state.opt.busy) cancelSearch(state.opt); // nobody waits for it any more
  if (BUILD_PAGES.includes(state.route.page)) state.opt = null; // search again: the plan or the gear may have changed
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
  const checked = !!(st && st.state && !st.budget); // only read the skystones
  const ran = !!(st && st.state) && !checked, b = (ran && st.bought) || {};
  const t = st && st.totals && st.totals.runs ? st.totals : null;
  const cells = (now, all, expected = "") => `${ran ? `<td>${now}</td>` : ""}${t ? `<td>${all}</td><td class="muted">${expected}</td>` : ""}`;
  const items = SHOP_ITEMS.map(([key, name, price]) => `<tr><th scope="row"><label title="Buy ${name} whenever a row shows it for exactly ${price}">
    <input type="checkbox" data-shop-want="${key}" ${state.shopWant.has(key) ? "checked" : ""} ${running ? "disabled" : ""}> ${picture("item", key)}${name}</label></th><td class="muted">${price}</td>${cells(num(b[key] || 0), t && num(t.bought[key] || 0), t && t.expected[key] != null ? num(t.expected[key]) : "")}</tr>`).join("");
  const spent = ran || t ? `<tbody class="shop-spent">${[["Refreshes", ran && num(st.refreshes), t && num(t.refreshes)],
    [`${picture("item", "skystone")}Skystones spent`, ran && `${num(st.spent)} of ${num(st.budget)}`, t && num(t.skystones)], [`${picture("item", "gold")}Gold spent`, ran && num(st.goldSpent), t && num(t.gold)]]
    .map(([label, now, all]) => `<tr><th scope="row" colspan="2">${label}</th>${cells(now, all)}</tr>`).join("")}</tbody>` : "";
  const left = st && (running ? st.skystones : st.totals && st.totals.have);
  const have = left == null ? `<span class="muted">${running ? "reading…" : "not read yet"}</span>`
    : `<b>${num(left)}</b>${running ? "" : ` <span class="muted">${esc(whenText(new Date(st.totals.haveAt) / 1000))}</span>`}`;
  const why = !(ran || checked) ? "" : st.state === "stopped" ? (st.error || st.message) : running ? st.message : "";
  const can = state.shopWant.size && state.shopBudget >= 3;
  $("detail").innerHTML = `
    ${pageHead("Refresh the Secret Shop", `Works from any screen, even with the game closed. The app refreshes and buys the ticked items until the budget is spent. F12 or moving the mouse stops.`)}
    <div class="shop"><p class="shop-have">${picture("item", "skystone")}Your skystones: ${have}
      ${running || (st && st.canResume) ? "" : `<button type="button" id="shopCheck" title="Opens the Secret Shop, starting Epic Seven if it's closed, and reads how many skystones you have. Spends nothing.">Check now</button>`}</p>
    <label class="shop-budget" title="Skystones to spend on refreshes in this run (3 per refresh). The run also stops when fewer than 3 are left or the gold runs out.">Spend up to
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
async function startShop(order = { want: [...state.shopWant], budget: Number(state.shopBudget) }) {
  try {
    const st = await call("/api/shop/start", order);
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
const heroLabel = (id) => (state.overview.optimizerHeroes.find((h) => h.heroId === id) || {}).label || "a hero that's gone";

// The search runs as the page opens (most take under a tenth of a second) and again on Search, Reset or a column.
async function searchBuilds(hero, form) {
  const same = state.opt && state.opt.heroId === hero.heroId;
  if (state.opt && state.opt.busy) cancelSearch(state.opt); // the PC has one search less to do
  const o = state.opt = { heroId: hero.heroId, form, result: same ? state.opt.result : null, busy: true, error: null, pick: "0", id: crypto.randomUUID(),
    fromFribbels: same && state.opt.fromFribbels };
  if (form) store("optimize:" + hero.heroId, form); else renderFilterForm();
  renderBuilds();
  try {
    await state.saving; // a setup changed just now counts
    const r = await runSearch(o, hero.heroId, () => { if (state.opt === o) { renderFilterForm(); renderBuilds(); } });
    if (state.opt !== o) return; // a newer search
    o.fromFribbels = r.fromFribbels;
    o.result = r;
    o.error = r.error || null;
  } catch (err) {
    if (state.opt !== o) return;
    o.result = null; o.error = err.message;
  }
  o.busy = false;
  if (state.route.page !== "optimize") return;
  if (!o.form) renderFilterForm(); // the settings didn't come
  renderBuilds();
}

const optShown = () => !!($("optPage") && state.opt && selectedHero() && state.opt.heroId === selectedHero().heroId);

function renderOptimize() {
  const hero = selectedHero(), page = state.route.page, saved = page === "builds";
  if (!hero) { $("detail").innerHTML = GET_STARTED; return; }
  if (!hero.heroId) {
    if (!$("optOutside")) $("detail").innerHTML = `<div id="optOutside"></div>`;
    return put($("optOutside"), `${optTabs(page)}${optBand(hero)}${addToPlan(hero)}`);
  }
  if (!state.opt || state.opt.heroId !== hero.heroId) (saved ? loadSaved : searchBuilds)(hero, stored("optimize:" + hero.heroId, null));
  $("detail").innerHTML = `${optTabs(page)}<div id="optPage" class="${saved ? "saved-builds" : ""}"><div id="optBand"></div>${saved ? "" : `<form id="optForm" class="opt-box"></form>`}<section id="optBuilds"></section><section id="optBuild"></section><div id="optCols" class="pop" popover></div></div>`;
  put($("optBand"), optBand(hero));
  renderFilterForm();
  renderBuilds();
}

// The saved builds take the place of the ones a search finds (`o.saved`), so the table and the gear under it work the same.
async function loadSaved(hero, form) {
  const o = state.opt = { heroId: hero.heroId, saved: true, form: { sort: null }, result: null, busy: true, error: null, pick: "0" };
  try {
    await state.saving; // a setup changed just now counts
    const r = await call("/api/optimize", { heroId: hero.heroId, form, search: false }); // the form: reforged or not, like Find a build
    if (state.opt !== o) return;
    // Fribbels saves a build at every equip there, without a name.
    r.builds = [...r.saved, ...r.savedGone.map((b) => ({ ...b, savedGone: true }))].map((b, n) => ({ ...b, starred: true, label: b.name === hero.name ? `Build ${n + 1}` : b.name,
      gone: 6 - b.items.filter((id) => !r.items[id].gone).length }));
    o.result = r;
  } catch (err) { if (state.opt !== o) return; o.error = err.message; }
  o.busy = false;
  renderBuilds();
}
function sortSaved(o) { // highest first, builds without the stat last; equal ones by the columns clicked before
  const b = pickedBuild(), { sort, then = [] } = o.form;
  o.result.builds.sort((x, y) => [sort, ...then].reduce((d, k) => d || (y.stats?.[k] ?? -Infinity) - (x.stats?.[k] ?? -Infinity), 0));
  if (o.pick !== "now") o.pick = String(o.result.builds.indexOf(b));
}

// Heroes that aren't in the plan: in the game, but not in Fribbels and not added here.
const outsidePlan = () => state.overview.heroes.filter((h) => !h.heroId && h.unitId);
function addToPlan(hero) {
  const all = outsidePlan().filter((h) => h.wearing === 6 && !h.removed).length;
  return `<p class="muted">${esc(hero.displayName)} isn't in your plan yet. It joins with the lowest rank and the gear it wears now. Gear worn by heroes outside the plan counts as free, so another hero's build can take it.</p>
    <div class="page-tools"><button type="button" class="primary" data-add-hero="${esc(hero.unitId)}" title="Plan gear for this hero in the app. Nothing changes in the game or in Fribbels.">Add to plan</button>
    ${all > 1 ? `<button type="button" data-add-hero="" title="${ADD_ALL_TIP}">Add all ${all} heroes that wear six pieces</button>` : ""}</div>`;
}
const ADD_ALL_TIP = "Takes every hero that wears six pieces and isn't in the plan yet into it, so their gear isn't given away for free. Nothing changes in the game or in Fribbels.";

// ---- the Optimizer tab: rank and setup, one hero's builds, several heroes ----
const optTabs = (page) => tabLinks("Optimizer", [
  ["ranks", "Rank and setup", "Which hero gets gear first, and what each one has besides gear: artifact, imprint, exclusive equipment"],
  ["optimize", "Find a build", "Search all your gear for the best build for one hero, starting with its last search", state.selected],
  ["builds", "Saved builds", SAVED_TIP, state.selected],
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
  return `<header class="opt-hero hero-card ${elClass(hero)}">${face(hero)}<div class="hero-title"><div class="hero-pick"><input id="optHero" type="text" role="combobox" aria-expanded="false" aria-controls="optHeroes" aria-autocomplete="list" aria-label="Hero" autocomplete="off" spellcheck="false" value="${esc(`${hero.heroId ? `#${hero.rank} ` : ""}${hero.displayName}`)}" title="The hero whose builds you see. Click for the list in rank order, or type a name or a rank."><div popover="manual" id="optHeroes" class="pop" role="listbox" aria-label="Heroes"></div></div>
    <div class="hero-meta">${hero.setup ? `<span>${esc(lines.join(", ")) || "No artifact or imprint filled in"}</span> <a href="#/ranks/${encodeURIComponent(hero.key)}" title="Change its rank, artifact, imprint and exclusive equipment. They count in every number here.">Change setup</a>` : ""}
      <a href="#/hero/${encodeURIComponent(hero.key)}" title="The planned gear, where to find it, and Equip">Gear and Equip</a></div></div></header>`;
}

// The hero field on Find a build: a click lists every hero in rank order, typing leaves those that match. The marked one is picked by Enter.
function openHeroPick(typed) {
  const field = $("optHero"), box = $("optHeroes"), q = typed ? field.value.trim().toLowerCase() : "";
  const starts = (h) => h.displayName.toLowerCase().startsWith(q) || h.name.toLowerCase().startsWith(q);
  const found = rankHeroes().filter((h) => `#${h.rank} ${h.displayName}\n${h.name}`.toLowerCase().includes(q)).sort((a, b) => starts(b) - starts(a));
  box.innerHTML = found.map((h, n) => `<div role="option" id="heroPick${n}" data-hero-pick="${esc(h.key)}">${portrait(h)}<span class="muted">#${h.rank}</span> <span class="who">${esc(h.displayName)}</span></div>`).join("") || `<p class="muted">No hero in your plan called that.</p>`;
  if (!box.matches(":popover-open")) box.showPopover();
  field.setAttribute("aria-expanded", "true");
  markRow(field, box, q ? box.firstElementChild : box.querySelector(`[data-hero-pick="${CSS.escape(state.selected)}"]`) || box.firstElementChild, !q);
}
// The row that Enter picks, in the list `box` under the text field `field`.
function markRow(field, box, row, middle) {
  if (!row || !row.matches("[role=option]")) return field.removeAttribute("aria-activedescendant");
  for (const old of box.querySelectorAll("[aria-selected]")) old.removeAttribute("aria-selected");
  row.setAttribute("aria-selected", "true");
  field.setAttribute("aria-activedescendant", row.id);
  const end = row.offsetTop + row.offsetHeight - box.clientHeight; // scrollIntoView would move the page too
  box.scrollTop = middle ? (row.offsetTop + end) / 2 : Math.max(end, Math.min(box.scrollTop, row.offsetTop));
}
function markNext(field, box, down) {
  const rows = [...box.querySelectorAll("[role=option]")], next = rows[rows.findIndex((r) => r.matches("[aria-selected]")) + (down ? 1 : -1)];
  if (next) markRow(field, box, next);
}
function closeHeroPick() { // also puts the name back when nothing was picked
  const field = $("optHero");
  field.value = field.defaultValue;
  field.setAttribute("aria-expanded", "false");
  field.removeAttribute("aria-activedescendant");
  $("optHeroes").hidePopover();
}
function pickHero(row) {
  $("optHero").blur();
  if (row.dataset.heroPick !== state.selected) go(`#/${state.route.page}/${encodeURIComponent(row.dataset.heroPick)}`); // the same hero keeps its settings
}
function heroPickKey(e) {
  const box = $("optHeroes"), open = box.matches(":popover-open"), row = box.querySelector("[aria-selected]");
  if (/^Arrow(Up|Down)$/.test(e.key)) {
    e.preventDefault();
    if (!open) openHeroPick(); else markNext(e.target, box, e.key === "ArrowDown");
  } else if (e.key === "Enter" && open && row) pickHero(row);
  else if (e.key === "Escape" && open) { closeHeroPick(); e.target.select(); }
}

// ---- typing in dropdowns ----
// Every select with 10 or more options opens this list instead of its own: type to narrow it down, Enter picks the marked row.
// The select keeps the value and fires `change`, so the pages needn't know.
const typeBox = $("typeBox"), typeField = $("typeField"), typeRows = $("typeRows");
let typeFor = null, typeOpen = false; // the select the list is for; was it open as the mouse button went down
const typable = (el) => el.matches("select") && !el.disabled && el.options.length >= 10;
function openTypeBox(select) {
  if (typeFor) typeFor.style.anchorName = "";
  typeFor = select;
  select.style.anchorName = "--type";
  select.focus({ preventScroll: true }); // closing the list goes back to it
  typeField.value = "";
  typeField.setAttribute("aria-label", select.getAttribute("aria-label") || select.labels[0]?.firstChild.textContent || "Choices");
  typeBox.style.width = typeBox.style.height = "";
  typeBox.showPopover();
  listOptions();
  const { width, height } = typeBox.getBoundingClientRect(); // the field stays put as the list gets shorter
  Object.assign(typeBox.style, { width: `${width}px`, height: `${height}px` });
}
function listOptions() {
  const q = typeField.value.trim().toLowerCase();
  const found = [...typeFor.options].filter((o) => !o.hidden && o.text.toLowerCase().includes(q));
  const group = (o) => o.parentNode.label; // only an optgroup has one
  typeRows.innerHTML = found.map((o, n) => `${group(o) && (!n || group(o) !== group(found[n - 1])) ? `<h4>${esc(group(o))}</h4>` : ""}<div role="option" id="type${o.index}" data-type="${o.index}">${esc(o.text)}</div>`).join("") || `<p class="muted">Nothing called that.</p>`;
  const one = found.filter((o) => o.value !== "all"); // adding every hero is never the first guess
  const best = q ? one.find((o) => o.text.toLowerCase().startsWith(q)) || one[0] || found[0] : found.find((o) => o.selected);
  markRow(typeField, typeRows, $("type" + best?.index), true);
}
function pickOption(row) {
  const select = typeFor, index = Number(row.dataset.type);
  typeBox.hidePopover();
  if (select.selectedIndex === index) return;
  select.selectedIndex = index;
  select.dispatchEvent(new Event("change", { bubbles: true }));
}
document.addEventListener("mousedown", (e) => {
  if (e.button || !typable(e.target)) return;
  e.preventDefault(); // not the browser's own list
  typeOpen = typeBox.matches(":popover-open");
});
document.addEventListener("click", (e) => {
  if (!typable(e.target)) return;
  e.preventDefault(); // a click on its label comes without a mousedown
  if (!(typeOpen && typeFor === e.target)) openTypeBox(e.target);
  typeOpen = false;
});
document.addEventListener("keydown", (e) => {
  if (!typable(e.target) || e.ctrlKey || e.metaKey || (e.altKey && e.key === "F4")) return;
  if (/^(Arrow(Up|Down)|Enter|F4| )$/.test(e.key)) e.preventDefault(); // a letter goes on into the field
  else if (e.key.length > 1 || e.altKey) return;
  openTypeBox(e.target);
});
typeField.addEventListener("input", listOptions);
typeField.addEventListener("keydown", (e) => {
  const row = typeRows.querySelector("[aria-selected]");
  if (/^Arrow(Up|Down)$/.test(e.key)) { e.preventDefault(); markNext(typeField, typeRows, e.key === "ArrowDown"); }
  else if (e.key === "Enter" && row) { e.preventDefault(); pickOption(row); }
  else if (e.key === "Tab") typeBox.hidePopover(); // on from the select
});
typeRows.addEventListener("mousedown", (e) => e.preventDefault()); // the field keeps the focus
typeRows.addEventListener("click", (e) => { const row = e.target.closest("[data-type]"); if (row) pickOption(row); });
typeBox.addEventListener("toggle", (e) => { if (e.newState === "closed" && owed) render(); });

// The field on top of a long list of checkboxes (optDropdown): leaves the ones that match. Enter ticks the first, shown marked.
function findTicks(field) {
  const q = field.value.trim().toLowerCase(), rows = [...field.parentNode.querySelectorAll(".tick")];
  for (const t of rows) { t.parentNode.hidden = !t.textContent.toLowerCase().includes(q); t.classList.remove("next"); }
  const first = q && rows.find((t) => !t.parentNode.hidden);
  if (first) first.classList.add("next");
}
$("detail").addEventListener("beforetoggle", (e) => { // it opens with everything in it
  const field = e.newState === "open" && e.target.querySelector(".drop-find");
  if (field) { field.value = ""; findTicks(field); }
}, true);
function tickFound(field) {
  const list = field.parentNode.id, tick = field.parentNode.querySelector(".tick.next");
  if (!tick) return;
  tick.click(); // draws the form again
  $(list).querySelector(".drop-find").focus(); // for the next one
}

// A list to add one hero, or every hero that wears six pieces. First the ones removed here, last every other hero of the game, also ones you don't own.
function rankAdd(outside, six) {
  loadGameHeroes();
  const removed = state.overview.removedHeroes.map((r) => ({ ...r, name: (outside.find((h) => h.unitId === r.unitId) || {}).displayName || r.name }));
  const back = new Set(removed.map((r) => r.unitId)), fresh = outside.filter((h) => !back.has(h.unitId));
  const listed = new Set([...state.overview.heroes, ...state.overview.removedHeroes].map((h) => h.name)), others = (state.gameHeroes || []).filter((h) => !listed.has(h.name));
  return !outside.length && !others.length && !removed.length ? "" : `<select id="rankAddHero" aria-label="Add a hero to the plan" title="Heroes in your gear load that aren't in the plan join with the lowest rank and the gear they wear now. Until then their gear counts as free. You can also add any other hero of the game, to plan a build before you own it, or bring back one you removed.">
  <option value="" hidden>+ Add a hero…</option>${six > 1 ? `<option value="all">All ${six} that wear six pieces</option>` : ""}
  ${removed.length ? `<optgroup label="Removed here">${removed.map((r) => `<option value="back:${esc(r.heroId)}">${esc(r.name)}</option>`).join("")}</optgroup>` : ""}
  ${fresh.length ? `<optgroup label="In your gear load">${fresh.sort((a, b) => a.displayName.localeCompare(b.displayName)).map((h) => `<option value="${esc(h.key)}">${esc(h.displayName)}</option>`).join("")}</optgroup>` : ""}
  ${others.length ? `<optgroup label="Other heroes in the game">${others.map((h) => `<option value="new:${esc(h.name)}">${esc(h.name)}</option>`).join("")}</optgroup>` : ""}</select>`;
}
function loadGameHeroes() { // again after an hour (a new hero), or a minute when there were none (no internet)
  if (Date.now() - state.gameHeroesAt < (state.gameHeroes && state.gameHeroes.length ? 3600000 : 60000)) return;
  state.gameHeroesAt = Date.now();
  call("/api/gamedata/heroes").then((list) => { state.gameHeroes = list; if (state.route.page === "move") rerenderMoveKeepingFocus(); else if (state.route.page === "ranks") render(); })
    .catch(() => {}); // asked for again
}
const rankStat = (h, k) => k === "bs" ? buildScore(h) : h.stats[k] ?? h.ratings[k];
// The planned build's score by the priorities of the hero's last search, the same sum as optimizer.py's.
function buildScore(h) {
  const { points, priority } = h.buildScore, p = (manyForm(h) || { priority }).priority;
  const top = p ? Math.max(...Object.values(p).map(Math.abs), 0) : 0;
  return points && top ? Math.floor(OPT_STATS.reduce((sum, [k]) => sum + points[k] * (p[k] || 0) / top, 0) + 1e-3) : null;
}
function sortedRanks() {
  const { by, up } = state.rankSort, heroes = rankHeroes();
  if (by === "rank") return heroes;
  const value = new Map(heroes.map((h) => [h, rankStat(h, by)]));
  const known = heroes.filter((h) => value.get(h) != null); // heroes without the stat go last both ways
  return [...known.sort((a, b) => (value.get(a) - value.get(b)) * (up ? 1 : -1)), ...heroes.filter((h) => value.get(h) == null)];
}
function renderRanks() {
  if (state.rankDrag) return; // the row in the hand stays; the drop draws the list again
  const all = rankHeroes(), hero = all.find((h) => h.key === state.selected) || all[0], q = state.rankSearch.toLowerCase();
  const outside = outsidePlan(), six = outside.filter((h) => h.wearing === 6 && !h.removed).length;
  if (!all.length) {
    $("detail").innerHTML = `${optTabs("ranks")}${outside.length || state.overview.removedHeroes.length ? `<p class="muted">Your plan is empty. Add the heroes you want builds for: each joins with the gear it wears now, and you can rank them afterwards.</p>${rankAdd(outside, six)}` : GET_STARTED}`;
    return;
  }
  if (!$("rankList")) {
    $("detail").innerHTML = `${optTabs("ranks")}<div class="ranks"><section><div class="page-tools">
        <input id="rankSearch" type="search" placeholder="Search heroes" aria-label="Search heroes" value="${esc(state.rankSearch)}"><span id="rankAdd"></span><span id="rankReset"></span>
        <button type="button" id="rankColumns" popovertarget="rankCols" title="Choose which columns the table shows: the setup, stats, and what Find a build works out, like EHP and MaxCrit">Columns</button><div id="rankCols" class="pop" popover></div></div>
      <div id="rankList" class="table-wrap"></div></section><aside id="rankPanel"></aside></div>`;
  }
  put($("rankAdd"), rankAdd(outside, six));
  put($("rankReset"), state.overview.rankChanged ? `<button type="button" id="rankUndo" title="Forget the ranks changed here and use the order of Fribbels' Heroes tab again">Back to Fribbels' order</button>` : "");
  const { by, up } = state.rankSort, byRank = by === "rank";
  const setup = state.rankCols.includes("setup"), columns = OPT_COLUMNS.filter(([k]) => k === by || state.rankCols.includes(k));
  const row = (h) => { const [artifact, rest] = setupLines(h.setup);
    return `<tr data-rank-hero="${esc(h.key)}" class="${h === hero ? "on" : ""}" ${byRank ? `draggable="true"` : ""}>
      <td class="rank-place"><span class="grip" title="Drag ${esc(h.displayName)} to another place"></span><input type="number" min="1" max="${all.length}" value="${h.rank}" data-rank="${esc(h.heroId)}" aria-label="Rank of ${esc(h.displayName)}" title="Type another place and press Enter. 1 gets its gear first."></td>
      <td><span class="rf-hero hero-card ${elClass(h)}">${face(h)}<button type="button" class="link name" title="Click for ${esc(h.displayName)}'s setup on the right, double-click to find a build">${esc(h.displayName)}</button></span></td>
      ${!setup ? "" : `<td class="rank-setup" title="${esc([artifact, rest].filter(Boolean).join(", "))}">${h.setup ? picture("artifact", h.setup.artifact) : ""}${artifact || rest ? `${esc(artifact || "No artifact")}<span class="muted">${esc(rest)}</span>` : `<span class="muted">Not filled in</span>`}</td>`}
      ${columns.map(([k]) => { const v = rankStat(h, k); return `<td class="rank-stat ${k === by ? "by" : ""}">${v == null ? "" : optNum(v)}</td>`; }).join("")}
      <td class="rank-remove"><button type="button" class="link" data-remove-hero="${esc(h.key)}" aria-label="Remove ${esc(h.displayName)}" title="Remove ${esc(h.displayName)} from the plan">✕</button></td></tr>`; };
  const shown = sortedRanks().filter((h) => !q || h.displayName.toLowerCase().includes(q) || h.name.toLowerCase().includes(q));
  const at = $("rankList").contains(document.activeElement) ? document.activeElement : null;
  if (!at || !at.matches("input") || at.value === at.defaultValue) put($("rankList"), !shown.length ? `<p class="muted">No hero called that.</p>` : `<table class="reforge-table rank-table"><thead><tr><th aria-sort="${byRank ? "ascending" : "none"}"><button type="button" class="link" data-rank-sort="rank" title="${byRank ? "1 gets its gear first. Drag a hero or type another number: the others move along." : "Sort by rank again. Then you can drag heroes to another place."}">Rank</button></th><th>Hero</th>${setup ? `<th class="rank-setup">Setup</th>` : ""}
    ${columns.map(([k, n, tip]) => `<th class="rank-stat" aria-sort="${k !== by ? "none" : up ? "ascending" : "descending"}"><button type="button" class="link" data-rank-sort="${k}" title="${esc(tip)}. ${k !== by ? "Click to sort by it, highest first." : up ? "Lowest first. Click for highest first." : "Highest first. Click for lowest first."}">${STAT_KEY[n] ? statName(n) : n}</button></th>`).join("")}<th class="rank-remove"></th></tr></thead><tbody>${shown.map(row).join("")}</tbody></table>`); // not while a rank is being typed
  if (at && !at.isConnected) { // the focus goes with the hero's row
    const now = document.querySelector(at.dataset.rankSort ? `[data-rank-sort=${at.dataset.rankSort}]` : `tr[data-rank-hero="${CSS.escape(at.closest("tr").dataset.rankHero)}"] ${at.matches("input") ? "input" : ".name"}`);
    if (now) { now.focus(); if (now.select) now.select(); }
  }
  renderSetup(hero);
}
function renderRankColumns() {
  const { by } = state.rankSort, on = state.rankCols;
  const tick = ([k, label, tip]) => columnTick(`data-rank-col="${k}"`, label, `${tip}${k === by ? ". The heroes are sorted by this, so it always shows." : ""}`, k === by || on.includes(k), k === by);
  $("rankCols").innerHTML = `<div class="ticks"><div>${[["setup", "Setup", "Artifact, imprint and exclusive equipment"], ...OPT_STATS].map(tick).join("")}</div><div>${OPT_RATINGS.map(tick).join("")}</div></div>`;
}
function pickRank(key) { // stays in place: no new page, so no jump to the top
  state.selected = state.route.key = key;
  store("selectedKey", key);
  history.replaceState(null, "", "#/ranks/" + encodeURIComponent(key));
  render();
}
function setRank(body) { // in line with saveSetup, so a search waits for it too
  const mine = state.rankSave = {};
  state.saving = state.saving.then(async () => {
    let data = null;
    try { data = await call("/api/settings", { rank: body }); hideMessage(); } catch (err) { showMessage(err.message); }
    if (state.rankSave !== mine) return; // the list already shows a newer change
    state.rankOrder = null;
    if (!data) for (const h of state.overview.heroes) h.rank = h.savedRank ?? h.rank;
    setOverview(data || state.overview);
  });
}
function moveRank(hero, before) { // before: the hero that comes right after it, none = last
  const order = rankHeroes().filter((h) => h !== hero), at = before ? order.indexOf(before) : order.length;
  order.splice(at, 0, hero);
  if (at + 1 === hero.rank) return render();
  state.rankOrder = order.map((h) => h.heroId);
  setOverview(state.overview); // shown right away, then saved
  setRank({ heroId: hero.heroId, rank: at + 1 });
}

// ---- dragging a hero to another rank ----
document.addEventListener("dragstart", (e) => {
  const row = e.target;
  if (!row.matches || !row.matches("tr[data-rank-hero]")) return; // text out of a number field, for one
  state.rankDrag = { key: row.dataset.rankHero };
  requestAnimationFrame(scrollRankDrag);
  e.dataTransfer.effectAllowed = "move";
  e.dataTransfer.setDragImage(row.querySelector(".hero-card"), 20, 24);
  row.classList.add("dragged");
});
// Also on dragenter and drop itself: a quick drop comes before the next dragover, which would lose it or put it a row off.
for (const type of ["dragenter", "dragover", "drop"]) document.addEventListener(type, (e) => {
  const drag = state.rankDrag;
  if (!drag) return;
  drag.x = e.clientX; drag.y = e.clientY;
  aimRankDrag(drag);
  if (drag.over) e.preventDefault();
});
// The rows in view: under the headings (and the top bar), above the sideways scrollbar.
function rankView() {
  const list = $("rankList"), box = list.getBoundingClientRect();
  return { list, top: Math.max(list.querySelector("th").getBoundingClientRect().bottom, document.querySelector(".topbar").getBoundingClientRect().bottom),
    bottom: Math.min(box.top + list.clientHeight, innerHeight) };
}
// Marks the row it would go next to. Above or below the list that's the first or last row in view.
function aimRankDrag(drag) {
  const { top, bottom } = rankView(), y = Math.min(Math.max(drag.y, top + 1), bottom - 1);
  const at = document.elementFromPoint(drag.x, y), row = at && at.closest("tr[data-rank-hero]");
  if (drag.over) drag.over.classList.remove("drop-above", "drop-below");
  drag.over = row;
  if (!row) return;
  const box = row.getBoundingClientRect();
  drag.after = y > box.top + box.height / 2;
  row.classList.add(drag.after ? "drop-below" : "drop-above");
}
// Held near the top or bottom of the list, or past it, the list scrolls: faster further out.
function scrollRankDrag(now) {
  const drag = state.rankDrag;
  if (!drag) return;
  requestAnimationFrame(scrollRankDrag);
  const passed = Math.min(now - (drag.now || now), 50);
  drag.now = now;
  const { list, top, bottom } = rankView(), edge = Math.min(30, (bottom - top) / 4); // half a row: pausing on the outer row in view doesn't scroll it away
  const out = !drag.over ? 0 : drag.y < top + edge ? drag.y - top - edge : Math.max(0, drag.y - bottom + edge);
  if (!out) { drag.since = null; drag.rest = 0; return; }
  drag.since ??= now;
  if (now - drag.since < 200) return; // only passing by, or let go right there
  drag.rest += Math.max(-3000, Math.min(3000, out * 25)) * passed / 1000;
  const px = Math.trunc(drag.rest); // a part of a pixel would be lost
  if (!px) return;
  drag.rest -= px;
  const was = list.scrollTop;
  list.scrollTop += px;
  // In a small window (part of) the list is off the screen: then the page scrolls, down no further than the list goes.
  if (list.scrollTop === was) scrollBy(0, Math.min(px, Math.max(0, list.getBoundingClientRect().bottom - innerHeight)));
  aimRankDrag(drag);
}
document.addEventListener("drop", (e) => {
  const { key, over, after } = state.rankDrag || {};
  if (!over) return;
  endRankDrag();
  const all = rankHeroes(), hero = all.find((h) => h.key === key), others = all.filter((h) => h !== hero);
  const at = others.findIndex((h) => h.key === over.dataset.rankHero);
  if (hero && at >= 0) moveRank(hero, others[at + (after ? 1 : 0)]); // not on itself, nor gone meanwhile
});
document.addEventListener("dragend", () => { if (state.rankDrag) endRankDrag(); }); // let go somewhere else, or Esc
function endRankDrag() {
  state.rankDrag = null;
  for (const row of document.querySelectorAll("tr[data-rank-hero]")) row.classList.remove("dragged", "drop-above", "drop-below");
  render();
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
      <p id="setupOwn"></p>${removeButton(hero)}</form>`}`;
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
// One line per choice: what's chosen, and a list with checkboxes that stays open. `least`: a field behind each ticked value.
const MAIN_PIC = { AttackPercent: "atk", HealthPercent: "hp", DefensePercent: "def", Speed: "spd", CriticalHitChancePercent: "cr",
  CriticalHitDamagePercent: "cd", EffectivenessPercent: "eff", EffectResistancePercent: "res", Attack: "atk", Health: "hp", Defense: "def" };
const MAIN_SHORT = { AttackPercent: "Atk %", HealthPercent: "HP %", DefensePercent: "Def %", CriticalHitDamagePercent: "Crit dmg", EffectivenessPercent: "Eff",
  EffectResistancePercent: "Res", Attack: "Atk", Health: "HP", Defense: "Def" };
function optDropdown(path, label, chosen, options, name, tip, any = "any", pic = (k) => picture("stat", MAIN_PIC[k]), least = () => "", foot = "") {
  const id = "pick-" + path.replace(".", "-"), sets = path.startsWith("sets");
  const says = !chosen.length ? `<span class="muted">${esc(any)}</span>` : chosen.length < 3 ? chosen.map((v) => `<span>${pic(v)}${esc(MAIN_SHORT[v] || name(v))}</span>`).join("")
    : sets ? chosen.map(pic).join("") : `<span class="cut">${esc(chosen.map((v) => MAIN_SHORT[v] || name(v)).join(", "))}</span>`;
  const row = (v) => `<div><label class="tick"><input type="checkbox" data-opt-tick="${path}" value="${esc(v)}" ${chosen.includes(v) ? "checked" : ""}>${pic(v)}<span>${esc(name(v))}</span></label>${chosen.includes(v) ? least(v) : ""}</div>`;
  return `<div class="opt-drop"><span class="muted">${esc(label)}</span>
    <button type="button" class="${chosen.length ? "chosen" : ""}" popovertarget="${id}" title="${esc(tip)}" aria-label="${esc(`${label}: ${chosen.map(name).join(" or ") || any}`)}">${says}</button>
    <div popover id="${id}" class="pop">${options.flatMap(([, values]) => values).length < 10 ? "" : `<input type="text" class="drop-find" placeholder="Type to search" aria-label="${esc(label)}: type to search" autocomplete="off" spellcheck="false" autofocus>`}<div class="${options.length > 1 ? "ticks" : ""}">${options.map(([group, values]) => `<div>${group ? `<h4>${group}</h4>` : ""}${values.map(row).join("")}</div>`).join("")}</div>${foot}</div></div>`;
}
function optSubstats(f) {
  const chosen = Object.keys(f.forced), most = Math.min(chosen.length, 5);
  const count = most < 2 ? "" : `<label class="opt-count" title="How many of these substats every piece must have">At least <select data-opt-num="forced_count">${Array.from({ length: most }, (_, n) => `<option ${n + 1 === Math.min(f.forced_count || 1, most) ? "selected" : ""}>${n + 1}</option>`).join("")}</select> of these on every piece</label>`;
  return optDropdown("forced", "Substats", chosen, [["", Object.keys(MAIN_LABEL)]], (k) => MAIN_LABEL[k], FORCED_TIP, "any", undefined,
    (k) => optNumber(`forced.${k}`, f.forced[k], `Lowest ${MAIN_LABEL[k]} on a piece. Empty = any.`, `min="0" placeholder="min"`), count);
}

// Back to the hero's last search in Fribbels, which is only known once the server answered.
const optReset = (o) => `<button type="button" id="optReset" title="${o.fromFribbels ? "Fill the settings in from this hero's last search in Fribbels again. Not copied: his filters on gear score, CP, skill damage, forced substats and substat modifications." : "Clear every setting"}">${o.fromFribbels ? "Reset" : "Clear"}</button>`;
function renderFilterForm() {
  const box = $("optForm"), f = state.opt && state.opt.form;
  if (!box) return;
  if (!f) { box.innerHTML = `<p class="muted">${state.opt && state.opt.busy ? "Searching…" : ""}</p>`; return; }
  const p = filterParts(f, selectedHero(), optDropdown), folded = stored("optFolded", false), at = box.querySelector(".opt-groups")?.scrollTop;
  const group = (name, title, html) => `<section class="opt-${name}"><h3>${title}</h3>${html}</section>`;
  box.classList.toggle("folded", folded);
  box.innerHTML = `<div class="opt-bar"><button type="button" id="optFold" class="link" aria-expanded="${!folded}" title="${folded ? "Show the settings" : "Fold the settings away, for more room for the builds and their gear"}"><span class="caret" aria-hidden="true"></span>Settings</button>
      <button type="submit" class="primary" title="Find the best builds with these filters. It never changes anything in Fribbels or the game.">Search</button>
      <span id="optFrom">${optReset(state.opt)}</span></div>
    ${folded ? `<ul class="opt-sum">${filterWords(f, (s) => setIcon(s) + setName(s)).map((t) => `<li>${t}</li>`).join("") || "<li>No limits: any gear counts</li>"}</ul>` : `<div class="opt-groups">${group("gear", "Sets and main stats", p.sets + p.mains + optSubstats(f))}${group("stats", "Stats", p.stats)}${group("ratings", "Ratings", p.ratings)}${group("use", "Gear to use", p.use + p.modify + p.without)}</div>`}`;
  if (at && !folded) box.querySelector(".opt-groups").scrollTop = at;
}

// The colour behind a number: greener the further above the average of the builds listed, redder the further below.
function shader(all, k) {
  const v = all.map((s) => s?.[k]).filter((x) => x != null), min = Math.min(...v), max = Math.max(...v), mean = v.reduce((a, b) => a + b, 0) / v.length;
  return (x) => {
    const up = x > mean, far = up ? (x - mean) / (max - mean || 1) : (mean - x) / (mean - min || 1);
    return min === max ? "" : ` style="--heat: color-mix(in srgb, ${up ? "#2c9c5c" : "#a62c36"} ${Math.round(Math.min(far, 1) * 85)}%, transparent)"`;
  };
}

// The columns left out of the table, per hero. The one the builds are sorted by always shows.
const hiddenColumns = () => stored("optHidden:" + state.opt.heroId, []);
const columnTick = (attr, label, tip, on, fixed) => `<label class="tick" title="${esc(tip)}"><input type="checkbox" ${attr} ${on ? "checked" : ""} ${fixed ? "disabled" : ""}><span>${STAT_KEY[label] ? statName(label) : label}</span></label>`;
function renderColumnPicker() {
  const hidden = hiddenColumns(), sort = state.opt.form.sort;
  const tick = ([k, label, tip]) => columnTick(`data-opt-col="${k}"`, label, `${tip}${k === sort ? ". The builds are sorted by this, so it always shows." : ""}`, k === sort || !hidden.includes(k), k === sort);
  $("optCols").innerHTML = `<div class="ticks">${[OPT_STATS, OPT_RATINGS.filter(optFits(selectedHero()))].map((list) => `<div>${list.map(tick).join("")}</div>`).join("")}</div>
    <button type="button" id="optColsAll" ${hidden.length ? "" : "disabled"} title="Show every column again for this hero">Show all</button>`;
}
function hideColumn(k, hide) {
  const hidden = hiddenColumns().filter((c) => c !== k);
  store("optHidden:" + state.opt.heroId, hide ? [...hidden, k] : hidden);
  $("optColsAll").disabled = !hide && !hidden.length;
  renderBuilds();
}

// What was searched, counted like Fribbels' "Filter/Search details".
function searchNumbers(r) {
  const slot = (s) => { const n = r.candidates[s], all = r.slotItems[s], share = all ? Math.round(100 * n / all) : 0;
    return `<span title="${s}: ${optNum(n)} of your ${optNum(all)} pieces are left to pick from after your settings (${share}%)">${icon("gear", s.toLowerCase())}<b>${optNum(n)}</b> / ${optNum(all)} (${share}%)</span>`; };
  const all = permutations(r);
  return `<p class="opt-numbers">${SLOT_NAMES.map(slot).join("")}
    <span title="Every way to pick one of these pieces per slot: the numbers multiplied, like in Fribbels">Permutations <b>${all}</b></span>
    <span title="${r.complete ? "All of them are covered. The app doesn't try them one by one like Fribbels: it skips groups that can't fit the settings or beat the builds in the list." : "The search stopped before it covered all of them."}">Searched <b>${r.complete ? all : "not all"}</b></span></p>`;
}

function renderBuilds() {
  const box = $("optBuilds"), o = state.opt;
  if (!box || !o) return;
  if ($("optFrom")) $("optFrom").innerHTML = optReset(o);
  const r = o.result, searching = `<p class="opt-found" role="status">${o.saved ? "Loading…" : "Searching…"}</p>`;
  $("optBuild").innerHTML = "";
  if (o.busy && !(o.form && r && r.candidates)) { box.innerHTML = o.form ? searching : ""; return; }
  if (!r) { box.innerHTML = `<div class="read-msg bad">${esc(o.error)}</div>`; return; }
  const builds = r.builds || [];
  const out = r.leftOut ? ` <span title="Sold, extracted or in storage since Fribbels' last import, or entered in Fribbels by hand: Equip couldn't find them.">${optNum(r.leftOut)} that aren't in your gear load left out.</span>` : "";
  const late = o.busy || o.error || r.complete ? "" : ` <span class="warn">${stoppedText(r)} A higher minimum or a lower Top % makes the search faster.</span>`;
  const sort = o.form.sort;
  const numbers = o.error || !r.candidates ? "" : searchNumbers(r);
  const found = o.saved ? savedText(builds.length) : o.busy ? searching : o.error ? `<div class="read-msg bad">${esc(o.error)}</div>` : builds.length
    ? `<p class="opt-found">The ${builds.length === 1 ? "only build that fits" : `best ${builds.length} builds by ${sortText(o.form, (text) => `<b>${text}</b>`)}`}, from ${optNum(r.itemCount)} items.${late || " Click a column to find the best builds by it."}${out}</p>` : !r.complete
    ? `<div class="empty-note"><b>No build found yet.</b>${late}</div>`
    : `<div class="empty-note"><b>No build fits these filters.</b> Lower a minimum, allow more main stats or raise Top %.${out}</div>`;
  if (!builds.length && !r.current) { box.innerHTML = found + numbers; return; }
  const shown = builds.length ? builds.map((b) => b.stats) : [r.current.stats];
  const hidden = hiddenColumns();
  const columns = OPT_COLUMNS.filter(optFits(selectedHero())).filter(([k]) => k === sort || !hidden.includes(k)).map((c) => [...c, shader(shown, c[0])]);
  const cells = (stats) => columns.map(([k, , , heat]) => stats?.[k] == null ? "<td></td>" : `<td class="heat ${k === sort ? "by" : ""}"${heat(stats[k])}>${optNum(stats[k])}</td>`).join("");
  const taken = (b) => b.items.filter((id) => { const w = r.items[id].ownerId; return w && w !== selectedHero().heroId; }).length;
  const swaps = builds.some(swapCount);
  const row = (pick, b, label, tip, cls = "") => { const saved = starOf(b);
    return `<tr data-opt-pick="${pick}" class="${cls}"><td><button type="button" class="link" title="${esc(tip)}">${esc(label)}</button>${b.gone ? ` <span class="badge missing" title="${esc(BADGE_TIP.missing)}">${b.gone === 1 ? "1 piece" : `${b.gone} pieces`} gone</span>` : ""}</td><td class="opt-star">${saved ? `<span title="${esc(`You saved this build as "${saved.name}"`)}">★</span>` : ""}</td><td class="opt-sets">${setIcons(b.items.map((id) => r.items[id]))}</td>${cells(b.stats)}<td>${taken(b) || ""}</td>${swaps ? `<td>${swapCount(b) || ""}</td>` : ""}</tr>`; };
  if (!pickedBuild()) o.pick = builds.length ? "0" : "now";
  const old = box.querySelector(".opt-results"), left = old && old.scrollLeft, top = old && o.drawn === r ? old.scrollTop : 0; // a star or a column: same place in the list
  o.drawn = r;
  box.innerHTML = `<div class="opt-above">${found}<button type="button" id="optColumns" popovertarget="optCols" title="Choose which columns this hero's table shows">Columns${hidden.length ? ` (${hidden.length} hidden)` : ""}</button></div>${numbers}
    <div class="table-wrap opt-results"><table class="reforge-table"><thead><tr><th colspan="2">${o.saved ? "Build" : ""}</th><th class="opt-sets">Sets</th>${columns.map(([k, label, tip]) => `<th aria-sort="${k === sort ? "descending" : "none"}"><button type="button" class="link" data-opt-sort="${k}" title="${esc(tip)}. ${o.saved ? "Click to sort by this, highest first." : "Click to find the best builds by this."} Equal ones are sorted by what you clicked before.">${OPT_STATS.some(([s]) => s === k) ? statName(label) : label}${k === sort ? " ↓" : ""}</button></th>`).join("")}<th title="Pieces planned for other heroes now">Taken</th>${swaps ? `<th title="Pieces this build wants a substat modification on">Modify</th>` : ""}</tr>
      ${r.current ? row("now", r.current, "Now", `The build this hero has planned now${r.current.items.length < 6 ? ` (${r.current.items.length} of 6 pieces)` : ""}. Click to show its gear.`, "opt-current") : ""}</thead>
      <tbody>${builds.map((b, n) => row(n, b, b.label || n + 1, "Show this build's gear. The arrow keys go up and down the list.")).join("")}</tbody></table></div>`;
  if (old) box.querySelector(".opt-results").scrollTo({ left, top, behavior: "instant" });
  renderBuild();
}

const savedText = (n) => n ? `<p class="opt-found">${n === 1 ? "The build" : `The ${n} builds`} saved for ${esc(selectedHero().displayName)}, in Fribbels or here.${n === 1 ? "" : " Click a column to sort by it."}</p>`
  : `<div class="empty-note"><b>No saved builds yet.</b> Press <b>☆ Save</b> on a build under <b>Find a build</b>. Builds you saved or equipped in Fribbels show up here too.</div>`;

// The build whose gear is shown. `pick`: "now" or "0" (found).
function pickedBuild() {
  const { result: r, pick } = state.opt;
  return pick === "now" ? r.current : (r.builds || [])[pick];
}
const savedLike = (b) => state.opt.result.saved.findIndex((s) => b.items.length === 6 && s.items.every((id) => b.items.includes(id)));

const starOf = (b) => b.starred === undefined ? state.opt.result.saved[savedLike(b)] : b.starred && b; // the saved build it is

// A piece of the shown build, narrow enough for six next to each other.
// Without a gear load it says nothing about who wears it: which hero a game unit is would be a guess from the plan.
function pieceCard(i, swap, hero) {
  const pair = (text) => { const cut = text.lastIndexOf(" "); // "Speed 14": the value is the last word
    return [esc(text.slice(0, cut).replace("Effect Res", "Res")), `<b>${esc(text.slice(cut + 1))}</b>`]; };
  const line = (s) => { const [name, value] = pair(s.text);
    if (swap && s.type === swap.from) return `<li class="modified" title="This build counts on changing ${esc(s.text)} with a modification gem. ${state.opt.saved ? "The new value is what Fribbels counted on." : "The new value is what the gem setting of the search counts on."}"><s>${esc(s.text)}</s><b>${esc(swap.text.replace("Effect Res", "Res"))}${MODIFIED_ICON}</b></li>`;
    return s.modified ? `<li class="modified" title="${MODIFIED_TIP}"><span>${name}${MODIFIED_ICON}</span>${value}</li>` : `<li><span>${name}</span>${value}</li>`; };
  const loaded = state.overview.scan, on = loaded && wearer(i), wears = esc(wornText(i, on, hero));
  const old = leftBehind(i, on, hero); // no portrait then: it would say the piece is still in that hero's build
  const face = i.ownerId ? state.overview.heroes.find((h) => h.heroId === i.ownerId) : old ? null : on;
  const owner = i.gone ? `<span class="badge missing" title="${esc(i.ingameId ? BADGE_TIP.missing : BADGE_TIP.not_scanned)}">${i.ingameId ? "Not in your gear any more" : "No in-game ID"}</span>` : i.ownerId === hero.heroId ? `<span class="badge equipped">Planned now</span>`
    : i.ownerId ? `<span class="badge on_other_hero" title="It comes off that hero's build if you use this one">Planned for ${esc(heroLabel(i.ownerId))}</span>` : "";
  return `<section class="piece"><div class="piece-head">${tile(i)}<div><b>${esc(i.gear)}</b><span class="rank ${rankClass(i.rank)}">${esc(i.set)}</span></div>${face ? `<span title="${i.ownerId ? `In ${esc(face.displayName)}'s build` : `${wears} in the game, by your latest gear load`}">${portrait(face)}</span>` : ""}</div>
    <div class="piece-main" title="Main stat"><span>${pair(i.main).join("</span>")}</div><ul>${i.substats.map(line).join("")}</ul>
    <div class="piece-score"><span>Score</span>${scoreOf(i)}</div>
    <div class="piece-foot">${i.storage ? `<span class="badge in_storage" title="Move it to your inventory in game before you equip">In storage</span>` : ""}${(on ? !i.ownerId || on.heroId !== i.ownerId : loaded && !owner && !i.storage) ? `<span title="${old ? "In nobody's build. The hero wears it in the game until you equip something else there." : "In the game, by your latest gear load"}">${wears}</span>` : ""}${owner}</div></section>`;
}

// Keeps the place of a slot the planned build has nothing for, or only a piece the search left out. `gone`: a saved build's.
function noPieceCard(name, hero, gone) {
  const slot = hero.slots.find((s) => s.slot === name), why = slot && ["missing", "not_scanned"].includes(slot.status) ? slot.status : "empty";
  return `<section class="piece none"><div class="piece-head"><span class="tile none">${icon("gear", name.toLowerCase(), "")}</span><div><b>${name}</b><span>None</span></div></div>
    <div class="piece-foot">${gone ? `<span class="badge missing">Not in Fribbels or your gear any more</span>` : `<span title="${esc(BADGE_TIP[why])}">${BADGE[why]}</span>`}</div></section>`;
}

function renderBuild() {
  const { result: r, pick, form, busy } = state.opt, hero = selectedHero(), b = pickedBuild();
  document.querySelectorAll("[data-opt-pick]").forEach((row) => row.classList.toggle("on", row.dataset.optPick === pick));
  const now = r.current;
  const planned = pick === "now" || (!b.gone && !swapCount(b) && now && now.items.length === 6 && b.items.every((id) => now.items.includes(id)));
  const saved = starOf(b), fixed = b.savedGone && !b.key;
  const stats = !b.stats ? "" : OPT_COLUMNS.filter(([k]) => k === form.sort || OPT_STATS.some(([s]) => s === k)).map(([k, label, tip]) => { if (b.stats[k] == null) return ""; const d = now ? b.stats[k] - now.stats[k] : 0;
    return `<span class="stat" title="${esc(tip)}${now ? `. Planned now: ${optNum(now.stats[k])}` : ""}"><span class="k">${statName(label)}</span> <b>${optNum(b.stats[k])}</b>${optDiff(d)}</span>`; }).join("");
  $("optBuild").innerHTML = `<div class="opt-chosen"><h2>${pick === "now" ? "Planned now" : esc(b.label || `Build ${Number(pick) + 1}`)}</h2>
      <button type="button" id="optUse" class="primary" ${planned || busy || b.gone ? "disabled" : ""} title="${b.gone ? "Some of its gear isn't in your gear load any more, so it can't be equipped" : planned ? "This is the build the hero has planned already" : `Make this ${esc(hero.displayName)}'s planned build in the app. Nothing changes in the game until you press Equip, and nothing in Fribbels until you export.`}">${planned ? "Planned already" : "Use this build"}</button>
      ${b.items.length < 6 && !b.key || (state.opt.saved && pick === "now" && saved) ? "" : `<button type="button" id="optSave" class="${saved ? "on" : ""}" aria-pressed="${!!saved}" ${fixed ? "disabled" : ""} title="${fixed ? "Saved in Fribbels in a way this app can't change: remove it there" : saved ? `Saved as &quot;${esc(saved.name)}&quot;. Press to take it off the saved builds. The gear and the plan don't change.` : `Mark this build with a star, so you see it when a search finds it again. It doesn't reserve the gear${swapCount(b) ? ", and it's saved without the modifications" : ""}. Export to Fribbels saves it there too.`}">${saved ? "★ Saved" : "☆ Save"}</button>`}
      <div class="hero-stats">${stats}</div></div>
    <div class="pieces">${SLOT_NAMES.map((name) => { const id = b.items.find((i) => r.items[i].gear === name);
      return id ? pieceCard(r.items[id], (b.mods || {})[id], hero) : noPieceCard(name, hero, b.gone); }).join("")}</div>`;
}

// Saves the shown build, or takes it off the saved ones.
async function saveBuild() {
  const hero = selectedHero(), o = state.opt, r = o.result, b = pickedBuild(), busy = o.busy;
  if (b.savedGone && !confirm(`Remove "${b.label}"? Some of its gear is gone, so it can't be saved again.`)) return;
  const name = starOf(b) ? null : b.savedAs || b.name || hero.name; // pressed twice by mistake: the name it had
  $("optSave").disabled = true;
  try {
    const data = await call("/api/settings", { saveBuild: { heroId: hero.heroId, ...(b.savedGone ? { key: b.key } : { gear: buildGear(b, r.items) }), name } });
    hideMessage();
    setOverview(data);
    const at = r.saved.findIndex((s) => s.items.every((id) => b.items.includes(id))); // looked up again: it can be pressed twice
    if (name !== null) { if (at < 0) r.saved.push({ ...b, name }); } else if (at >= 0) b.savedAs = r.saved.splice(at, 1)[0].name;
    if (o.saved) {
      if (state.opt !== o) return;
      if (b.starred === undefined || b.savedGone) return loadSaved(hero, stored("optimize:" + hero.heroId, null)); // one more or one less in the list
      b.starred = name !== null; // it stays in the list, to save it again
      return renderBuilds();
    }
    if (busy || state.opt !== o) searchAgain(hero); else renderBuilds(); // a search under way may not know this change
  } catch (err) { showMessage(err.message); if (state.opt === o) renderBuilds(); }
  if ($("optSave")) $("optSave").focus({ preventScroll: true });
}

async function useBuild() {
  const hero = selectedHero(), { result: r } = state.opt, b = pickedBuild();
  const losers = [...new Set(b.items.map((id) => r.items[id].ownerId).filter((id) => id && id !== hero.heroId))].map((id) => esc(heroLabel(id)));
  try {
    const data = await call("/api/settings", { keep: { heroId: hero.heroId, gear: buildGear(b, r.items), mods: buildMods(b, Object.values(r.items)) } });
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
    await state.saving; // a rank or setup changed just now counts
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
  sortBy(r.form, sort);
  store("optimize:" + heroId, r.form);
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
    const missing = data.heroes.filter((h) => ids.has(h.heroId) && h.owned && h.toEquip && !data.toChange.includes(h.key)).map((h) => esc(h.displayName));
    showNotice(`${fresh} new build${fresh === 1 ? "" : "s"} planned, and their heroes are ticked here.${found.some(swapCount) ? " Some count on substat modifications, marked <b>Modify</b> on the hero's page: do those in game and load your gear again before you equip." : ""}${exportTip(" <b>Export to Fribbels</b> saves the builds there.")}${missing.length
      ? ` Not in this list, because the hero or the gear isn't within reach (not in your gear load, not linked, or in storage): ${missing.join(", ")}.` : ""}`);
  } catch (err) { showMessage(err.message); }
}

function optChange(el) {
  const focus = changeForm(state.opt.form, el);
  if (!focus) return;
  const list = el.closest("[popover]");
  renderFilterForm();
  if (list) { // it stays open, and closing it goes back to its button
    document.querySelector(`[popovertarget="${list.id}"]`).focus({ preventScroll: true });
    $(list.id).showPopover();
  }
  document.querySelector(focus).focus({ preventScroll: !!list });
}
function optClick(t) {
  if (t.id === "optUse") return useBuild();
  if (t.id === "optSave") return saveBuild();
  if (t.id === "optColumns") return renderColumnPicker(); // the button itself opens it
  if (t.id === "optColsAll") { store("optHidden:" + state.opt.heroId, []); renderColumnPicker(); return renderBuilds(); }
  if (t.id === "optFold") {
    store("optFolded", !stored("optFolded", false));
    renderFilterForm();
    return $("optFold").focus();
  }
  if (t.id === "optSetupReset") return saveSetup($("rankPanel").setup, { reset: true });
  if (t.id === "optReset") {
    localStorage.removeItem("e7ge:optimize:" + selectedHero().heroId);
    return searchBuilds(selectedHero(), null);
  }
  if (t.dataset.optDel) { removeFilter(state.opt.form, t); return renderFilterForm(); }
  if (t.dataset.optSort) { sortBy(state.opt.form, t.dataset.optSort); if (state.opt.saved) { sortSaved(state.opt); return renderBuilds(); } return searchBuilds(selectedHero(), state.opt.form); }
  state.opt.pick = t.dataset.optPick;
  t.querySelector("button").focus({ preventScroll: true }); // for the arrow keys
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
    const swap = sameHero(source, h) && source.unitId && h.assigned > 0;
    if (swap) tags.push(`<span class="tag" title="Both are ${esc(h.name)}: each gets the other one's build">swaps builds</span>`);
    else if (!h.heroId && !sameHero(source, h)) tags.push(`<span class="tag new" title="Fribbels doesn't have this hero yet; the export adds it">new in Fribbels</span>`);
    else if (h.createdHere) tags.push(`<span class="tag new">added here</span>`);
    if (h.assigned > 0 && !swap) tags.push(`<span class="tag build" title="This hero's own build is taken off the plan">replaces build</span>`);
    if (h.notScanned) tags.push(`<span class="tag">not in scan</span>`);
    return `<button type="button" class="pick hero-card ${elClass(h)}" data-target="${esc(h.key)}" title="Give ${esc(source.displayName)}'s build to ${esc(h.displayName)}${swap ? " and the other way round" : h.assigned > 0 ? ` (replaces ${esc(h.displayName)}'s own build)` : ""}">${face(h)}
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
  loadGameHeroes();
}
function rerenderMoveKeepingFocus() {
  const active = document.activeElement && document.activeElement.id;
  const pos = active && document.activeElement.selectionStart;
  renderMove();
  if (active && $(active)) { $(active).focus(); if (pos !== undefined && pos !== null) $(active).setSelectionRange(pos, pos); }
}
// Another copy of the same hero in game: Fribbels' builds of it are all named alike, so only which copy each one
// belongs to changes. Two copies that both have a build swap them.
const sameHero = (source, target) => !!(state.overview.scan && target.unitId && target.name === source.name);
async function linkCopy(source, target) {
  try {
    const data = await call("/api/settings", { link: { unitId: target.unitId, heroId: source.heroId, previousHeroId: target.heroId, previousUnitId: source.unitId } });
    hideMessage();
    // First the data: a source that wasn't in the scan has another key now, and setOverview then rewrites the address.
    setOverview(data);
    location.replace("#/hero/" + encodeURIComponent(target.key));
  } catch (err) { showMessage(err.message); }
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
    <div><p title="The page only equips heroes, finds builds and refreshes the shop; the rest of the app stays on this PC. The PC must be on, awake and unlocked, with this app open.">Equip your heroes, find a build and refresh the Secret Shop from your phone, wherever you are. Needs the free <a href="https://tailscale.com/download" target="_blank" rel="noopener">Tailscale</a> app on this PC and your phone, signed in with the same account.</p>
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
  else if (e.target.id === "optHero") openHeroPick(true);
  else if (e.target.matches(".drop-find")) findTicks(e.target);
  else if (e.target.id === "widthInput") {
    const w = parseInt(e.target.value, 10);
    if (w >= 1 && w <= 20) { state.width = w; store("width", w); }
  } else if (e.target.id === "pickSearch") { state.pick.search = e.target.value; rerenderMoveKeepingFocus(); }
  else if (e.target.id === "newHeroSearch") { state.pick.newSearch = e.target.value; rerenderMoveKeepingFocus(); }
});
$("detail").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (e.target.id === "optSetup") return; // saved as it changes
  if (e.target.id === "optForm") return searchBuilds(selectedHero(), state.opt.form);
  if (e.target.id === "gameScreenForm") return saveGameSize(e.target.width.value, e.target.height.value);
  const path = e.target.path && e.target.path.value.trim();
  if (e.target.id === "gameExeForm") {
    try { setOverview(await call("/api/game/path", { path })); showNotice(path ? "Game location saved." : "The game will be found in Steam."); } catch (err) { showMessage(err.message); }
    return;
  }
  if (path && e.target.id === "packPathForm") return installPack(() => call("/api/chibi/install", { path }));
});
$("detail").addEventListener("click", (e) => { // kept open through redraws; toggle comes too late when one follows at once
  const box = e.target.closest("summary") && e.target.closest("details[data-open]");
  if (box) { if (box.open) state.open.delete(box.dataset.open); else state.open.add(box.dataset.open); }
});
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
  if (e.target.matches(".drop-find")) return; // only what it leaves in the list
  if (e.target.closest("#optForm")) return optChange(e.target);
  if (e.target.dataset.optCol) return hideColumn(e.target.dataset.optCol, !e.target.checked);
  if (e.target.dataset.rankCol) {
    const k = e.target.dataset.rankCol;
    store("rankCols", state.rankCols = [...state.rankCols.filter((c) => c !== k), ...(e.target.checked ? [k] : [])]);
    return renderRanks();
  }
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
    const hero = state.overview.heroes.find((h) => h.key === e.target.value), name = e.target.value.startsWith("new:") && e.target.value.slice(4), back = e.target.value.startsWith("back:") && e.target.value.slice(5);
    e.target.disabled = true;
    await load("/api/settings", { addHero: back ? { heroId: back } : name ? { name } : hero ? { unitId: hero.unitId } : { all: true } });
    if ($("rankAdd")) $("rankAdd").shown = null; // the list is off: draw it again, also when it failed
    const added = rankHeroes().find((h) => hero ? h.key === hero.key : back ? h.heroId === back : h.name === name);
    return added ? pickRank(added.key) : render();
  }
  if (e.target.dataset && e.target.dataset.rank) {
    const rank = parseInt(e.target.value, 10);
    e.target.defaultValue = e.target.value; // done typing
    $("rankList").shown = null; // the number typed may not be the one it gets
    await new Promise((done) => setTimeout(done)); // Tab moves the focus after this: then the redraw takes it along
    const all = rankHeroes(), moved = all.find((h) => h.heroId === e.target.dataset.rank);
    return rank > 0 && moved ? moveRank(moved, all.filter((h) => h !== moved)[rank - 1]) : render();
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
    // Not the selected hero: with Back the field goes away after the page has moved on to another one.
    const named = state.overview.heroes.find((h) => h.key === state.renaming);
    if (named) await load("/api/settings", { nickname: { unitId: named.unitId, name: e.target.value } });
  }
});
$("detail").addEventListener("click", (e) => {
  if (e.target.id === "optHero" && !$("optHeroes").matches(":popover-open")) { openHeroPick(); return setTimeout(() => e.target.select()); } // later: a click on selected text puts the cursor there
  if (e.target.closest("[data-hero-pick]")) return pickHero(e.target.closest("[data-hero-pick]"));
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
      : t.id === "shopCheck" ? startShop({ check: true })
      : t.id === "shopResume" ? resumeShop()
      : resumeFleet());
  }
  const rankGo = e.target.closest("button[data-rank-go]");
  if (rankGo) return go("#/optimize/" + encodeURIComponent(rankGo.dataset.rankGo));
  if (e.target.id === "rankUndo") return setRank({ reset: true });
  if (e.target.id === "rankColumns") return renderRankColumns(); // the button itself opens it
  if (e.target.dataset.removeHero) return removeHero(state.overview.heroes.find((h) => h.key === e.target.dataset.removeHero));
  const rankRow = e.target.closest("tr[data-rank-hero]");
  if (rankRow && !e.target.matches("input")) return e.detail === 2 ? go("#/optimize/" + encodeURIComponent(rankRow.dataset.rankHero)) : pickRank(rankRow.dataset.rankHero);
  const rankSort = e.target.closest("button[data-rank-sort]");
  if (rankSort) {
    const by = rankSort.dataset.rankSort;
    state.rankSort = { by, up: by === "rank" || (by === state.rankSort.by && !state.rankSort.up) };
    return renderRanks();
  }
  const opt = e.target.closest("#optUse, #optSave, #optFold, #optColumns, #optColsAll, #optSetupReset, #optReset, [data-opt-del], [data-opt-sort], [data-opt-pick]");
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
  if (add) { add.disabled = true; return load("/api/settings", { addHero: add.dataset.addHero ? { unitId: add.dataset.addHero } : { all: true } }).then(() => { if ($("optOutside")) $("optOutside").shown = null; render(); }); } // the button is off: draw it again, also when it failed
  const keepBtn = e.target.closest("button[data-keep], button[data-keep-all]");
  if (keepBtn) return keepWorn(keepBtn.dataset.keep ? [keepBtn.dataset.keep] : null);
  const unmod = e.target.closest("button[data-unmod]");
  if (unmod) return load("/api/settings", { undoMod: { ingameId: unmod.dataset.unmod } });
  const unkeep = e.target.closest("button[data-unkeep]");
  if (unkeep) {
    const hero = selectedHero();
    return load("/api/settings", { undoKeep: { heroId: hero.heroId, slot: unkeep.dataset.unkeep || null } });
  }
  if (e.target.closest("[data-rename]")) {
    state.renaming = state.selected;
    renderDetail();
    return $("nicknameInput").select();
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
    const source = state.overview.heroes.find((h) => h.key === state.route.key);
    if (sameHero(source, target)) return linkCopy(source, target);
    return moveTo(target.heroId ? { toHeroId: target.heroId } : { toUnitId: target.unitId });
  }
  const n = e.target.closest("button[data-new]");
  if (n) return moveTo({ toNewHeroName: n.dataset.new });
});
$("detail").addEventListener("mousedown", (e) => { if (e.target.closest("#optHeroes")) e.preventDefault(); }); // the field keeps the focus
$("detail").addEventListener("focusout", (e) => {
  if (e.target.id === "optHero" && e.target.isConnected) return closeHeroPick();
  if (e.target.id === "nicknameInput" && state.renaming) { state.renaming = null; setTimeout(render); }
});
$("detail").addEventListener("keydown", (e) => {
  if (e.target.id === "optHero") return heroPickKey(e);
  if (e.target.matches(".drop-find") && e.key === "Enter") { e.preventDefault(); return tickFound(e.target); } // not the form's Search
  const build = e.target.closest("[data-opt-pick]");
  if (build && /^Arrow(Up|Down)$/.test(e.key)) { // through the builds found, the planned one first
    const rows = [...document.querySelectorAll("[data-opt-pick]")], to = rows[rows.indexOf(build) + (e.key === "ArrowDown" ? 1 : -1)];
    e.preventDefault();
    if (to) { to.querySelector("button").focus(); optClick(to); }
    return;
  }
  if (e.target.id === "nicknameInput" && (e.key === "Enter" || e.key === "Escape")) {
    if (e.key === "Escape") e.target.value = e.target.defaultValue; // as it was: nothing to save
    e.target.blur();
  }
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
  clearTimeout(tip.timer); // also when nothing shows yet: the mouse left before it could
  if (a === tip.anchor) return;
  if (!a) return hideTip();
  tipText(a);
  const showing = tip.el && tip.el.classList.contains("show");
  tip.timer = setTimeout(() => showTip(a), showing ? 0 : 350);
});
document.addEventListener("mousemove", (e) => { tip.x = e.clientX; tip.y = e.clientY; }, { passive: true });
document.addEventListener("focusin", (e) => { const a = tipAnchor(e.target); if (a && e.target.matches(":focus-visible")) setTimeout(() => { if (document.activeElement === e.target) showTip(a); }); }); // later: a list may be opening or closing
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
  const typing = document.activeElement === typeField || document.activeElement && document.activeElement.closest("#detail") && document.activeElement.matches("input, select");
  if (!document.hidden && state.overview && !$("fribbelsDialog").open && !typing) {
    if (state.enhance && state.enhance.error) state.enhance = null; // try again
    load();
  }
}, 5000);
