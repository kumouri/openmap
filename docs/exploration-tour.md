# Exploration tour: spec (draft, not built)

The request is for something on WoW Forever that does four things:

1. Reads the "Explore <zone>" Legacy Challenge achievements and, on the world map, paints every
   place you haven't explored yet, with its name.
2. Lets you click one of those places to get a TomTom waypoint and arrow to it.
3. Has an optional tour mode. It says where to start, then takes you through every missing place
   on both continents in an efficient order, with TomTom pointing at one stop at a time.
4. Lets TomTom follow an ordered list (stop A, then B, then C), moving on to the next stop when
   you get within some number of yards of the current one.

This document answers two things: what already exists, and what TomTom itself can do. It then
specs the missing parts as an extension of OpenMap's "Show places to explore". The decisions that
belong to the maintainer are the numbered questions at the end. **Nothing here is built.**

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

**Missing:** the names painted on the map (today they're on hover only), clicking a place, any
route, and any queue.

Upstream (openmap-world/openmap, v0.8.19.2) is 93 commits ahead of this fork's `main`. Upstream's
`Explore.lua` counts a zone as explored once its achievement is earned (#602). Upstream also has
open bugs about places that stay listed after you've explored them (#611, #794, #832, #843 and
#863, among others): places the map-texture test, which decides "explored" today, still calls
unexplored. Section 3.1 asks the achievement criteria first.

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

## 3. The build (if it's a module of OpenMap)

It extends `Map/Explore.lua`. The tour and queue are a new `Map/Tour.lua`. Forever only, like
Explore.lua today: a client without `Data/Forever/Explore.lua` gets no option and nothing drawn.

### 3.1 Data: achievement, criterion, piece, place

The chain is achievement → criterion → overlay piece → areas → where to go. `explore.py`
already walks it (CriteriaTree → Criteria type 43 → WorldMapOverlay → AreaID_0..3 → map chunks).
Add one thing to it: each piece's **criteria ID**, written as a sixth field of
`pieces[art][key]`. Its first lines and its header in Explore.lua say what it holds; regenerate
the file rather than edit it.

At run time, a piece is explored when, in this order:

1. **The criterion is complete for this character.** Use `GetAchievementCriteriaInfoByID(ach,
   criteriaID)`, else `GetAchievementCriteriaInfo(ach, i)` with the asset matched. The `completed`
   return counts only when the character name it returns is this character's or empty.
   Achievements are the account's on retail, and another character's progress says nothing
   about this one's map.
2. Else the zone's achievement is earned by this character (upstream's `Earned`).
3. Else today's map test: `GetExploredMapTextures`, then the near match, then
   `GetExploredAreaIDsAtPosition` at the piece's ground.

Step 1 isn't in Forever's generated API docs. Forever's own Legacy Challenges UI calls these
functions (`blizzard_legacychallenges.lua`), and AllTheThings uses them on Forever. **In game,
check** that they answer for exploration criteria, that `completed` flips when you explore, and
whether it's per character. If they don't, steps 2 and 3 are what we have today.

Events: `CRITERIA_UPDATE` (throttled to once a second: it fires often), `ACHIEVEMENT_EARNED`,
plus today's `MAP_EXPLORATION_UPDATED` and `ZONE_CHANGED*`.

### 3.2 The overlay: names on the places

- Each unexplored piece keeps its gold outline and gets its **name**, the game's own
  (`C_Map.GetAreaInfo` of its first area), drawn at the piece's point. The type is a
  `GameFontNormal`-sized font string in the map's gold, with a dark shadow, like the zone names
  on Blizzard's map. No new art, and no place the achievement doesn't list (AGENTS.md rule 1).
- Names show from `ZONE_FROM`, as the outlines do. Placement is greedy, biggest piece first: a
  name that would overlap one already placed waits for a closer zoom. They're pooled with the
  pins, made per zone in view, and let go with them (`KEEP_LINES`).
- Tint (question 3): an optional faint gold wash inside the outline. `S.AddPath` draws lines
  only, so a wash needs the piece's ground as triangles or chunk squares (more regions and more
  draw cost).

### 3.3 Click a place: waypoint

- **Left-click** a place's pin or name: `mod.TrackPoint(mapID, x, y, name)`, the same path as a
  pin. You get the game's waypoint and, when TomTom is on and OpenMap's TomTom option is on,
  TomTom's arrow. A click anywhere inside an outline does the same: a point-in-polygon test on
  the zone's decoded loops, only for zones in view, and only when no other pin is under the
  cursor.
- **Shift-click** adds it to the tour (3.4). Ctrl-click (drop a pin), Alt-click (clear) and
  right-click (zoom out) keep their meaning today.
- An indoor piece (a cave or a building, `indoor = true`) goes to the piece's middle, and its
  tooltip says it's indoors.
- When the game says the place is explored, its waypoint goes away (OpenMap clears TomTom's and
  the game's). That's better than a distance: you explore a place on its edge, often far from
  its point.

### 3.4 The queue (`Map/Tour.lua`)

The queue is a list of stops, saved per character (`OpenMapDB` char): `{ kind, map, x, y, title,
yards, piece }`. The kinds:

- `explore`: done when its piece is explored (3.1).
- `travel`: done at its yards. That's a flight master to fly from, a dock, or a portal.
- `point`: a plain stop. Done at its yards.

One stop at a time goes to TomTom, as in section 2: `setclosest` suppressed while the tour runs,
and the stop's own distance callback. Without TomTom, the game's waypoint (`TrackPoint`) and a
zone-change check advance it.

Also:

- `WaypointRemoved` for our stop: the player removed it; skip it (question 6).
  `ArrowTargetChanged` to someone else's waypoint pauses the tour, and a "Resume tour" line goes
  on the menu.
- Progress survives `/reload` and logout. The stop in hand is put back in TomTom at login.
- Nothing advances in combat or on a flight. It catches up after.

### 3.5 The tour: where to start, and an efficient order

**What "efficient" counts:** estimated **seconds**, not yards. A leg costs the cheapest of:

- walking: the straight line between the points × 1.3 for roads and hills (one constant, tuned
  in game), at your speed, `GetUnitSpeed("player")` read mounted, else 7 yd/s;
- flying: walk to a learned flight master, fly, walk on. The flight time is your measured time
  (`flightTimes`), else its length at 30 yd/s (Flights.lua's `SPEED`). Masters you haven't
  learned are left out (question 7);
- sailing: walk to a dock, an average wait (90 s, tuned in game) plus the voyage
  (`sailings`' length), walk on. The boats and zeppelins of your faction only.

Hearthstone and mage portals aren't counted (question 7). With Shortest Path Forever installed,
its API could price a leg instead (question 1).

**Danger** (question 8): a zone whose lowest level is more than 3 above yours costs extra, so it
comes later in the tour. It's still listed.

**Algorithm:** three levels, each small enough to solve in game.

1. **Continents.** Eastern Kingdoms and Kalimdor: finish the one you stand on, cross once, finish
   the other. The crossing is the cheapest sailing for your faction. The first continent's tour
   is planned to end near that dock. (Two continents leave nothing else worth searching.)
2. **Zones on a continent** (up to about 25 with places left): an open path from where you stand
   to the dock. The cost between two zones is the cheapest leg between their places' middles,
   by the rules above. Start with nearest neighbour, then 2-opt and Or-opt until nothing
   improves. That's a few milliseconds.
3. **Places in a zone** (27 at most, Stranglethorn's): an open path from where you arrive (the last zone's
   last place, or the flight master you land at) to the place nearest the next zone. Walking
   cost only, the same nearest neighbour, 2-opt and Or-opt.

At each flight or sailing, a `travel` stop goes in the queue: "Fly from Thelsamar", "Take the
boat at Menethil".

**Where to start:** the tour starts where you stand. Before you begin, the panel shows the first
leg ("Fly to Sentinel Hill, then Westfall: 9 places"), the zone order, the places in all, and an
estimate of the time. "Start from my hearthstone" plans from your bind point instead.

**Re-planning:** when a place is explored out of order, it's dropped and that zone is planned
again (level 3). When you land somewhere unplanned, or step more than 300 yd off the leg for 20 s,
the rest of the continent is planned again from where you are (levels 2 and 3). "Re-plan" on the
panel does the same.

**The panel:** a small list beside the map, like Pins: the stops in order, the one in hand
marked. Skip, Pause and Stop, plus Re-plan. Its texts go through `ns.L` with translations
(`tools/locale/README.md`).

### 3.6 Performance

- Off by default. With the option off, nothing is made and no events are handled (as today).
- Names are pooled with the pins and made only for zones in view at `ZONE_FROM`. There's no
  `OnUpdate`. A redraw happens only on a change.
- Planning runs in a coroutine, about 4 ms a frame, and never in combat. A whole tour is at most
  549 places in 43 zones. Level 3 runs per zone, so no step works on more than 27
  points.
- The queue's only per-frame cost is TomTom's own distance check (0.1 s) on the single stop
  shown.
- `CRITERIA_UPDATE` is throttled to once a second, and reads only the zones whose achievements it
  could touch.
- `perf.py` gets a case: places on, names drawn in a fully unexplored continent at `ZONE_FROM`,
  held to the zone-peak budget in `docs/performance.md`.

### 3.7 Tests

Offline, in `tools/offline-test`:

- `explore.py`, extended: every piece has a criteria ID, and that ID belongs to its achievement.
  A fake `GetAchievementCriteriaInfoByID` marking a criterion done hides its piece, its name and
  its waypoint. Another character's criterion doesn't.
- `tour.py`, new. It uses a fixed set of places and a fake TomTom (AddWaypoint, distance
  callbacks, Suppress/Release, the events) and checks:
  - the tour is deterministic;
  - it's never worse than nearest neighbour;
  - it crosses continents once;
  - a `travel` stop comes before each flight and sailing;
  - the queue advances on explored and on yards, skips on `WaypointRemoved`, and pauses on
    `ArrowTargetChanged`;
  - `setclosest` is released when the tour stops;
  - nothing advances in combat;
  - a `/reload` restores the stop in hand.
- `waypoint.py`: a left-click on a place calls `TrackPoint` with its name. Shift-click adds to the
  queue. Ctrl, Alt and right-click don't change.
- `lint.py`, and the full list in AGENTS.md, plus the first eight with `OPENMAP_CLIENT=retail`.
  There, the option must not exist.
- `tools/map-preview/render.py`: before and after images of the names in two zones.

In game (these can't be checked offline):

- the criteria API answers on Forever (3.1);
- names don't crowd at `ZONE_FROM`;
- a tour across both continents for a fresh character, and for one who has half explored;
- TomTom's arrow follows the queue, with `setclosest` left on in TomTom's own settings.

## 4. Questions for the maintainer

Each question lists its options with the recommendation first and the cost of each.

**1. Where does it live?**
- a. **(Recommended)** A module of OpenMap: extend "Show places to explore" and add `Map/Tour.lua`.
  The data, outlines, waypoint path, flight network and sailings are all already here. Cost: it
  only helps players who use OpenMap's map. It goes through OpenMap's review and release (and
  this fork is 93 commits behind upstream). It stays MIT, so no GPL code can be used.
- b. A new addon on OpenMap's API (`docs/api.md`), with Blizzard's map as a fallback. Cost: it has
  to copy or depend on OpenMap's Explore data and pipeline. That's a second codebase, and the
  outlines on Blizzard's map would be new work.
- c. No build: install leSubZones + ExplorerForever + AzerothWaypoint. Cost: none to build, but
  it's three GPL addons with overlapping windows and arrows, the route stays inside one zone,
  and nothing says where to start.
- d. Contribute the cross-zone route to ExplorerForever (GPL-3.0). Cost: someone else's codebase
  and roadmap, and nothing of it can come back into OpenMap.

**2. Where do the implementation PRs go?**
- a. **(Recommended)** Upstream, openmap-world/openmap (from this fork), where "Show places to
  explore" and its open bugs are. Cost: the upstream maintainer's review and release timing.
- b. This fork only. Cost: it drifts further from upstream (already 93 commits behind), and
  upstream players never get it.

**3. What does a missing place look like?**
- a. **(Recommended)** Today's gold outline plus the place's name. Cost: font strings per zone in
  view. Small, and pooled.
- b. Outline, name and a faint gold wash inside. Cost: the ground as triangles or squares
  (hundreds of regions a zone, more draw time), and a step away from the plain vanilla look.
- c. Name only, no outline. Cost: you lose where the ground that explores it ends.

**4. What decides "explored"?**
- a. **(Recommended)** The achievement criterion first, then the achievement, then today's map
  test (3.1). Cost: it needs an in-game check that Forever's criteria API answers per character.
  It should fix the class of "explored but still listed" bugs.
- b. Today's map test only. Cost: nothing new, but those bugs stay.

**5. What does a click on a place do?**
- a. **(Recommended)** Left-click follows it (TomTom + the game's waypoint). Shift-click adds it to
  the tour. Cost: Shift-click is a new meaning on the map.
- b. Left-click opens a small menu (Follow, Add to tour, Skip). Cost: an extra click every time.

**6. When you remove the tour's stop from TomTom yourself:**
- a. **(Recommended)** Skip it and go on to the next. Cost: an accidental removal skips a place,
  though Re-plan brings it back.
- b. Pause the tour until you press Resume. Cost: an extra step whenever you meant to skip.

**7. What does the route count as travel?**
- a. **(Recommended)** Walking at your speed, learned flight paths with your measured times, and
  your faction's boats and zeppelins. Cost: it doesn't use the hearthstone or portals, so it
  can miss a faster jump.
- b. As a, plus the hearthstone (when off cooldown) and unlearned flight masters on the way.
  Cost: more cases to get right and to test, and the hearthstone's cooldown has to be read live.
- c. Use Shortest Path Forever's API for each leg when it's installed. Cost: an optional GPL
  dependency whose costs we don't control, and planning gets slow (one query a leg, hundreds of
  legs).
- d. Straight-line distance only. Cost: simplest, but it walks you across a continent past a
  flight master.

**8. Zones above your level:**
- a. **(Recommended)** Put them later: an extra cost when a zone's lowest level is more than 3
  above yours. They're still listed. Cost: one more constant to tune.
- b. Ignore levels. Cost: a level 20 character gets routed through Searing Gorge.
- c. Leave them out of the tour until you're in range. Cost: a tour that's never "complete" until
  you've levelled.

**9. How far does a tour reach?**
- a. **(Recommended)** Everything you're missing: the continent you're on, then the other. Cost:
  the full planner (3.5, all three levels).
- b. The continent you're on only. Cost: you start a second tour by hand after the crossing.
- c. One zone at a time, like ExplorerForever. Cost: no "where to start", and no order across
  zones. That's most of what was asked.

**10. The general "stop A, B, C" queue in TomTom:**
- a. **(Recommended)** Also offer it for OpenMap's pins: "Follow in order" in the Pins list, on
  the same queue (`point` stops at TomTom's arrival distance). Cost: one more feature in Pins.lua
  and its tests.
- b. Exploration tours only. Cost: for any other list, install AzerothWaypoint.
- c. Don't build a queue at all. Install AzerothWaypoint and send its queue the places. Cost: a
  GPL dependency, and the tour can't advance on "explored".
