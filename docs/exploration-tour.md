# Exploration tour: spec (ruled 2026-12-30, being built)

The request is for something on WoW Forever that does four things:

1. Reads the "Explore <zone>" Legacy Challenge achievements and, on the world map, paints every
   place you haven't explored yet, with its name.
2. Lets you click one of those places to get a TomTom waypoint and arrow to it.
3. Has an optional tour mode. It says where to start, then takes you through every missing place
   on both continents in an efficient order, with TomTom pointing at one stop at a time.
4. Lets TomTom follow an ordered list (stop A, then B, then C), moving on to the next stop when
   you get within some number of yards of the current one.

This document answers two things: what already exists, and what TomTom itself can do. It then
specs the missing parts as an extension of OpenMap's "Show places to explore". The maintainer ruled
on all ten questions on 2026-12-30 (section 4), and section 3 is the build plan they lead to.
Two later rulings that day: the names on the map are dropped (ruling 3, amended), and
the changelog names upstream's "explored but still listed" issues only after an in-game check
(ruling 11).

## 1. What exists already

Checked 2026-12-30. "Pushed" is the last push to GitHub. CurseForge dates are the page's "updated".

### In OpenMap itself

| Part | What OpenMap already has |
|---|---|
| Data | `tools/map-data/explore.py` builds `Data/Forever/Explore.lua`: 43 Explore achievements and their 549 criteria. Each criterion is an explored-area piece (criteria type 43, asset = `WorldMapOverlay`). The file also holds each piece's area IDs, the ground that explores it (an outline), and a point to go to. |
| Overlay | `Map/Explore.lua` ("Show places to explore", off by default). Up close it draws a gold outline and a pin for each piece you haven't explored. Further out it draws a count per zone. The pin's tooltip gives the area's name. |
| Waypoint | `Map/Nav.lua` `mod.TrackPoint(mapID, x, y, title)`. It sets the game's waypoint (super-tracked) and TomTom's, the same path Pins.lua uses. |
| Travel data | `Data/Forever/FlightData.lua` holds the flight network: nodes, paths and lengths. `Map/Flights.lua` has a Dijkstra `Route(from, to, knownOnly)` and the flight masters you've learned, per character. It also keeps your measured flight times. `Data/Forever/Places.lua` `sailings` holds the boats and zeppelins. |
| API | `docs/api.md`: another addon can draw on the stitched map. |

**Missing:** clicking a place, any route, and any queue. The names painted on the map were missing
too (they're on hover only), and they stay that way: ruling 3, amended.

This fork's `main` was 93 commits behind upstream (openmap-world/openmap, v0.8.19.2), and was
brought level with it on 2026-12-30. Upstream's `Explore.lua` counts a zone as explored once its
achievement is earned (#602). Upstream also has
open bugs about places that stay listed after you've explored them (#611, #794, #832, #843 and
#863, among others): places the map-texture test, which decides "explored" today, still calls
unexplored. Section 3.1 asks the achievement criteria first. The changelog doesn't name these
issues until an in-game check shows phase A fixes them (ruling 11).

### Other addons on Forever (none does all four)

| Addon | Licence, last update | (1) paint + name | (2) click → TomTom | (3) route | (4) ordered queue |
|---|---|---|---|---|---|
| [ExplorerForever](https://github.com/Azuriel-stream/ExplorerForever) | GPL-3.0, pushed 2026-12-20 | no (its own window lists them) | yes, from its list | **one zone at a time**: nearest neighbour, then 2-opt and Or-opt; re-plans on detours and on landing from a flight | one TomTom waypoint per area; clears when the game marks the area explored |
| [Legacy Explorer](https://www.curseforge.com/wow/addons/legacy-explorer) | MIT, 2026-11-16 | dots, names not confirmed | nearest one, Next/Skip | nearest first only | no |
| [ForeverExplore](https://www.curseforge.com/wow/addons/foreverexplore) | All Rights Reserved, 2026-12-28 | no (own window) | game waypoint, TomTom not mentioned | no | no |
| [leSubZones](https://github.com/addohm/leSubzones) | GPL-3.0, pushed 2026-11-21 | **subzone borders and names**, with an "unexplored subzones" option; no achievements | no | no | no |
| [AzerothWaypoint](https://github.com/MorningStarGG/AzerothWaypoint) | GPL-3.0, pushed 2026-12-27 | no | n/a | travel planner: flights, boats, portals | **yes: saved, reorderable queues on TomTom** |
| [Waypoint Tracker (Forever)](https://github.com/sanjaygbhat/wowforever-waypoint-tracker) | MIT, pushed 2026-12-01 | no | n/a | fastest route per leg | yes, with its own TomTom-style arrow: clear on arrival, then the next |
| [Shortest Path Forever](https://github.com/cjber/shortest-path-forever) | GPL-3.0, pushed 2026-12-30 | no | n/a | the legs between places (walk, flights, boats, tram); has a public API, and already works with OpenMap | no |

Retail only: Explore with TomTom ([ewtt](https://www.curseforge.com/wow/addons/ewtt), GPL-3.0)
sets TomTom waypoints for the criteria you're missing.

The installed addons don't cover it either. AllTheThings lists every exploration area with
coordinates under its Explore achievement criteria (`db/Camelot/ReferenceDB.lua`,
`src/Classes/Maps.lua`). Alt+right-click sends those areas to TomTom, which then picks the closest
(`src/UI/Waypoints.lua`). It paints nothing on the map and has no route. Questie, RareScanner,
Guidelime and GatherMate2 each set one TomTom waypoint at a time. None of them orders a route.

Licence: OpenMap is MIT. Code from the GPL and All Rights Reserved addons above can't be copied
into it (AGENTS.md rule 4). Calling them at run time as optional dependencies is fine, and
OpenMap already does that with Shortest Path Forever upstream.

**Fit:** leSubZones + ExplorerForever + AzerothWaypoint together come closest. That's three
addons with three arrows and windows, and the route still only plans within one zone. None of
them plans across zones or continents, or says where to start.

## 2. TomTom and an ordered list

I read this from the installed TomTom v4.5.0-release (`core/waypoints.lua`, `core/distance.lua`,
`core/suppress.lua`, `core/callbacks.lua`, `modules/crazy_arrow/crazy_arrow.lua` and `README.md`).
It's the same version as CurseForge project 18808 (2026-12-02). TomTom's own git is CurseForge's
(`repos.curseforge.com/wow/tomtom`). The old GitHub repo is gone, so I didn't diff against it.

**Short answer: TomTom has no ordered list.** It holds a set of waypoints, and the arrow goes to
whichever one is **closest**, not the next one in your order. The options involved:

| Option (Settings → TomTom) | Profile key, default | What it does |
|---|---|---|
| Waypoint Arrow → Automatically set waypoint arrow | `arrow.autoqueue`, on | A newly added waypoint takes the arrow. |
| Waypoint Arrow → "Arrival Distance" | `arrow.arrival`, 15 yd | Inside this range the arrow turns to "arrived" (and pings, if that's on). |
| Waypoint Arrow → Automatically set to next closest waypoint | `arrow.setclosest`, on | When the arrow's waypoint clears, the arrow goes to the closest waypoint left, by straight line from where you stand. |
| Waypoint Arrow → Allow closest waypoint to be outside current zone | `arrow.closestusecontinent`, off | When off, that "closest" search looks only at your current zone's waypoints. |
| Clear waypoint distance | `persistence.cleardistance`, 10 yd, 0 = off | Removes a waypoint when you come within this range. It doesn't clear one you were already inside when it was set, or while you're on a flight. A change takes effect after `/reload`. |
| `/cway` (`/closestway`) | | Points the arrow at the closest waypoint now. |

So `/way` A, B and C, with a clear distance set, gives you "nearest next". You get your own
order only when each next stop also happens to be the nearest. With `closestusecontinent` off,
the arrow goes empty once the current zone runs out of waypoints. Nothing crosses continents.

**What TomTom's API does give an add-on** (the README's "Example: a route" is exactly this
pattern):

- `TomTom:AddWaypoint(map, x, y, opts)` and `TomTom:SetCustomWaypoint` (the same, but never saved).
  `opts.callbacks.distance[yards] = fn(event, uid, range, distance, lastdistance)` runs each time
  you cross that range. A callback may remove its own waypoint and add the next one; the new one
  runs from the next check, every 0.1 s.
- `TomTom:SuppressFeature(owner, "arrow.setclosest")` and `TomTom:ReleaseFeature(...)`. While a
  queue runs, these stop TomTom jumping to some other waypoint when yours is removed. They last
  one session and don't change the player's settings.
- Public events through `TomTom.RegisterCallback(owner, event, fn)`: `WaypointRemoved(uid)` and
  `ArrowTargetChanged(uid)`. A queue uses them to notice that the player removed a stop or
  switched the arrow to something else.
- Distance callbacks only run while you're on the waypoint's continent (the same world instance).
  A stop on the other continent waits until you get there.

**A small queue layer on that API** (section 3.4 specs it):

```lua
-- one stop in TomTom at a time; the queue is ours
local function Show(stop)
	if TomTom.SuppressFeature then TomTom:SuppressFeature("OpenMap", "arrow.setclosest") end
	current = TomTom:SetCustomWaypoint(stop.map, stop.x, stop.y, {
		title = stop.title, from = "OpenMap", crazy = true, silent = true,
		cleardistance = 0, arrivaldistance = stop.yards,
		callbacks = { distance = { [stop.yards] = function(_, uid, _, _, last)
			if last and stop.kind ~= "explore" then Advance(uid) end   -- explore stops advance on the game's word (3.4)
		end } },
	})
end
```

Two existing addons already do a general ordered queue on Forever: AzerothWaypoint (on TomTom,
GPL-3.0) and Waypoint Tracker (its own arrow, MIT). Installing AzerothWaypoint answers the TomTom
question today, without any new code.

## 3. The build plan

The rulings in section 4 settle the shape. It's a module of OpenMap: "Show places to explore"
(`Map/Explore.lua`) is extended, and the tour and its queue are a new `Map/Tour.lua`. It's Forever
only, like Explore.lua today: a client without `Data/Forever/Explore.lua` gets no option and nothing
drawn. Each phase is its own branch on top of upstream `main` and its own draft PR in this fork.
Where a phase needs an earlier one, it's stacked on it. How the PRs go upstream is being arranged
with upstream's maintainer, so nothing is opened there yet (question 2).

| Phase | Branch, PR | Needs | What it holds |
|---|---|---|---|
| A. Data | `feat/explore-criteria`, #2 | upstream `main` | Each piece's criteria ID, written by `explore.py`; "explored" asks the criterion first (3.1). Then the places: one list of the places left, for the overlay and the tour |
| C. Queue | `feat/tour-queue`, #3 | A | `Map/Tour.lua`: the queue in TomTom, one stop at a time, and the Pins list's "Follow in order" (3.4) |
| D. Picker | `feat/tour-picker`, #4 | C | The zone picker, its scopes and "Select All Unexplored", and Shift-click to add a place (3.3, 3.5) |
| E. Planner | `feat/tour-planner`, #5 | D | The travel graph, the three-level planner, where to start, and the level warnings (3.6) |

C doesn't use A's code, but D needs both, and a stack is one line, so C sits on A.

Phase B, the names on the map (`feat/explore-names`, #6), is dropped (ruling 3, amended). #6 is
closed unmerged and its branch is kept. The other phases keep their letters, as their PRs are
titled by them.

### 3.1 Data: achievement, criterion, piece (phase A)

The chain is achievement → criterion → overlay piece → areas → where to go. `explore.py`
already walks it (CriteriaTree → Criteria type 43 → WorldMapOverlay → AreaID_0..3 → map chunks).
It now also writes each piece's **criteria ID**, into its own generated file,
`Data/Forever/ExploreCriteria.lua` (`ns.MapExploreCriteria[art]["w:h:x:y"] = criteriaID`).
It's a separate file because `Explore.lua` is rebuilt from both continents' terrain, while the
criteria need only four small tables. `explore.py --criteria-only` writes just this file. A full
run writes both.

At run time, a piece is explored when, in this order:

1. **The criterion is complete for this character.** Ask `GetAchievementCriteriaInfoByID(ach,
   criteriaID)`, else `GetAchievementCriteriaInfo(ach, i)` with the criteria ID matched (its 10th
   return). Its `completed` counts only when the character name it returns (6th) is empty or this
   character's, and not when the zone's achievement says another character earned it
   (`completed` with `wasEarnedByMe` false). In that case the criteria are the account's, not this
   character's. A `false` is never taken as the answer: it falls through to steps 2 and 3, so a
   criteria API that isn't per character, or isn't updated at all, can hide nothing that today's
   test would show.
2. Else the zone's achievement is earned by this character (upstream's `Earned`).
3. Else today's map test: `GetExploredMapTextures`, then the near match, then
   `GetExploredAreaIDsAtPosition` at the piece's ground.

**What the client says (2026-12-30, a Forever 1.60.1 client, a new level 1 character at Camp
Narache):** `GetAchievementCriteriaInfo` and `GetAchievementCriteriaInfoByID` exist. Explore
Mulgore (736) has 14 criteria, each of type 43, and the asset is the WorldMapOverlay ID (208 is
Windfury Ridge and 200 is Bael'dun Digsite, the same as the build's table). ByID, keyed by the
criteria ID (Windfury Ridge's is 913), returns the same row. Every row read `completed` false and
`charName` nil, so whether `completed` is per character is **still to check in game**, with one
character that has explored a Mulgore place and one that hasn't:

```
/run for i=1,GetAchievementNumCriteria(736) do local n,_,c,_,_,who=GetAchievementCriteriaInfo(736,i) print(i,n,c,who) end
```

The order above is safe whichever way that comes out.

Events: `CRITERIA_UPDATE` (throttled to once a second: it fires often), `ACHIEVEMENT_EARNED`,
plus today's `MAP_EXPLORATION_UPDATED` and `ZONE_CHANGED*`.

**The places.** Explore.lua gives the rest of the addon one list: `mod.ExplorePlaces(filter)`
returns the places left, each `{ mapID, key, x, y, name, ach, indoor }`, and
`mod.ExploreDone(mapID, key)` answers for one place. The overlay, the picker and the tour all
read these, so there's one answer to "explored".

### 3.2 The overlay (phase B, dropped)

The places to explore keep the gold outline only, as upstream draws it, with upstream's pin. The
place's name stays in the pin's tooltip, and isn't drawn on the map. There's no wash inside the
outline and no new art (ruling 3, amended).

Phase B would have drawn each name beside its pin, from `ZONE_FROM`, placed greedily so that none
overlapped. Its branch, `feat/explore-names`, is kept in case that's wanted again.

### 3.3 Clicks on the map (phases C and D)

- **No new left-click** (question 5). Ctrl-click already drops a waypoint that replaces TomTom's,
  and that stays as it is. So do Alt-click (clear) and right-click (zoom out).
- **Shift-click** a place's pin, or inside its outline, adds it to the tour (phase D). Inside the
  outline is a point-in-polygon test on the zone's decoded loops, only for zones in view, and only
  when no other pin is under the cursor. An indoor piece (a cave or a building, `indoor = true`)
  goes to the piece's middle, and its tooltip says it's indoors.
- When the game says a place is explored, its stop is done, wherever you are: you explore a place
  on its edge, often far from its point.

### 3.4 The queue (`Map/Tour.lua`, phase C)

The queue is a list of stops, saved per character: `{ kind, map, x, y, title, yards, piece, warn }`.
The kinds:

- `explore`: done when its place is explored (`mod.ExploreDone`).
- `travel`: done at its yards. That's a flight master to fly from or to learn, a dock, or the
  hearthstone.
- `point`: a plain stop, done at TomTom's arrival distance. The Pins list's **"Follow in order"**
  (question 10) puts its pins in the queue as `point` stops, in the list's order.

One stop at a time goes to TomTom, as in section 2: `setclosest` is suppressed while the queue
runs, and the stop has its own distance callback. Without TomTom, the game's waypoint
(`TrackPoint`) and a distance check on zone changes advance it.

Also:

- `WaypointRemoved` for our stop means you removed it: it's **skipped**, and the next stop goes
  in (question 6). Re-plan brings a skipped place back. `ArrowTargetChanged` to someone else's
  waypoint pauses the queue, and a "Resume tour" line goes on the menu.
- Progress survives `/reload` and logout. The stop in hand goes back into TomTom at login.
- Nothing advances in combat or on a flight. It catches up after.
- Stopping the queue releases `setclosest` and removes our stop from TomTom.

### 3.5 The zone picker (phase D)

A tour's reach is the player's choice (question 9). The picker, opened from the menu and from the
tour panel, offers four scopes:

- **Everything:** "Select All Unexplored" picks every zone with places left, on both continents.
  The planner then chooses where to start (3.6).
- **This continent:** every zone with places left on the continent you're on.
- **This zone:** the zone you're in.
- **Custom:** a list of the zones with places left, each with its count and its level range, to
  tick one by one.

Shift-click on the map adds single places to whichever scope is chosen, and starts a custom tour
of just those when there's none. The picker's choice is saved per character with the queue.

### 3.6 The planner (phase E)

**What "efficient" counts:** estimated **seconds**, not yards. A leg costs the cheapest of
(question 7):

- walking: the straight line between the points × 1.3 for roads and hills (one constant, tuned
  in game), at your speed, `GetUnitSpeed("player")` read mounted, else 7 yd/s;
- flying: walk to a learned flight master, fly, walk on. The flight time is your measured time
  (`flightTimes`), else its length at 30 yd/s (Flights.lua's `SPEED`);
- **an unlearned flight master on the way**: a flight master that isn't learned yet, but that a
  walking leg passes close to (a detour of under 60 s), is planned as a `travel` stop ("Learn the
  flight path at Thelsamar"). From there on, the planner counts it as learned;
- sailing: walk to a dock, an average wait (90 s, tuned in game) plus the voyage
  (`sailings`' length), walk on. Only your faction's boats and zeppelins;
- **the hearthstone**, when it's off cooldown (the item's cooldown read live): cast and load
  (40 s) to your bind point, then walk on. The bind point is `GetBindLocation()` matched to that
  town's innkeeper in OpenMap's townsfolk data, and with no match it isn't counted. It's used at
  most once a plan, as its cooldown outlasts most tours.

Mage portals aren't counted, and neither is Shortest Path Forever.

**Levels** (question 8): the route isn't reordered by level. A leg that goes through a zone whose
lowest level (`Data/Forever/Levels.lua`) is more than 3 above the character gets a **warning**:
on that stop ("Through Searing Gorge, level 43-50") and on the tour overview. "Through" is the
leg's walked or sailed ground, sampled along it, plus its end. Flying over a zone isn't through
it.

**Algorithm:** three levels, each small enough to solve in game.

1. **Continents.** Eastern Kingdoms and Kalimdor: finish the one you stand on, cross once, finish
   the other. The crossing is the cheapest sailing for your faction. The first continent's tour
   is planned to end near that dock. A scope on one continent skips this level.
2. **Zones on a continent** (up to about 25 with places left): an open path from where you stand
   to the dock. The cost between two zones is the cheapest leg between their places' middles,
   by the rules above. Start with nearest neighbour, then 2-opt and Or-opt until nothing
   improves. That's a few milliseconds.
3. **Places in a zone** (27 at most, Stranglethorn's): an open path from where you arrive (the
   last zone's last place, or the flight master you land at) to the place nearest the next zone.
   Walking cost only, the same nearest neighbour, 2-opt and Or-opt.

At each flight, sailing, hearthstone or flight path to learn, a `travel` stop goes in the queue:
"Fly from Thelsamar", "Take the boat at Menethil", "Use your hearthstone".

**Where to start:** the tour starts where you stand. Before you begin, the panel shows the first
leg ("Fly to Sentinel Hill, then Westfall: 9 places"), the zone order, the places in all, an
estimate of the time, and any level warnings.

**Re-planning:** when a place is explored out of order, it's dropped and that zone is planned
again (level 3). When you land somewhere unplanned, or step more than 300 yd off the leg for 20 s,
the rest of the continent is planned again from where you are (levels 2 and 3). "Re-plan" on the
panel does the same, and brings back the places you skipped.

**The panel:** a small list beside the map, like Pins: the stops in order, the one in hand
marked, warnings in orange. Skip, Pause and Stop, plus Re-plan. Its texts go through `ns.L` with
translations (`tools/locale/README.md`).

### 3.7 Performance

- Off by default. With the option off, nothing is made and no events are handled (as today).
- The overlay draws what upstream's draws: the tour adds no regions to it. There's no `OnUpdate`.
  A redraw happens only on a change.
- Planning runs in a coroutine, about 4 ms a frame, and never in combat. A whole tour is at most
  549 places in 43 zones. Level 3 runs per zone, so no step works on more than 27 points.
- The queue's only per-frame cost is TomTom's own distance check (0.1 s) on the single stop shown.
- `CRITERIA_UPDATE` is throttled to once a second, and reads only the zones whose achievements it
  could touch.
- No `perf.py` case. The one planned for the names went with phase B: on upstream `main` the
  outlines alone already go past the zone-peak budget in `docs/performance.md` when a continent's
  zones come into view (about 1,400 regions and 8,700 calls over, measured on #6). That cost is
  upstream's as it stands, and this build doesn't add to it.

### 3.8 Tests

Offline, in `tools/offline-test`:

- `explore.py`, extended (A): every piece has a criteria ID, and that ID belongs to its
  achievement. A fake criteria API marking a criterion done hides its piece. One marked done for
  another character doesn't, and nor does one whose achievement another character earned. A
  `false` from the criteria API doesn't override the map test.
- `tour.py`, new (C, D, E). It uses a fixed set of places and a fake TomTom (AddWaypoint, distance
  callbacks, Suppress/Release, the events) and checks:
  - the queue advances on explored and on yards, skips on `WaypointRemoved`, and pauses on
    `ArrowTargetChanged`;
  - `setclosest` is released when the queue stops;
  - nothing advances in combat;
  - a `/reload` restores the stop in hand;
  - "Follow in order" queues the pins in the list's order (C);
  - each scope picks the right zones, and Shift-click adds to the tour (D);
  - the plan is deterministic, never worse than nearest neighbour, and crosses continents once;
  - a `travel` stop comes before each flight, sailing, hearthstone and flight path to learn;
  - the hearthstone is used only off cooldown, and at most once;
  - a leg through a zone more than 3 levels up carries a warning, and the order doesn't change
    (E).
- `waypoint.py`: Ctrl, Alt and right-click don't change.
- `lint.py`, and the full list in AGENTS.md, plus the first eight with `OPENMAP_CLIENT=retail`.
  There, the option must not exist.

In game (these can't be checked offline):

- the criteria API answers per character (3.1, the line above);
- a tour across both continents for a fresh character, and for one who has half explored;
- TomTom's arrow follows the queue, with `setclosest` left on in TomTom's own settings.

### 3.9 Where the build differs from this plan

Each PR's description has the detail. In short:

- **Files.** The picker and the tour's list are `Map/TourPicker.lua`, and the planner is
  `Map/TourPlan.lua`. Both are Forever only. `Map/Tour.lua` is in both tocs: the queue and the Pins
  list's "Follow in order" use no Forever data, and only `explore` stops need Explore.lua.
- **TomTom.** Stops go in through `AddWaypoint` with `persistent = false`, not `SetCustomWaypoint`,
  whose arguments are positional in some TomToms.
- **Explored (A).** The achievement is read before the criteria, because it also says whether the
  criteria are this character's. Any one step saying "explored" is enough, so the answer is the
  same as 3.1's order. A criterion's name matches this character's in full, or up to the first space
  (Forever names carry a surname). `CRITERIA_UPDATE` re-asks only the zone you're in.
- **Names (B): dropped.** #6 gave its `perf.py` case a budget of its own, `PLACES_BUDGET`, as the
  outlines alone already go past the zone-peak one on upstream `main`. Asked whether to accept that
  budget or build the outlines over several frames, the maintainer dropped the names (ruling 3,
  amended). #6 is closed unmerged and its branch is kept.
- **Shift-click (D).** With a tour running, a place is added at its end, and Re-plan folds it in.
  With Shortest Path Forever installed, its map handler may take a Shift-click inside an outline
  first; a Shift-click on the place's pin still works.
- **The planner (E).** The bind point is the inn OpenMap noted as you bound, else that town's
  innkeeper in Questie's data, read at run time when it's installed. The hearthstone is used only
  where it saves at least 5 minutes: without that, the whole-world plan spent it in the first zone to
  save about a minute. The plan is whichever is cheaper, the improved order or nearest neighbour
  alone. The constants to tune in game are at the top of `TourPlan.lua`.

## 4. Rulings

The maintainer ruled all ten on 2026-12-30, between 10:58 and 11:03 CT, by picker and in chat.
Where the maintainer wrote a reply, its gist is given (paraphrased). Two came later that day, once
the build was up: an amendment to ruling 3 (14:34 CT) and ruling 11 (14:39 CT).

1. **Where it lives: a module of OpenMap** (option a). "Show places to explore" is extended and
   `Map/Tour.lua` is added. Section 3 is built on it.
2. **The build PRs: upstream, openmap-world/openmap** (option a). They're built in this fork, one
   draft PR per phase, each a clean branch on top of upstream `main`, ready to go upstream in
   whatever form upstream's maintainer prefers. That's being arranged with them, so nothing is
   opened upstream yet.
3. **The look: the gold outline plus the place's name** (option a). No wash inside (3.2).

   **Amended 2026-12-30, 14:34 CT, in chat: the names are dropped.** The question was #6's
   performance budget. On upstream `main` the outlines alone already go past the zone-peak budget,
   so the names needed either a budget of their own (today's cost plus 10%) or outlines built over
   several frames. The maintainer chose neither, and dropped the names. The places keep the gold
   outline only, with upstream's pin and its tooltip. #6 (phase B) is closed unmerged and its branch
   is kept (3, 3.2).
4. **Explored: the achievement criterion first**, then the achievement, then today's map test
   (option a, 3.1).
5. **A click.** In the maintainer's words, paraphrased: Ctrl-click on the map already makes a
   waypoint that replaces the current TomTom one, so nothing is needed there. Shift-click could
   add a place to a tour, which fits if tours can be of chosen zones: a "select the zones you want
   to explore" list, with a "Select All Unexplored". So there's no new left-click, Ctrl-click stays
   as it is, Shift-click adds a place to the tour, and the tour gets a zone picker with "Select All
   Unexplored" (3.3, 3.5).
6. **Removing the tour's stop from TomTom yourself: skip it and go on to the next** (option a).
   Re-plan brings it back (3.4).
7. **Travel: walking, learned flight paths, your faction's boats and zeppelins, plus the
   hearthstone (when off cooldown) and unlearned flight masters on the way** (option b, 3.6).
8. **Higher-level zones.** In the maintainer's words, paraphrased: warn when the path goes
   through zones of a higher level. The route isn't reordered by level. A leg through a zone
   whose lowest level is more than 3 above the character gets a warning on that stop and on the
   tour overview (3.6).
9. **Reach.** In the maintainer's words, paraphrased: options for every one of the choices. So
   the picker's scopes are everything (Select All Unexplored, both continents, the start chosen
   by the planner), this continent, this zone, or a custom set of zones. Shift-click adds single
   places to any of them (3.5).
10. **The queue: also for OpenMap's pins** (option a). "Follow in order" in the Pins list, on the
    same queue (3.4).
11. **The changelog and upstream's "explored but still listed" issues** (#611, #794, #832, #843,
    #863): **link them after the in-game check** (by picker, 14:39 CT, the recommended option).
    Phase A's (#2) changelog entry says nothing of them until an in-game check confirms #2 fixes
    them. Then the entry names them.
