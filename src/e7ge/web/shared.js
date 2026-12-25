"use strict";
// What the app window (app.js) and the phone page (remote.html) both use: the gear optimizer's filters and
// builds. The page brings `statName(label)` and `heroLabel(heroId)`.
// Everything here can be read from outside the PC (remote.py), so nothing personal goes in.
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}
function icon(kind, key, title, cls = "icon") {
  if (!key) return "";
  return `<img class="${cls}" src="/icons/${kind}/${encodeURIComponent(key)}.png" alt="" title="${esc(title || "")}" loading="lazy" onerror="this.style.visibility='hidden'">`;
}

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

// ---- the gear optimizer (optimizer.py) ----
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
function setIcons(items) { // full sets only, like the game counts them
  const count = {};
  for (const i of items) if (i.setKey) (count[i.set] = count[i.set] || { n: 0, key: i.setKey }).n++;
  return Object.entries(count).flatMap(([name, c]) => Array(Math.floor(c.n / (SETS_4.includes(name) ? 4 : 2))).fill(icon("set", c.key, name + " set"))).join("");
}
const optDiff = (d) => d ? ` <span class="${d > 0 ? "up" : "down"}">${d > 0 ? "+" : "−"}${optNum(Math.abs(d))}</span>` : "";
const optNum = (v) => Number(v).toLocaleString("en-US");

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

// The filters of a search (optimizer.py: Request) as a form; `changeForm` and `removeFilter` keep `f` up to date.
function filterForm(f, hero) {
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
  return `<div class="opt-grid">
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
    <table class="opt-limits"><thead><tr><th></th><th>Min</th><th>Max</th></tr></thead><tbody>${OPT_RATINGS.filter(optFits(hero)).map((s) => `<tr>${limit(s)}</tr>`).join("")}</tbody></table>
  </div>`;
}

// The form's lists by path: "sets.0", "mains.Ring", "exclude_sets".
function filterList(f, path) {
  const [key, sub] = path.split(".");
  return sub === undefined ? f[key] : (f[key][sub] = f[key][sub] || []);
}
// A field of the form changed. Returns the field to focus once the form is drawn again, or nothing when it can stay.
function changeForm(f, el) {
  if (el.dataset.optCheck) f[el.dataset.optCheck] = el.checked;
  else if (el.dataset.optAdd) {
    if (el.dataset.optAdd === "forced") f.forced[el.value] = null; else filterList(f, el.dataset.optAdd).push(el.value);
    return `[data-opt-add="${el.dataset.optAdd}"]`;
  } else if (el.dataset.optText) f[el.dataset.optText] = el.value;
  else {
    const [key, sub, at] = el.dataset.optNum.split("."), v = el.value === "" ? null : Number(el.value);
    if (at !== undefined) (f[key][sub] = f[key][sub] || [null, null])[at] = v;
    else if (sub) f[key][sub] = v;
    else f[key] = v;
    if (key === "mods") return `[data-opt-num="mods"]`; // shows or hides the rows below it
  }
}
// A chip pressed: that value goes.
function removeFilter(f, chip) {
  const { optDel: path, value } = chip.dataset;
  if (path === "min_enhance") f.min_enhance = 0;
  else if (path === "forced") delete f.forced[value];
  else { const list = filterList(f, path); list.splice(list.indexOf(value), 1); }
}

const swapCount = (b) => Object.keys(b.mods || {}).length;
// The chosen build's modifications by in-game item ID, for the plan (server.py: _plan_swaps). `items`: with their ID.
const buildMods = (b, items) => Object.fromEntries(items.filter((i) => b.mods && b.mods[i.id]).map((i) => [i.ingameId, b.mods[i.id]]));
const buildGear = (b, items) => Object.fromEntries(b.items.map((id) => { const i = items[id]; return [i.gear, i.ingameId]; }));
