# E7 Gear Equipper

A Windows app for **Epic Seven** (Steam client) that puts the gear planned for your heroes, here or in [Fribbels' Epic 7 Optimizer](https://github.com/fribbels/Fribbels-Epic-7-Optimizer), onto them, so you don't have to move every piece by hand. It does one hero or a whole list of heroes, or guides you while you click yourself.

> **Warning:** automating the game breaks Epic Seven's terms of service and can get your account banned. Only **Equip**, **↩ Undo** and **Equip several heroes** click in the game. Everything else only reads.

![A hero's page: its stats with the planned gear on, the six pieces, and the Equip button](docs/images/hero-page.png)

In the app itself you also see the game's own pictures: your heroes on cards, and the chosen hero moving next to its gear. They belong to the game, so the pictures here leave them out.

## What you need

- Windows 11, with Epic Seven from Steam, in English, in a window.
- If you like, [Fribbels' Epic 7 Optimizer](https://github.com/fribbels/Fribbels-Epic-7-Optimizer) for the builds. The app can also find and keep them itself.
- [Npcap](https://npcap.com/#download), the same driver Fribbels' auto importer uses.

The first time the app reads the game screen, it downloads a small text recognition model (about 21 MB).

## How to use it

1. **Start the app.** Download `E7GearEquipper.exe` from the [latest release](https://github.com/Aias404/E7-Gear-Equipper/releases/latest) and double-click it. Nothing to install. If Windows warns about it: **More info → Run anyway**.
2. **Load your gear.** Keep the app open and start Epic Seven. Once you reach the lobby, the app reads all your gear and heroes by itself.
3. **Make your builds.** Find a hero a build on the **Optimizer** tab. Or make builds in Fribbels and click **Equip** on them there; the app picks up Fribbels' save within a few seconds.
4. **Pick a hero** in the app. Its page shows the stats it has with the planned gear on and what that changes from the gear it wears now, next to the six pieces. Click a piece for its substats and where to find it in the game; a hero's picture on a piece means that hero wears it now. Heroes with work to do show a **gold number**: how many pieces are still to equip. The six small squares are the gear slots: green is on, gold is still to equip, an orange ring can't be equipped yet (in storage or not in your gear).
5. **Equip.** Have the game open on any screen (the lobby, the hero list or a Manage Equipment screen). In the app, press **Equip** and let go of the mouse. The app finds the hero with the game's Search, picks each planned piece, checks its stats, presses **Change** and says *Finished: 6 of 6*. (**Guide me** still needs the hero's Manage Equipment screen open.)

**To stop**, press **F12** or move the mouse. **▶ Resume** goes on from where it stopped. **↩ Undo** puts back what the hero wore before.

Not sure what a button does? Hover over it: every button has a short description.

A substat in teal with a ⟳ mark was changed in game with a Modification. Each item can have only one.

### Many heroes at once

The **Equip several** tab lists every hero with gear to put on. Untick the ones to leave alone, open the game on the lobby, the hero screen or a Manage Equipment screen, and press **Start**. The app finds each hero with the game's Search, equips it and goes on to the next.

![The Equip several heroes page](docs/images/several-heroes.png)

### Other buttons

- **Guide me** (hero page): shows one step at a time while you click yourself. Never clicks.
- **Normal mouse / Animated** (hero page, several heroes page, Settings): how the app's clicks look during a run. *Normal mouse* moves your arrow. *Animated* hides the arrow while the app has the mouse and a little figure walks to each spot and clicks instead: a black stickman, or the hero of an animation pack you installed. Takes effect right away, also in a run that is going. With *Animated* on, **Settings → Mouse during runs** also sets the figure's size, its speed and how long a trip must be before it dashes instead of walking.
- **Reload gear** (Sync tab): restarts the game to load your gear again after farming, enhancing or selling. Equips done with this app are saved without a reload.
- **Gear** tab: all your gear on cards, with filters (slot, set, main stat, level, worn or not, a least value per substat) and sorting by score, level or a stat. Click a piece to correct its values: useful for brand-new gear the app can't read completely, which **Needs a look** lists. It only changes what the app knows, not your gear in the game, and your correction stays until a gear load shows the piece changed there.
- **Upgrade gear** tab, **Reforge**: every hero's level 85 gear at +15 that isn't reforged yet, highest-ranked hero first, with each piece's score now and after the reforge.
- **Upgrade gear** tab, **Enhance**: which of your gear below +15 is worth enhancing, by the chances the game's makers publish. **Goal at +15** is the score a piece should reach, counting only the stats its kind of hero uses (green). A higher goal gives stricter advice: **Enhance**, **Try** or **Stop**. **Go on with** says when to give up halfway: with *+6: 1, +9: 2*, at least one of the new rolls must have gone into a green stat by +6, and two by +9. Load your gear again to see new drops and upgrades here.
- The small number next to a piece's main stat is its Equipment Score, the same number the game shows.
- **Optimizer** tab, **Rank and setup**: all your heroes in rank order, like Fribbels' Heroes tab. Drag a hero to another place or type another number to change its rank: a higher hero gets its gear first. Hold a dragged hero near the top or bottom of the list, or past it, and the list scrolls. Click a stat (Atk, Spd, …) to sort by it, highest first, and again for lowest first; click **Rank** to go back to the rank order, where you can drag. **Columns** chooses what the table shows, also the numbers **Find a build** works out, like EHP and MaxCrit; the app remembers your choice. Double-click a hero to go to its **Find a build** page. **+ Add a hero…** has every hero in the game, also ones you don't own yet, and the **✕** at the end of a row (or **Remove hero** under the setup) takes one you don't want to gear any more off the list, see below. Long lists, like **+ Add a hero…** and the artifacts, have a field on top: type part of a name and press Enter. Click a hero once to set its artifact with its level, imprint, exclusive equipment and extra stats. They start as what you filled in in Fribbels and count in every number, so make them match the game. Changes are saved as you make them, **Back to Fribbels' setup** and **Back to Fribbels' order** drop them, and the **Optimize** button under the setup goes to its search.
- **Optimizer** tab, **Find a build**: searches all your gear for the best builds for one hero, like Fribbels' Optimizer tab. Click the hero's name at the top for a list of your heroes, or type part of another hero's name or its rank and press Enter. **Optimize** on a hero's page brings you here too. The **Settings** on the left start as your last search for that hero in Fribbels: sets, main stats, minimum and maximum stats, and priorities (**Reset** goes back to that search). For sets and main stats, click a line and tick what you want (or type part of its name and press Enter); more than one tick means any of them is fine. Press **Settings** to fold them away, for more room for the builds. **Priority** has a slider per stat (-1 to 3, in steps of 0.1): it ranks the gear, and **Search the top %** sets how much of it is searched. The priorities also make the build score (**BS**), see below. Click a column (Speed, Effective HP, …) to find the best builds by it. The app remembers what you sorted by before, like Fribbels: click Eff and then Spd, and builds with the same speed are sorted by effectiveness. Green numbers are above the average of the builds in the list, red ones below it. **Columns** above the table hides the stats you don't need for this hero. Click a row, or go up and down with the arrow keys, to see all six pieces at once, whose build each piece is in, which hero wears it in the game now, and what changes. *Free, still on* a hero means the piece is in nobody's build any more: that hero wears it until you equip something else there. Then press **Use this build** and **Equip**. **S1**, **S2** and **S3** are the damage of one critical hit of that skill on a target with 1,500 defense, without buffs or element, and **CP** is the combat power from the stats alone, so a bit lower than the game shows. Under **Substats** you can ask that every piece has certain substats, for example at least 6 Speed. Gear planned for other heroes only comes from heroes ranked lower, unless you untick that. Above the table stand the numbers you know from Fribbels: per slot how many of your pieces were searched, and the permutations they make. The app skips the ones that can't win, so it's fast and still finds the best. A search stops after 10 seconds, says so and shows the best builds found so far. **Export to Fribbels** saves the build there.
  - **Build score** (the **BS** column): how much of the build's gear is of use to this hero, by the priorities. It adds up the Equipment Score of the six pieces, main stats included. The stat with the strongest priority (above or below 0) counts in full, one with half that priority for half, one at 0 not at all, and one below 0 is taken off. With Speed at 2, Atk at 1 and Res at -1, speed counts in full, attack for half, and half of the resistance is taken off. Set bonuses, artifact and imprint don't count. Use it to compare builds of one hero: a hero with more useful stats easily scores higher than another. Click **BS** to find the builds with the best score. **Rank and setup** has it under **Columns** too, by the priorities of each hero's last search and always with the gear counted as reforged.
  - **Add to plan**: a hero that Fribbels doesn't have (or any hero, without Fribbels) first joins the plan, with the gear it wears now and the lowest rank. Gear worn by heroes outside the plan counts as free, so without Fribbels start by adding all that wear six pieces: pick them from **+ Add a hero…** under **Rank and setup**. The same list has every other hero in the game, so you can plan a build for one you don't own yet; once you do, the next gear load finds it by its name. Heroes you don't own stay on the **Optimizer** tab: they aren't in the list on the **Heroes** tab or under **Equip several**.
  - **Remove hero**: takes any hero off, also one from Fribbels. Its planned gear becomes free for the others, and what you set for it in the app (chosen gear, setup, saved builds) is forgotten. It leaves the list on the **Heroes** tab too (search its name to still find it). **+ Add a hero…** brings it back: under *Removed here* stand the heroes from Fribbels, with the build they have there (check its rank: a rank you gave it here may be gone). The next **Export to Fribbels** leaves removed heroes out there too; after you load that file, their builds are gone from Fribbels.
  - **Modify**: lets the search count on substat modifications: say on how many pieces at most, how good a value the gem gives, which substats may go (rolled how often) and what they may become. You decide what goes: **Throw away** lists the only substats that may make way for another one, and **Keep** the ones that never do; without a choice any substat may go. The search can also roll a substat again for a higher value of the same stat. Each piece gets at most one new substat, and gear you modified before can only change that same substat again. What you sorted by before counts here too, so a build can ask for a modification that only makes an earlier sort better. A build that needs some says so in the **Modify** column, and its gear shows the old substat crossed out next to the new one. After **Use this build** the hero's page marks those pieces **Modify**, with the new substat and the value the search counted on, and shows next to the final stats what the modifications still change, until you did it in game and pressed **Reload gear**; do that before **Equip**. The gem values come from players' tables, so what you get in game can differ a little.
  - **Saved builds**: press **☆ Save** on a build to keep it, as many per hero as you like. When a search finds a build you saved, here or in Fribbels, it has a ★ in the list, and **★ Saved** takes it off again. **Optimizer** tab, **Saved builds** (or **Saved builds** on a hero's page) shows them all: the stats of every build next to what the hero has planned now, and the six pieces of the one you click, with **Use this build** to go back to it. Builds from Fribbels are there too, also ones you equipped there, and ones with gear you sold since (marked *gone*). The phone page lists the ones you can still use. A saved build doesn't reserve its gear.
  - Ranks, setups and saved builds go into Fribbels with the next **Export to Fribbels**.
- **Optimizer** tab, **Several heroes**: finds the best build for a whole list of heroes in one go. Tick the heroes and press **Search**. The hero with the highest rank chooses first, and the gear one hero gets is left alone by the next. Each hero uses the filters of your last search under **Find a build**, or else in Fribbels; **Best by** picks the stat that decides (search again after changing it). With **Modify** on in a hero's filters, its build can count on modifications here too. The table shows what each hero gains, and below it who loses gear. Nothing changes until you press **Use these builds**: then the builds are planned and **Equip several heroes** opens with those heroes ticked. A hero no build fits keeps the gear it had planned, except pieces a higher hero took.
- **Move build** (tab on a hero's page): gives a build to another hero. Then **Export to Fribbels** on the Sync tab and, in Fribbels, **Importer → Save / Load optimizer data → Load data** to load `e7ge-export.json`.
- **Keep worn** (click a piece) / **Keep worn gear** (hero page): you changed a hero's gear in the game and want to keep it. The piece the hero wears now becomes its planned piece, so **Equip** leaves it on. If Fribbels had planned that piece for another hero, it comes off that hero's plan. **Undo** goes back to Fribbels' piece. **Export to Fribbels** (as above) writes the kept pieces into Fribbels' builds, even gear Fribbels doesn't have yet.
- **Read the Secret Shop** (Settings → Game): open the Secret Shop in the game first. Shows your gold and skystones and each whole row on screen: item, price, sold or not, and whether it's a Covenant Bookmarks (184,000 gold) or Mystic Medals (280,000) deal. It also reads the Buy and Refresh dialogs. It only looks.
- **Secret Shop** tab: set a skystone budget (3 per refresh), tick what to buy (Covenant Bookmarks and Mystic Medals; Friendship Points if you want them) and press **Open game and refresh**. It works from any screen: if Epic Seven is closed the app starts it through Steam, gets past the title screen, closes STOVE's ad windows and the login popups, and opens the Secret Shop from the lobby. Then it buys the ticked items on screen, scrolls down for the rest, refreshes and repeats until the budget is spent, fewer than 3 skystones are left or the gold runs out. It only presses the shop's own Buy and Refresh dialogs and stops on anything else. F12 or moving the mouse stops it; **▶ Resume** goes on. The page adds up every run and shows what the drop rates would give. At the top it shows how many skystones you have, as last read in the shop; **Check now** opens the shop and reads them again without spending anything.
- **From your phone** (Settings → **Phone**): equip heroes, find a build and refresh the Secret Shop from anywhere. Install the free [Tailscale](https://tailscale.com/download) on the PC and the phone, sign in to both with the same account, press **Turn on** (the first time Tailscale asks for your OK on its website), then open the address it shows on your phone and add it to the home screen. **Equip heroes** lists every hero with gear to change: tick the ones you want and press **Open game and equip**. The app opens Epic Seven if it's closed, waits until your gear is loaded and equips them one by one; **Stop** and **Resume** work from the phone too. **Find a build** lists the heroes in your plan: tap one, set the filters, and the PC searches its best builds; the builds stand in a table (swipe it sideways for more stats); tap one to see its gear below, who wears it and whose build it comes off, and press **Use this build**, then **Open game and equip**. The filters start from the hero's last search in Fribbels, and the phone keeps its own (what you set on the PC stays there). Only your own Tailscale devices can open the page, and it can only do these three things (Undo is on the PC). The PC must be on, awake and unlocked with the app open; tick **Start the app with Windows** so it always is. If you rename the PC in Tailscale, turn **Phone** off and on again.
- Gear so new that Fribbels' decoder doesn't know its level and main stat yet: the app works both out from the game's own data, so you don't have to fill them in by hand.
- Every gear load also writes a `gear.txt` in `Documents\FribbelsOptimizerSaves`, for Fribbels' **Importer → Merge**.

![The Optimizer tab: every hero by rank with its setup and stats, and the picked hero's setup on the right](docs/images/optimizer.png)

### A chibi instead of the mouse

During a run a little figure can walk to each click: the whole way of **Equip** for one hero and of **Equip several heroes** (lobby menu, hero list, search, hero cards, Manage Equipment), and the Confirm click when **Reload gear** closes the game. Turn it on with **Animated** (hero page, several-heroes page or Settings).

![The stickman doing an Equip run: picks three pieces on their tabs, scrolls to one, presses Change once, confirms and cheers. The game screen is a drawn sketch.](docs/images/equip-animated.gif)

It has a move for each kind of step:

![The stickman's moves: walk, dash, pick, press, confirm, pull, type, think, cheer and confused](docs/images/stickman-moves.gif)

Every click lands with a bit of impact, different for each kind of button: brackets snap out on a slot tab, ripples spread from Substat 1, a gold glint flashes on a gear item, a card's frame lights up, chevrons sweep off "<", a green burst goes off on Manage Equipment and Search, a shockwave pushed through Change, and on the confirm dialog a slam that cracks the ground and throws up debris. Each one fits the move: a picked item glints in the hand as it is lifted, a push goes the way the figure faces. On the bigger buttons the figure also holds its click for a split second with a little shake. This works with any figure, your own packs too. Turn it off with **Click impacts** in **Settings → Mouse during runs**.

To use your own animation pack, open **Settings → Mouse during runs → Chibi packs** and drag the pack's folder (or a .zip of it) onto the box, or click the box to pick the folder. The folder may hold more than the pack, like all your drawings: the app finds the `pack.json` inside and copies only the pack. The new pack is used right away, even mid-run, and so are the figure's size, speed and dash distance. You can also copy a pack folder into the packs folder (**Open packs folder**) and it shows up by itself.

The app updates itself. Press **Restart to update** or **Update to v…** in the top bar when it shows up. **Settings → App and updates** shows your version and checks right away.

## Troubleshooting

**I own two copies of a hero.** They show as *Aki #1* and *Aki #2*. You can rename each one to whatever you like: click the pencil next to its name, type a name and press Enter (for example *Aki speed* and *Aki tank*). The nickname replaces the whole name (*Aki #1*) everywhere in the app; clear it to go back. If a build landed on the wrong copy, open the copy that has it, go to **Move build** and pick the other one. If both have a build, they swap. A spare copy that was never levelled (plain stars, max level 50) is never equipped, unless you give it a build yourself this way.

**I added a hero in Fribbels and the app doesn't use its build.** Fribbels' importer keeps one hero per name, so a second copy you add by hand in Fribbels isn't tied to anything in the game. The app shows it as a separate hero marked **not in scan**, while the copy you own in the game has no build. To fix it:

1. Type the hero's name in the search box at the top left and open the one marked **not in scan**.
2. Go to **Move build** and pick the copy that should get the build (here *Zio #2*).

![The hero added in Fribbels shows as "not in scan"; its Move build tab gives the build to Zio #2](docs/images/link-build.png)

The build now shows on that copy, the **not in scan** entry is gone, and **Equip** puts it on. Give the copy a nickname too, so you can tell the two apart:

![After that: Zio #2, renamed "Zio speed" with the pencil next to its name, has the build added in Fribbels](docs/images/nickname.png)

**The build is on the wrong hero.** Open the hero that has it, go to **Move build** and pick the right one.

**A hero isn't done but shows no gold number.** Its build in Fribbels has fewer than 6 pieces. Those are left out of the counts and of Equip several heroes, but **Equip** on the hero's page still works.

**Do I need Fribbels?** No. The app keeps your plan itself: heroes, builds and hero setup. If you do have a Fribbels save, the app starts from it, and it keeps its own copy in case the file goes away. **Export to Fribbels** is only there for people who want their builds in both.

**My builds don't show.** Check that the app reads the right Fribbels save: **Sync → Use another save or install folder**.

**No gear loads.** Was the game already open when the app started? Use **Reload gear** on the Sync tab. Check that **Load gear when Epic Seven starts** is ticked on the Sync tab, and that Npcap is installed.

**A piece shows "in storage" or "not in your gear".** Move it from storage to the inventory in the game, then Reload gear. To load storage with everything else, open your storage within three minutes of reaching the lobby.

**A piece says "No in-game ID".** Fribbels doesn't know where it is in the game. Re-import your gear into Fribbels (**Importer → Merge** with the app's `gear.txt`).

<img src="docs/images/not-equippable.png" width="700" alt="Two pieces the app can't equip yet: one not in your gear (in storage?), one with no in-game ID">

**A run stops by itself.** It stops when something unexpected shows up: another screen, a popup, or an item that isn't the planned one. It never guesses. A Steam notification over the Change button can do this too, so turn off Steam's in-game notifications while it runs.

**Equip several heroes can't find a hero.** Set Element, Class and Grade back to *All* in the game's hero list filter. The app tries this by itself.

**The app reads the screen wrong.** The app resizes the game window to 1493 × 840 when a run starts (**Settings → Game → Game window** sets the size, and **Resize the game** does it right away). 1152 wide or more reads safely; below 1024 a run won't start. In full screen it can't resize the game, so play in a window.

**The app won't start, or something else went wrong.** Your data is in `%LOCALAPPDATA%\E7GearEquipper`. The reason the app didn't start is in `app.log` there. Each run keeps the pictures it read in `screens\`. Use **Settings → Game → Screenshot the game** and send it with the run's `screens` folder.

**Fribbels' auto importer uses an old Python.** It starts plain `py`. Make it use 3.15 by creating `%LOCALAPPDATA%\py.ini` with:

```
[defaults]
python=3.15
```

## For developers

You need **Python 3.15**:

```bash
py -3.15 -m pip install -e ".[dev,scanner,reader,desktop]"
py -3.15 -m pytest
```

Start it with `run.bat`. `CLAUDE.md` explains how the app is built, released and updated.

## License

MIT, see [LICENSE](LICENSE). This covers this app's own code only: Fribbels' icons and hero data are downloaded from his repository when the app runs and are not part of it. The same goes for the game's own pictures (hero art, artifacts, places, items), which come from [E7 Codex](https://e7codex.com) and [CeciliaBot](https://ceciliabot.github.io). Epic Seven and its art belong to Smilegate and Super Creative; this app isn't made or approved by them.

## Thanks to Fribbels

This app wouldn't exist without **[Fribbels](https://github.com/fribbels)** and his [Epic 7 Optimizer](https://github.com/fribbels/Fribbels-Epic-7-Optimizer).

### PS 
Also much thanks for mister Claude, without it I couldn't have done this project
