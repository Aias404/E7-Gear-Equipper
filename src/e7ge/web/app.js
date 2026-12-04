"use strict";

const state = {
  overview: null,
  selectedId: localStorage.getItem("e7ge:selected"),
  width: parseInt(localStorage.getItem("e7ge:width") || "5", 10) || 5,
  search: "",
  onlyTodo: localStorage.getItem("e7ge:onlyTodo") !== "false",
};

const TODO = new Set(["on_other_hero", "in_inventory", "in_storage", "not_scanned"]);
const BADGE = {
  equipped: "Already equipped",
  on_other_hero: "On another hero",
  in_inventory: "In inventory",
  in_storage: "In storage",
  not_scanned: "Not scanned",
  empty: "Nothing assigned",
};

const $ = (id) => document.getElementById(id);

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[c]);
}

function doneKey(hero, slot) {
  return `e7ge:done:${hero.id}:${slot.slot}:${slot.item ? slot.item.id : ""}`;
}
function isDone(hero, slot) { return localStorage.getItem(doneKey(hero, slot)) === "1"; }
function setDone(hero, slot, value) {
  if (value) localStorage.setItem(doneKey(hero, slot), "1");
  else localStorage.removeItem(doneKey(hero, slot));
}
function remaining(hero) {
  return hero.slots.filter((s) => TODO.has(s.status) && !isDone(hero, s)).length;
}

function showMessage(html, withPathForm) {
  const box = $("message");
  box.innerHTML = html;
  if (withPathForm) {
    box.appendChild($("savePathForm").content.cloneNode(true));
    box.querySelector("form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const path = e.target.path.value.trim();
      if (path) await load("/api/save-path", { method: "POST", body: JSON.stringify({ path }), headers: { "Content-Type": "application/json" } });
    });
  }
  box.hidden = false;
}
function hideMessage() { $("message").hidden = true; }

async function load(url = "/api/overview", options = undefined) {
  try {
    const res = await fetch(url, options);
    const data = await res.json();
    if (!res.ok) {
      if (data.savePath) $("savePath").textContent = data.savePath;
      showMessage(`<b>${esc(data.error || "Could not load the save file.")}</b><br>Type the path to your <code>autosave.json</code> (or an exported save), or use <b>Open save…</b>.`, true);
      return;
    }
    hideMessage();
    state.overview = data;
    $("savePath").textContent = data.savePath || "–";
    $("savePath").title = data.savePath || "";
    if (!data.heroes.some((h) => h.id === state.selectedId)) {
      const first = data.heroes.find((h) => remaining(h) > 0) || data.heroes[0];
      state.selectedId = first ? first.id : null;
    }
    render();
  } catch (err) {
    showMessage(`<b>Could not reach the app.</b> Is <code>python -m e7ge</code> still running? (${esc(err.message)})`, false);
  }
}

function render() {
  renderList();
  renderDetail();
}

function renderList() {
  const ov = state.overview;
  if (!ov) return;
  const q = state.search.toLowerCase();
  const heroes = ov.heroes
    .filter((h) => !q || h.name.toLowerCase().includes(q))
    .filter((h) => !state.onlyTodo || remaining(h) > 0 || h.id === state.selectedId)
    .sort((a, b) => (remaining(b) > 0) - (remaining(a) > 0) || a.name.localeCompare(b.name));

  const todoHeroes = ov.heroes.filter((h) => remaining(h) > 0).length;
  const todoItems = ov.heroes.reduce((n, h) => n + remaining(h), 0);
  $("summary").textContent = `${todoHeroes} heroes · ${todoItems} items to equip · ${ov.scannedItemCount}/${ov.itemCount} items scanned`;

  $("heroList").innerHTML = heroes.map((h) => {
    const left = remaining(h);
    const pill = left > 0 ? `<span class="pill todo">${left} to equip</span>`
      : h.assigned > 0 ? `<span class="pill done">done</span>` : `<span class="pill none">no gear</span>`;
    return `<li data-id="${esc(h.id)}" class="${h.id === state.selectedId ? "active" : ""}">
      <span class="name">${esc(h.name)}</span>${pill}</li>`;
  }).join("") || `<li class="none">No heroes match.</li>`;
}

function statLine(hero) {
  const s = hero.stats || {};
  const parts = [["Atk", s.atk], ["HP", s.hp], ["Def", s.def], ["Spd", s.spd], ["CC", s.cr, "%"], ["CD", s.cd, "%"], ["Eff", s.eff, "%"], ["Res", s.res, "%"]];
  return parts.filter(([, v]) => v !== null && v !== undefined)
    .map(([k, v, u]) => `<span>${k} <b>${esc(v)}${u || ""}</b></span>`).join("");
}

function miniGrid(index, width) {
  const row = Math.floor(index / width);
  if (row > 11 || width > 12) return "";
  let cells = "";
  for (let i = 0; i < (row + 1) * width; i++) cells += `<span class="${i === index ? "hit" : ""}"></span>`;
  return `<div class="mini-grid" style="grid-template-columns: repeat(${width}, 10px)" aria-hidden="true">${cells}</div>`;
}

function findBox(hero, slot) {
  const item = slot.item;
  const loc = slot.location;
  if (slot.status === "equipped") {
    return `<div class="find"><div class="note">${esc(hero.name)} already wears this in game. Nothing to do.</div></div>`;
  }
  if (slot.status === "in_storage") {
    return `<div class="find"><div class="find-title">How to find it</div>
      <div>It's in <b>storage</b>. Move it to your inventory first, then re-import your gear to get its position.</div></div>`;
  }
  if (slot.status === "not_scanned" || !loc) {
    return `<div class="find"><div class="find-title">How to find it</div>
      <div>This item has no in-game ID, so its position is unknown. Re-import your gear with the optimizer's auto importer.</div></div>`;
  }
  const row = Math.floor(loc.index / state.width) + 1;
  const col = (loc.index % state.width) + 1;
  const owner = slot.status === "on_other_hero"
    ? `<div class="note">Currently worn by <b>${esc(slot.currentOwner)}</b>. Equipping it takes it off them.</div>` : "";
  return `<div class="find"><div class="find-title">How to find it</div>
    <div>Open <b>${esc(hero.name)}</b> → <b>${esc(slot.slot)}</b>, then sort the list by</div>
    <div class="big"><b>${esc(loc.sortByLabel)}</b> → row <b>${row}</b>, column <b>${col}</b></div>
    ${miniGrid(loc.index, state.width)}
    ${owner}
    <div class="note">Position ${loc.index + 1} of ${loc.total} ${esc(slot.slot.toLowerCase())}s, as of your last import.</div></div>`;
}

function slotCard(hero, slot) {
  const item = slot.item;
  if (!item) {
    return `<section class="slot"><div class="slot-head"><span class="slot-name">${esc(slot.slot)}</span>
      <span class="badge empty">${BADGE.empty}</span></div></section>`;
  }
  const todo = TODO.has(slot.status);
  const done = todo && isDone(hero, slot);
  const sortBy = slot.location && TODO.has(slot.status) ? slot.location.sortBy : null;
  const subs = item.substats.map((s) =>
    `<li class="${s.type === sortBy ? "sort-stat" : ""}">${esc(s.text)}</li>`).join("");
  return `<section class="slot ${done ? "done" : ""}">
    <div class="slot-head"><span class="slot-name">${esc(slot.slot)}</span>
      <span class="badge ${esc(slot.status)}">${BADGE[slot.status] || esc(slot.status)}</span></div>
    <div class="item-title">${esc(item.set)} · ${esc(item.rank || "")} <span class="enh">+${esc(item.enhance)}</span>${item.locked ? " 🔒" : ""}</div>
    <div class="item-main">${esc(item.main)}</div>
    <ul class="subs">${subs}</ul>
    ${findBox(hero, slot)}
    ${todo ? `<label class="done-toggle"><input type="checkbox" data-slot="${esc(slot.slot)}" ${done ? "checked" : ""}> Done in game</label>` : ""}
  </section>`;
}

function renderDetail() {
  const ov = state.overview;
  const hero = ov && ov.heroes.find((h) => h.id === state.selectedId);
  if (!hero) return;
  const todo = hero.slots.filter((s) => TODO.has(s.status));
  const left = remaining(hero);
  const meta = [hero.stars ? `${hero.stars}★` : "", hero.attribute, hero.role].filter(Boolean).map(esc).join(" · ");
  $("detail").innerHTML = `
    <div class="hero-head"><h1>${esc(hero.name)}</h1><span class="hero-meta">${meta}</span></div>
    <div class="hero-stats">${statLine(hero)}</div>
    <div class="progress">${todo.length === 0 ? "Everything the optimizer assigned is already on this hero."
      : `${todo.length - left} of ${todo.length} items equipped`}</div>
    <div class="slots">${hero.slots.map((s) => slotCard(hero, s)).join("")}</div>`;
}

$("heroList").addEventListener("click", (e) => {
  const li = e.target.closest("li[data-id]");
  if (!li) return;
  state.selectedId = li.dataset.id;
  localStorage.setItem("e7ge:selected", state.selectedId);
  render();
});
$("detail").addEventListener("change", (e) => {
  const box = e.target.closest("input[data-slot]");
  if (!box) return;
  const hero = state.overview.heroes.find((h) => h.id === state.selectedId);
  const slot = hero.slots.find((s) => s.slot === box.dataset.slot);
  setDone(hero, slot, box.checked);
  render();
});
$("search").addEventListener("input", (e) => { state.search = e.target.value; renderList(); });
$("onlyTodo").checked = state.onlyTodo;
$("onlyTodo").addEventListener("change", (e) => {
  state.onlyTodo = e.target.checked;
  localStorage.setItem("e7ge:onlyTodo", String(state.onlyTodo));
  renderList();
});
$("widthInput").value = state.width;
$("widthInput").addEventListener("input", (e) => {
  const w = parseInt(e.target.value, 10);
  if (w >= 1 && w <= 20) {
    state.width = w;
    localStorage.setItem("e7ge:width", String(w));
    renderDetail();
  }
});
$("reloadBtn").addEventListener("click", () => load());
$("fileInput").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  await load("/api/upload", { method: "POST", body: await file.text(), headers: { "Content-Type": "application/json", "X-File-Name": file.name } });
  e.target.value = "";
});

load();
// Pick up new optimizer saves automatically (the server only re-reads the file when it changed).
setInterval(() => { if (!document.hidden && state.overview) load(); }, 5000);
