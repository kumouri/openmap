"""The tour's planner (Map/TourPlan.lua) in Lua 5.1, with Tour.lua's queue and Flights.lua's and Routes.lua's own
code, on a small made-up world (and once on the whole of WoW Forever's places): python -P tools/offline-test/tourplan.py.

A leg costs the cheapest of walking, flying between learned flight masters, your faction's boats and the hearthstone
(off cooldown, bind point matched, once); unlearned flight masters on the way are learned and flown from after; the
plan is the same each time, never worse than nearest neighbour alone, crosses continents once, and puts a travel stop
before each flight, sailing, hearthstone and flight path to learn; a leg through a zone more than 3 levels up warns
(flown over: not), and the order is as without levels. It runs a few ms a frame and never in a fight. And re-planning
while an explore tour runs: a place explored out of order, landing somewhere unplanned, 300 yards off for 20 s, and
Re-plan bringing the skipped places back.
"""
from pathlib import Path
import random
import re
import statistics
import sys
import unittest

from lupa.lua51 import LuaRuntime

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tour  # noqa: E402  (its stubbed client, the queue's own)

ROOT = Path(__file__).resolve().parents[2] / "OpenMap"
DATA = ROOT / "Data" / "Forever"
PLAN = (ROOT / "Map" / "TourPlan.lua").read_text(encoding="utf-8")
FLIGHTS = (ROOT / "Map" / "Flights.lua").read_text(encoding="utf-8")
ROUTES = (ROOT / "Map" / "Routes.lua").read_text(encoding="utf-8")

# a made-up world: each zone a box of yards on its continent (map x along world X, y along world Y)
STUB = r"""
tinsert, tremove, wipe = table.insert, table.remove, function(t) for k in pairs(t) do t[k] = nil end return t end
bit = { band = function(a, b)
	local r, k = 0, 1
	while a > 0 and b > 0 do
		if a % 2 == 1 and b % 2 == 1 then r = r + k end
		a, b, k = math.floor(a / 2), math.floor(b / 2), k * 2
	end
	return r
end }
function debugprofilestop() return os.clock() * 1000 end
faction, class, level, mounted, speed = "Alliance", "WARRIOR", 20, false, 14
function UnitFactionGroup() return faction end
function UnitClass() return "Warrior", class end
function UnitLevel() return level end
function IsMounted() return mounted end
function GetUnitSpeed() return 0, speed, speed, 4.7 end
stones, cooldown, bindName = 1, { 0, 0 }, nil
function GetItemCount(id) return id == 6948 and stones or 0 end
C_Container = { GetItemCooldown = function(id) return cooldown[1], cooldown[2], 1 end }
function GetBindLocation() return bindName end

CONT_MAP = { [0] = 1415, [1] = 1414 }
function C_Map.GetWorldPosFromMapPos(mapID, pos)
	local z = BOXES[mapID]
	if not z then return end
	return z[1], CreateVector2D(z[2] + pos.x * (z[4] - z[2]), z[3] + pos.y * (z[5] - z[3]))
end
function C_Map.GetMapPosFromWorldPos(c, vec, mapID)
	local z = BOXES[mapID]
	if not z or z[1] ~= c then return end
	return mapID, CreateVector2D((vec.x - z[2]) / (z[4] - z[2]), (vec.y - z[3]) / (z[5] - z[3]))
end
function C_Map.GetMapInfoAtPosition(mapID, x, y)
	local c = BOXES[mapID]
	if not c then return end
	local wx, wy = c[2] + x * (c[4] - c[2]), c[3] + y * (c[5] - c[3])
	local best, area
	for _, id in ipairs(ZONES) do
		local z = BOXES[id]
		if z[1] == c[1] and wx >= z[2] and wx <= z[4] and wy >= z[3] and wy <= z[5] then
			local a = (z[4] - z[2]) * (z[5] - z[3])
			if not area or a < area then best, area = id, a end
		end
	end
	return best and { mapID = best }
end
function C_Map.GetMapInfo(mapID)
	local z = BOXES[mapID]
	return { mapID = mapID, name = NAMES[mapID] or ("Zone " .. mapID), parentMapID = z and CONT_MAP[z[1]] ~= mapID and CONT_MAP[z[1]] or 947 }
end
AREAS = {}
function C_Map.GetAreaInfo(id) return AREAS[id] end
EXPLORED_AT = {}
C_MapExplorationInfo = { GetExploredAreaIDsAtPosition = function(mapID, pos)
	for _, e in ipairs(EXPLORED_AT) do
		if e.map == mapID and math.abs(e.x - pos.x) < 0.02 and math.abs(e.y - pos.y) < 0.02 then return { e.area } end
	end
	return {}
end }

-- the game's places left, as Explore.lua answers
PLACES = {}
function ExplorePlaces(filter)
	local out = {}
	for _, p in ipairs(PLACES) do
		if not explored[p.key] and (not filter or filter.maps[p.mapID]) then out[#out + 1] = p end
	end
	return out
end

function LoadPlanner()
	ns.MapStitch = { viewHooks = {} }
	mod.defaults = mod.defaults or {}
	mod.db.flightTimes = mod.db.flightTimes or {}
	mod.ExplorePlaces = ExplorePlaces
	function mod.ExploreDone(m, key) return explored[key] == true end
	assert(loadstring(FLIGHTS_SRC, "Flights.lua"))("OpenMap", ns)
	assert(loadstring(ROUTES_SRC, "Routes.lua"))("OpenMap", ns)
	assert(loadstring(PLAN_SRC, "TourPlan.lua"))("OpenMap", ns)
end

-- one frame: the timers due now, then the clock on
function Frame()
	local due = {}
	for _, t in ipairs(TIMERS) do
		if not t.cancelled and not t.done and t.at <= NOW then due[#due + 1] = t end
	end
	for _, t in ipairs(due) do
		t.fn(t)
		if t.every and not t.cancelled then t.at = NOW + t.every else t.done = true end
	end
	NOW = NOW + 0.016
end

function PlanNow(places, opts, frames)
	local got
	local h = mod.TourPlan(places, opts, function(stops, overview, legs) got = { stops = stops, overview = overview, legs = legs } end)
	for _ = 1, frames or 20000 do
		if got then break end
		Frame()
	end
	return got, h
end

function Titles(stops)
	local out = {}
	for i, s in ipairs(stops) do out[i] = s.kind .. ":" .. (s.piece or s.title or "") end
	return table.concat(out, "|")
end
"""

# the small world: Elwynn, Westfall, Searing Gorge (high), Loch Modan in a row; Durotar and the Barrens over the sea
SMALL = r"""
BOXES = {
	[1415] = { 0, 0, 0, 12000, 3000 }, [1414] = { 1, 0, 0, 6000, 3000 },
	[1429] = { 0, 0, 0, 3000, 3000 }, [1436] = { 0, 3000, 0, 6000, 3000 }, [1427] = { 0, 6000, 0, 9000, 3000 },
	[1432] = { 0, 9000, 0, 12000, 3000 }, [1411] = { 1, 0, 0, 3000, 3000 }, [1413] = { 1, 3000, 0, 6000, 3000 },
}
ZONES = { 1411, 1413, 1427, 1429, 1432, 1436 }
NAMES = { [1429] = "Elwynn Forest", [1436] = "Westfall", [1427] = "Searing Gorge", [1432] = "Loch Modan",
	[1411] = "Durotar", [1413] = "The Barrens", [1415] = "Eastern Kingdoms", [1414] = "Kalimdor" }
ns.MapLevels = { [1429] = { 1, 10 }, [1436] = { 10, 20 }, [1427] = { 45, 50 }, [1432] = { 10, 20 },
	[1411] = { 1, 10 }, [1413] = { 10, 25 } }
ns.MapFlights = {
	nodes = {
		[1] = { "Goldshire, Elwynn", 0, 1500, 1500, 1 },
		[2] = { "Thelsamar, Loch Modan", 0, 10500, 1500, 1 },
		[3] = { "Sentinel Hill, Westfall", 0, 4500, 1500, 1 },
		[4] = { "Razor Hill, Durotar", 1, 1500, 1500, 2 },
		[5] = { "Crossroads, The Barrens", 1, 4500, 1500, 3 },
		[6] = { "Flame Crest, Searing Gorge", 0, 7500, 1500, 2 },
	},
	paths = {
		{ 1, 2, 9000, 0, {} }, { 2, 1, 9000, 0, {} }, { 3, 2, 6000, 0, {} }, { 2, 3, 6000, 0, {} },
		{ 1, 3, 3000, 0, {} }, { 3, 1, 3000, 0, {} }, { 4, 5, 3000, 0, {} }, { 5, 4, 3000, 0, {} },
	},
}
ns.MapPlaces = {
	transports = {
		{ "boat", "Loch - Barrens", 0, 11800, 2900, 1, 3200, 100 },
		{ "boat", "Loch - Barrens", 1, 3200, 100, 0, 11800, 2900 },
		{ "zeppelin", "Elwynn - Durotar", 0, 200, 100, 1, 2800, 2900 },
		{ "zeppelin", "Elwynn - Durotar", 1, 2800, 2900, 0, 200, 100 },
	},
	sailings = {
		{ "boat", "Loch - Barrens", { { 0, { 11800, 2900, 11900, 2990 } }, { 1, { 3100, 10, 3200, 100 } } } },
		{ "zeppelin", "Elwynn - Durotar", { { 0, { 200, 100, 100, 10 } }, { 1, { 2900, 2990, 2800, 2900 } } } },
	},
}
AREAS = { [12] = "Elwynn Forest", [87] = "Goldshire", [38] = "Loch Modan" }
"""


def lua_val(v):
    if v is None: return "nil"
    if isinstance(v, bool): return "true" if v else "false"
    if isinstance(v, (int, float)): return repr(v)
    if isinstance(v, str): return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(v, (list, tuple)): return "{" + ",".join(lua_val(x) for x in v) + "}"
    if isinstance(v, dict): return "{" + ",".join("[%s]=%s" % (lua_val(k), lua_val(x)) for k, x in v.items()) + "}"
    raise TypeError(v)


def places_lua(places):
    return "{" + ",".join("{ mapID = %d, key = %s, x = %r, y = %r, name = %s }" % (m, lua_val(k), x, y, lua_val(k))
                          for m, k, x, y in places) + "}"


def scattered(seed, zones, per):
    rnd = random.Random(seed)
    out = []
    for m in zones:
        for i in range(per):
            out.append((m, "%d-%d" % (m, i), round(rnd.uniform(0.05, 0.95), 3), round(rnd.uniform(0.05, 0.95), 3)))
    return out


class Base(unittest.TestCase):
    world = SMALL

    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute(tour.STUB)
        g = self.lua.globals()
        g.TOUR_SRC, g.PLAN_SRC, g.FLIGHTS_SRC, g.ROUTES_SRC = tour.TOUR, PLAN, FLIGHTS, ROUTES
        self.lua.execute(tour.SAFE)
        self.lua.execute("NewMod() NewTomTom() LoadTour()")
        self.lua.execute(STUB)
        self.prepare()
        self.lua.execute("LoadPlanner() Fire('PLAYER_LOGIN')")

    def prepare(self):
        self.lua.execute(self.world)

    def run_lua(self, code):
        self.lua.execute(code)

    def eval(self, code):
        return self.lua.eval(code)

    def at(self, mapID, x, y):
        self.run_lua("player = { map = %d, x = %r, y = %r }" % (mapID, x, y))

    def learned(self, *names):
        self.run_lua("mod.char.flightsKnown = { %s }" % ", ".join('[%s] = true' % lua_val(n) for n in names))

    def plan(self, places, opts="nil"):
        got, h = self.eval("PlanNow(%s, %s)" % (places_lua(places) if not isinstance(places, str) else places, opts))
        self.assertIsNotNone(got, "the plan never finished")
        return got, h

    def stops(self, got):
        return [got["stops"][i] for i in range(1, len(got["stops"]) + 1)]

    def titles(self, got):
        return [s.title for s in self.stops(got)]

    def pieces(self, got):
        return [s.piece for s in self.stops(got) if s.kind == "explore"]


class CostTests(Base):
    def test_nothing_made_or_handled_until_asked(self):
        self.assertEqual(self.eval("Handled()"), "")
        self.assertEqual(self.eval("Tickers()"), 0)

    def test_deterministic(self):
        self.at(1429, 0.5, 0.5)
        pl = scattered(1, (1429, 1436, 1432, 1411, 1413), 6)
        a, _ = self.plan(pl)
        b, _ = self.plan(pl)
        c, _ = self.plan(list(reversed(pl)))
        self.assertEqual(self.eval("Titles")(a["stops"]), self.eval("Titles")(b["stops"]))
        self.assertEqual(self.eval("Titles")(a["stops"]), self.eval("Titles")(c["stops"]))
        self.assertEqual(a["overview"].seconds, c["overview"].seconds)

    def test_never_worse_than_nearest_neighbour(self):
        self.learned("Goldshire, Elwynn", "Thelsamar, Loch Modan")
        for seed in range(6):
            self.at(1429 if seed % 2 else 1432, 0.3, 0.6)
            pl = scattered(seed, (1429, 1436, 1427, 1432, 1411, 1413), 3 + seed)
            best, _ = self.plan(pl)
            nn, _ = self.plan(pl, "{ nn = true }")
            self.assertLessEqual(best["overview"].seconds, nn["overview"].seconds, seed)
            self.assertEqual(sorted(self.pieces(best)), sorted(p[1] for p in pl))

    def test_one_zone_walking_beats_plain_nearest_neighbour(self):
        # (one zone, no flight learned: walking only, so nearest neighbour by yards is the same measure)
        self.at(1436, 0.1, 0.1)
        pl = scattered(7, (1436,), 20)
        got, _ = self.plan(pl)
        pts = {k: (3000 + x * 3000, y * 3000) for _, k, x, y in pl}
        cur, left, yards = (3300, 300), set(pts), 0.0
        while left:
            k = min(sorted(left), key=lambda k: (pts[k][0] - cur[0]) ** 2 + (pts[k][1] - cur[1]) ** 2)
            yards += ((pts[k][0] - cur[0]) ** 2 + (pts[k][1] - cur[1]) ** 2) ** 0.5
            cur = pts[k]
            left.remove(k)
        self.assertLessEqual(got["overview"].seconds, round(yards * 1.3 / 7) + 1)
        self.assertEqual(len(self.pieces(got)), 20)

    def test_crosses_continents_once(self):
        self.at(1429, 0.5, 0.5)
        pl = scattered(3, (1429, 1436, 1432, 1411, 1413), 5)
        got, _ = self.plan(pl)
        conts = [0 if s.map in (1429, 1436, 1427, 1432) else 1 for s in self.stops(got) if s.kind == "explore"]
        self.assertEqual(sum(1 for a, b in zip(conts, conts[1:]) if a != b), 1)
        self.assertEqual(conts[0], 0)                                # (yours first)
        sails = [t for t in self.titles(got) if t.startswith("Take the")]
        self.assertEqual(sails, ["Take the boat at Loch Modan to The Barrens"])
        ov = got["overview"]
        self.assertEqual(ov.places, 25)
        self.assertEqual(sum(ov.zones[i].places for i in range(1, len(ov.zones) + 1)), 25)
        self.assertEqual(sorted(ov.zones[i].mapID for i in range(len(ov.zones) - 1, len(ov.zones) + 1)), [1411, 1413])

    def test_only_your_factions_boats(self):
        self.at(1429, 0.5, 0.5)
        pl = scattered(4, (1411,), 3)
        got, _ = self.plan(pl)
        self.assertIn("Take the boat at Loch Modan to The Barrens", self.titles(got))
        self.run_lua("faction = 'Horde'")
        got, _ = self.plan(pl)
        t = self.titles(got)
        self.assertIn("Take the zeppelin at Elwynn Forest to Durotar", t)
        self.assertFalse(any("boat" in x for x in t))
        self.assertTrue(got["overview"].first.startswith("Take the zeppelin to Durotar, then Durotar: 3 places"))

    def test_a_travel_stop_before_each_flight(self):
        self.learned("Goldshire, Elwynn", "Thelsamar, Loch Modan")
        self.at(1429, 0.5, 0.5)
        got, _ = self.plan([(1432, "l1", 0.5, 0.6), (1432, "l2", 0.6, 0.6)])
        s = self.stops(got)
        self.assertEqual((s[0].kind, s[0].title, s[0].yards), ("travel", "Fly from Goldshire to Thelsamar", 20))
        self.assertEqual((s[0].map, round(s[0].x, 3), round(s[0].y, 3)), (1429, 0.5, 0.5))   # (at the flight master)
        self.assertEqual([x.kind for x in s[1:]], ["explore", "explore"])
        self.assertEqual(got["overview"].first, "Fly to Thelsamar, then Loch Modan: 2 places")
        # (flown over Searing Gorge, a level 20 doesn't go through it: no warning)
        self.assertEqual([x.warn for x in s], [None, None, None])
        self.assertEqual(len(got["overview"].warnings), 0)
        # walking is dearer: about 9000 yards at 7 yd/s and 1.3, against 300 s flown
        self.assertLess(got["overview"].seconds, 600)

    def test_walked_through_a_high_zone_warns_and_the_order_stays(self):
        self.at(1436, 0.9, 0.5)
        pl = scattered(5, (1436, 1432), 4)
        low, _ = self.plan(pl)
        warned = [s for s in self.stops(low) if s.warn]
        self.assertTrue(warned)
        self.assertEqual(warned[0].warn, "Through Searing Gorge, level 45-50")
        self.assertEqual(warned[0].map, 1432)                        # (the leg that crosses it: into Loch Modan)
        self.assertEqual(list(low["overview"].warnings.values()), ["Through Searing Gorge, level 45-50"])
        self.run_lua("level = 60")
        high, _ = self.plan(pl)
        self.assertEqual(self.eval("Titles")(low["stops"]), self.eval("Titles")(high["stops"]))
        self.assertFalse(any(s.warn for s in self.stops(high)))
        # (in Searing Gorge itself: its places warn as they're its ground)
        self.run_lua("level = 20")
        got, _ = self.plan([(1427, "g1", 0.5, 0.5)])
        self.assertEqual(self.stops(got)[-1].warn, "Through Searing Gorge, level 45-50")

    def test_unlearned_flight_master_on_the_way_learned_then_flown_from(self):
        self.learned("Thelsamar, Loch Modan")
        self.at(1429, 0.9, 0.5)
        got, _ = self.plan([(1436, "w1", 0.55, 0.52), (1432, "l1", 0.5, 0.6), (1432, "l2", 0.6, 0.6)])
        t = self.titles(got)
        self.assertEqual(t[0], "Learn the flight path at Sentinel Hill")
        s = self.stops(got)
        self.assertEqual((s[0].kind, s[0].map, s[0].yards), ("travel", 1436, 15))
        self.assertEqual(s[1].piece, "w1")
        self.assertEqual(t[2], "Fly from Sentinel Hill to Thelsamar")
        self.assertEqual(self.pieces(got), ["w1", "l1", "l2"])
        # (an unlearned one far off the way: not)
        self.learned("Thelsamar, Loch Modan", "Sentinel Hill, Westfall")
        got, _ = self.plan([(1436, "w1", 0.55, 0.95)])
        self.assertNotIn("Learn the flight path at Goldshire", self.titles(got))


class HearthTests(Base):
    # you in Loch Modan, the places in Elwynn: 10000 yards walked, or 40 s by the hearthstone
    PL = [(1429, "e1", 0.4, 0.5), (1429, "e2", 0.3, 0.6), (1429, "e3", 0.6, 0.4)]

    def setUp(self):
        super().setUp()
        self.at(1432, 0.9, 0.5)
        self.run_lua("bindName = 'Goldshire' mod.char.hearthstone = { name = 'Goldshire', map = 1429, x = 0.5, y = 0.5 }")

    def count(self, got):
        return self.titles(got).count("Use your hearthstone")

    def test_used_once_off_cooldown(self):
        got, _ = self.plan(self.PL)
        self.assertEqual(self.count(got), 1)
        s = self.stops(got)
        self.assertEqual((s[0].kind, s[0].map, s[0].x, s[0].y, s[0].yards), ("travel", 1429, 0.5, 0.5, 60))
        self.assertEqual(got["overview"].first, "Use your hearthstone, then Elwynn Forest: 3 places")
        self.assertLess(got["overview"].seconds, 400)
        # (at most once, places at both ends of the world)
        got, _ = self.plan(scattered(9, (1429, 1432, 1411), 4))
        self.assertLessEqual(self.count(got), 1)

    def test_not_on_cooldown_nor_without_one(self):
        self.run_lua("cooldown = { GetTime() - 60, 3600 }")
        got, _ = self.plan(self.PL)
        self.assertEqual(self.count(got), 0)
        self.assertGreater(got["overview"].seconds, 1500)
        self.run_lua("cooldown = { GetTime() - 4000, 3600 }")        # (its cooldown over)
        self.assertEqual(self.count(self.plan(self.PL)[0]), 1)
        self.run_lua("stones = 0")
        self.assertEqual(self.count(self.plan(self.PL)[0]), 0)

    def test_bind_point_unmatched_not_counted(self):
        self.run_lua("bindName = 'Thelsamar'")                       # (the inn noted was another town's)
        self.assertEqual(self.count(self.plan(self.PL)[0]), 0)

    def test_bind_point_from_the_innkeeper(self):
        # (not noted as you bound: GetBindLocation's town found by its innkeeper in Questie's database)
        self.run_lua("""
            mod.char.hearthstone = nil
            EXPLORED_AT = { { map = 1429, x = 0.5, y = 0.5, area = 87 } }
            local npcs = {
                [295] = { npcFlags = 2 + 128, friendlyToFaction = "AH", spawns = { [12] = { { 50, 50 } } } },
                [300] = { npcFlags = 128, friendlyToFaction = "H", spawns = { [12] = { { 52, 50 } } } },
                [310] = { npcFlags = 2, friendlyToFaction = "A", spawns = { [12] = { { 50, 50 } } } },
            }
            QDB = { npcFlags = { INNKEEPER = 128 }, NPCPointers = { [295] = 1, [300] = 1, [310] = 1 },
                QueryNPCSingle = function(id, f) return npcs[id] and npcs[id][f] end }
            ZoneDB = { GetUiMapIdByAreaId = function(_, area) return area == 12 and 1429 or nil end }
            function mod.TownsfolkDB() return QDB, ZoneDB end
        """)
        got, _ = self.plan(self.PL)
        self.assertEqual(self.count(got), 1)
        self.assertEqual((self.stops(got)[0].map, self.stops(got)[0].x, self.stops(got)[0].y), (1429, 0.5, 0.5))
        # (no innkeeper there: not counted)
        self.run_lua("bindName = 'Lakeshire'")
        self.assertEqual(self.count(self.plan(self.PL)[0]), 0)


class FrameTests(Base):
    def test_never_in_a_fight(self):
        self.at(1429, 0.5, 0.5)
        self.run_lua("fight = true")
        got, h = self.eval("PlanNow(%s, nil, 200)" % places_lua(scattered(2, (1429,), 5)))
        self.assertIsNone(got)
        self.assertEqual(h.frames, 0)
        self.assertIn("PLAYER_REGEN_ENABLED", self.eval("Handled()"))
        self.run_lua("fight = false Fire('PLAYER_REGEN_ENABLED') for _ = 1, 50 do Frame() end")
        self.assertTrue(h.done)
        self.assertNotIn("PLAYER_REGEN_ENABLED", self.eval("Handled()"))

    def test_cancelled(self):
        self.at(1429, 0.5, 0.5)
        got, h = self.eval("PlanNow(%s, nil, 0)" % places_lua(scattered(2, (1429,), 5)))
        h.Cancel(h)
        self.run_lua("for _ = 1, 20 do Frame() end")
        self.assertFalse(h.done)

    def test_a_big_plan_takes_several_frames(self):
        self.learned("Goldshire, Elwynn", "Thelsamar, Loch Modan")
        self.at(1429, 0.5, 0.5)
        pl = scattered(11, (1429, 1436, 1427, 1432, 1411, 1413), 27)
        got, h = self.plan(pl)
        self.assertGreater(h.frames, 1)
        self.assertEqual(len(self.pieces(got)), len(pl))

    def test_empty(self):
        got, _ = self.plan([])
        self.assertEqual(got["overview"].places, 0)
        self.assertEqual(got["overview"].first, "No places left to explore.")


class ReplanTests(Base):
    def start(self, places, info="{ from = 'explore', scope = 'custom' }"):
        self.run_lua("PLACES = %s" % places_lua(places))
        got, _ = self.plan("PLACES")
        self.lua.globals().GOT = got["stops"]
        self.run_lua("mod.TourSet(GOT, %s) mod.TourStart()" % info)
        return got

    def state(self):
        return self.eval("mod.TourState()")

    def left(self):
        st = self.state()
        return [st.stops[i].piece for i in range(st.index, len(st.stops) + 1) if st.stops[i].kind == "explore"]

    def settle(self, seconds=2):
        self.run_lua("Wait(%r) for _ = 1, 400 do Frame() end" % seconds)

    def test_only_explore_tours(self):
        self.run_lua("mod.TourSet({ { kind = 'point', map = 1429, x = 0.1, y = 0.1 } }, { from = 'pins' }) mod.TourStart()")
        self.assertFalse(self.eval("mod.TourReplan()"))
        self.assertEqual(self.eval("Tickers()"), 0)                  # (Tour.lua's own only without TomTom: none here)

    def test_watched_only_while_it_runs(self):
        self.at(1429, 0.1, 0.1)
        self.start(scattered(1, (1429,), 4))
        owners = "local n = 0 for _ in pairs(handlers.CRITERIA_UPDATE or {}) do n = n + 1 end return n"
        self.assertEqual(self.lua.execute(owners), 2)                # (Tour.lua's, and the planner's)
        self.assertGreaterEqual(self.eval("Tickers()"), 1)
        self.run_lua("mod.TourStop()")
        self.assertEqual(self.eval("Handled()"), "")
        self.assertEqual(self.eval("Tickers()"), 0)

    def test_explored_out_of_order_dropped_and_its_zone_planned_again(self):
        self.at(1429, 0.05, 0.05)
        pl = scattered(2, (1429, 1436), 5)
        self.start(pl)
        before = self.left()
        later = before[3]                                            # (a place further on, in Elwynn)
        self.assertTrue(later.startswith("1429"))
        self.run_lua("explored[%s] = true Fire('MAP_EXPLORATION_UPDATED')" % lua_val(later))
        self.settle()
        after = self.left()
        self.assertNotIn(later, after)
        self.assertEqual(sorted(after), sorted(p for p in before if p != later))
        self.assertTrue(self.state().running)
        self.assertEqual(self.state().info["from"], "explore")
        # (the next zone's places as they were)
        self.assertEqual([p for p in after if p.startswith("1436")], [p for p in before if p.startswith("1436")])

    def test_landing_somewhere_unplanned(self):
        self.at(1429, 0.05, 0.05)
        self.start(scattered(3, (1429, 1432), 4))
        first = self.left()
        self.run_lua("taxi = true Wait(6)")
        self.at(1432, 0.5, 0.5)                                      # (flown to Loch Modan instead)
        self.run_lua("taxi = false Fire('PLAYER_CONTROL_GAINED')")
        self.settle()
        now = self.left()
        self.assertEqual(sorted(now), sorted(first))
        self.assertTrue(now[0].startswith("1432"))                   # (from where you are: Loch Modan's first)
        self.assertTrue(any("Off the planned route" in p for p in self.eval("printed").values()))

    def test_far_off_the_leg_for_20_seconds(self):
        self.at(1429, 0.05, 0.05)
        self.start([(1429, "a", 0.1, 0.1), (1429, "b", 0.9, 0.1), (1432, "c", 0.5, 0.5)])
        self.assertEqual(self.left(), ["a", "b", "c"])
        self.at(1432, 0.6, 0.5)                                      # (walked off, a long way)
        self.run_lua("Wait(12)")
        self.assertEqual(self.left(), ["a", "b", "c"])               # (not yet: 20 s off)
        self.run_lua("Wait(14) for _ = 1, 400 do Frame() end")
        self.assertEqual(self.left()[0], "c")
        # (on the leg: nothing)
        printed = len(self.eval("printed"))
        self.at(1432, 0.52, 0.5)
        self.run_lua("Wait(40)")
        self.assertEqual(len(self.eval("printed")), printed)

    def test_replan_brings_the_skipped_back(self):
        self.at(1429, 0.05, 0.05)
        pl = scattered(6, (1429,), 4)
        self.start(pl)
        skipped = self.left()[0]
        self.run_lua("mod.TourSkip()")
        self.assertNotIn(skipped, self.left())
        self.assertTrue(self.eval("mod.TourReplan()"))
        self.settle(0.1)
        self.assertEqual(sorted(self.left()), sorted(p[1] for p in pl))
        self.assertTrue(self.state().running)
        self.assertEqual(len(self.state().skipped), 0)

    def test_replan_brings_the_scopes_places_back(self):
        # (the picker's scope kept in info: its zones' places, the ones not in the tour too)
        self.at(1429, 0.05, 0.05)
        pl = scattered(6, (1429, 1436), 3)
        self.run_lua("PLACES = %s" % places_lua(pl))
        self.lua.globals().GOT = self.plan(places_lua(pl[:2]))[0]["stops"]
        self.run_lua("mod.TourSet(GOT, { from = 'explore', scope = 'zone', maps = '1429' }) mod.TourStart()")
        self.eval("mod.TourReplan()")
        self.settle(0.1)
        self.assertEqual(sorted(self.left()), sorted(p[1] for p in pl if p[0] == 1429))


# the whole of WoW Forever's places, on zones placed round their flight masters (the game's map isn't offline)
HAND = {  # (zones with no flight master named for them: a middle of about where they are, yards)
    1416: (0, 600, -400), 1430: (0, -10700, -1900), 1427: (0, -6700, -1200), 1428: (0, -8000, -1500),
    1435: (0, -10400, -3300), 1422: (0, 1200, -1400), 1423: (0, 2200, -4500), 1449: (1, -7000, -1100),
    1451: (1, -7000, 1200), 2482: (1, 4800, -3000), 2652: (1, -3800, 1500), 2548: (0, -8500, -5500),
}


def whole_world():
    lua = LuaRuntime(unpack_returned_tuples=True)
    lua.execute("ns = {}")
    load = lua.eval("function(src, name) return assert(loadstring(src, name)) end")
    for name in ("Explore.lua", "FlightData.lua", "Places.lua", "Levels.lua"):
        load((DATA / name).read_text(encoding="utf-8"), name)("OpenMap", lua.eval("ns"))
    ns = lua.eval("ns")
    names = {int(m): n for m, n in re.findall(r"\[(\d+)\] = \{ \d+, \d+ \},\s+-- ([^(\n]+)", (DATA / "Levels.lua").read_text(encoding="utf-8"))}
    names = {k: v.strip() for k, v in names.items()}
    ach = ns.MapExplore.achievements
    zones = {}
    for a in ach.values():
        zones[a[1]] = a[2]
    nodes = ns.MapFlights.nodes
    boxes, out = {}, []
    for mapID in sorted(zones):
        name = names.get(mapID, "")
        hits = []
        for _, n in nodes.items():
            part = n[1].split(", ")[-1]
            if name and (name.startswith(part) or part.startswith(name)):
                hits.append((n[2], n[3], n[4]))
        if hits:
            c = max(set(h[0] for h in hits), key=[h[0] for h in hits].count)
            pts = [h for h in hits if h[0] == c]
            cx, cy = sum(h[1] for h in pts) / len(pts), sum(h[2] for h in pts) / len(pts)
        else:
            c, cx, cy = HAND[mapID]
        boxes[mapID] = (c, cx - 1800, cy - 1800, cx + 1800, cy + 1800)
        names.setdefault(mapID, "Zone %d" % mapID)
        pieces = ns.MapExplore.pieces[zones[mapID]]
        for key in sorted(pieces.keys()):
            p = pieces[key]
            out.append((mapID, key, float(p[3]), float(p[4])))
    boxes[1415] = (0, -16000, -7000, 5000, 3500)
    boxes[1414] = (1, -9000, -6000, 10000, 4500)
    return boxes, names, out


class WholeWorldTests(Base):
    def setUp(self):
        boxes, names, self.places = whole_world()
        self.world = "BOXES = %s ZONES = %s NAMES = %s" % (
            lua_val({k: list(v) for k, v in boxes.items()}), lua_val(sorted(k for k in boxes if k not in (1414, 1415))), lua_val(names))
        super().setUp()
        self.run_lua("level = 12")
        self.learned("Stormwind, Elwynn", "Ironforge, Dun Morogh", "Sentinel Hill, Westfall", "Menethil Harbor, Wetlands",
                     "Thelsamar, Loch Modan", "Auberdine, Darkshore", "Rut'theran Village, Teldrassil")
        self.run_lua("bindName = 'Goldshire' mod.char.hearthstone = { name = 'Goldshire', map = 1429, x = 0.42, y = 0.65 }")
        self.at(1429, 0.42, 0.65)

    def prepare(self):
        self.lua.execute(self.world)
        load = self.eval("function(src, name) return assert(loadstring(src, name)) end")
        for name in ("FlightData.lua", "Places.lua", "Levels.lua"):
            load((DATA / name).read_text(encoding="utf-8"), name)("OpenMap", self.eval("ns"))

    def test_every_place_planned_a_few_ms_a_frame(self):
        self.assertEqual(len(self.places), 549)
        got, h = self.plan(self.places)
        ov = got["overview"]
        self.assertEqual(ov.places, 549)
        self.assertEqual(sorted(self.pieces(got)), sorted(p[1] for p in self.places))
        st = self.stops(got)
        conts = [self.eval("BOXES")[s.map][1] for s in st if s.kind == "explore"]
        self.assertEqual(sum(1 for a, b in zip(conts, conts[1:]) if a != b), 1)
        slices = [h.slices[i] for i in range(1, h.frames + 1)]
        work = [h.work[i] for i in range(1, h.frames + 1)]
        self.assertGreater(h.frames, 5)
        full = slices[:-1]                                           # (the last one ends when the work does)
        median = statistics.median(full)
        print("\n  whole world: %d places, %d stops, %d zones, %d frames, %.0f ms of planning (slices: median %.2f ms, "
              "max %.2f ms; work a slice: median %d), estimate %d min, %d warnings"
              % (ov.places, len(st), len(ov.zones), h.frames, h.ms, median, max(slices), statistics.median(work[:-1]),
                 ov.seconds // 60, len(ov.warnings)), file=sys.stderr)
        self.assertLess(median, 6)
        self.assertLess(sorted(full)[int(len(full) * 0.9)], 10)


if __name__ == "__main__":
    unittest.main()
