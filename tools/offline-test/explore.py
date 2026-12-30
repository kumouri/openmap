"""Places to explore (the menu's "Show places to explore"): WoW Forever's Data/Explore.lua against the
map's own pieces (Reveal.lua), each with its criterion (ExploreCriteria.lua), and Map/Explore.lua in Lua 5.1
with Stitch.lua's pin sets and the achievement criteria stubbed: nothing made or asked with the option off, a
zone's outlines and pins once it's in view, fewer once a place is explored (its criterion done for this
character, its achievement earned, or the map's test), the zones' counts further out, and the same answer
for the rest of the addon (mod.ExploreDone, ExplorePlaces, ExploreZones), the option on or off:
python -P tools/offline-test/explore.py."""
from pathlib import Path
import re
import unittest

from lupa.lua51 import LuaRuntime


ADDON = Path(__file__).resolve().parents[2] / "OpenMap"
DATA = ADDON / "Data" / "Forever"
B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
ELWYNN, ELWYNN_ART = 1429, 1228


def load_data(lua):
    lua.execute("ns = {}")
    for name in ("Reveal.lua", "Explore.lua", "ExploreCriteria.lua"):
        fn = lua.eval("function(src, name) return assert(loadstring(src, name)) end")((DATA / name).read_text(encoding="utf-8"), name)
        fn("OpenMap", lua.eval("ns"))


def items(t):
    return list(t.items()) if t is not None else []


class DataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lua = LuaRuntime(unpack_returned_tuples=True)
        load_data(cls.lua)
        cls.reveal = cls.lua.eval("ns.MapReveal")
        cls.explore = cls.lua.eval("ns.MapExplore")

    def test_every_piece_is_one_of_the_maps(self):
        n = 0
        for art, pieces in items(self.explore.pieces):
            self.assertIsNotNone(self.reveal[art], "art %d in Reveal.lua" % art)
            for key, _ in items(pieces):
                self.assertIsNotNone(self.reveal[art][key], "%d %s in Reveal.lua" % (art, key))
                n += 1
        self.assertEqual(n, 549)           # (the Explore achievements' overlay criteria, build 1.60.1.70245)

    def test_every_achievement_has_its_zone_and_pieces(self):
        arts = set()
        for ach, a in items(self.explore.achievements):
            self.assertGreater(a[1], 0)
            self.assertIsNotNone(self.explore.pieces[a[2]], "achievement %d's pieces" % ach)
            arts.add(a[2])
            for _, p in items(self.explore.pieces[a[2]]):
                self.assertEqual(p[1], ach)
        self.assertEqual(arts, {art for art, _ in items(self.explore.pieces)})

    def test_where_to_go_is_on_the_zone(self):
        for art, pieces in items(self.explore.pieces):
            for key, p in items(pieces):
                self.assertTrue(0 <= p[3] <= 1 and 0 <= p[4] <= 1, "%d %s: %s, %s" % (art, key, p[3], p[4]))
                self.assertGreater(len(items(p[2])), 0)

    def test_outlines_decode_near_the_zone(self):
        outlined = 0
        for art, pieces in items(self.explore.pieces):
            for key, p in items(pieces):
                if p.indoor:
                    self.assertIsNone(p[5])
                    continue
                self.assertIsNotNone(p[5], "%d %s: an outline" % (art, key))
                outlined += 1
                for loop in p[5].split():
                    self.assertEqual(len(loop) % 4, 0)
                    self.assertGreaterEqual(len(loop), 12)          # (three points at the least)
                    for i in range(0, len(loop), 2):
                        n = B64.index(loop[i]) * 64 + B64.index(loop[i + 1])
                        self.assertTrue(-0.05 <= n / 4095 * 1.25 - 0.125 <= 1.05)
        self.assertGreater(outlined, 500)

    def test_small(self):
        self.assertLess((DATA / "Explore.lua").stat().st_size, 200 * 1024)
        self.assertLess((DATA / "ExploreCriteria.lua").stat().st_size, 40 * 1024)

    def test_every_piece_has_one_criterion_of_its_achievement(self):
        # (ExploreCriteria.lua's arts are Explore.lua's, each an achievement's: a piece's criterion is under its
        # own art, so of its own achievement; and no criterion is two pieces')
        crit = self.lua.eval("ns.MapExploreCriteria")
        ach_of_art = {a[2]: ach for ach, a in items(self.explore.achievements)}
        seen = {}
        for art, pieces in items(self.explore.pieces):
            self.assertIsNotNone(crit[art], "art %d's criteria" % art)
            for key, p in items(pieces):
                cid = crit[art][key]
                self.assertIsInstance(cid, int, "%d %s: a criteria ID" % (art, key))
                self.assertEqual(p[1], ach_of_art[art])
                self.assertNotIn(cid, seen, "criterion %d: %s and %d %s" % (cid, seen.get(cid), art, key))
                seen[cid] = (art, key)
        self.assertEqual(len(seen), 549)
        for art, keys in items(crit):
            for key, _ in items(keys):
                self.assertIsNotNone(self.explore.pieces[art] and self.explore.pieces[art][key], "%d %s: no such piece" % (art, key))

    def test_mulgore_as_the_client_reads_it(self):
        # (read from a Forever 1.60.1 client: Explore Mulgore's criteria for Windfury Ridge, overlay 208, and
        # Bael'dun Digsite, overlay 200)
        crit = self.lua.eval("ns.MapExploreCriteria")
        self.assertEqual(self.explore.achievements[736][2], 1200)
        self.assertEqual(crit[1200]["190:183:416:50"], 913)
        self.assertEqual(crit[1200]["194:164:270:265"], 910)
        self.assertEqual(len(items(crit[1200])), 14)
        self.assertIn("-- 208", next(l for l in (DATA / "ExploreCriteria.lua").read_text(encoding="utf-8").splitlines() if '"190:183:416:50"' in l))


STUB = """
local made = {}
unexplored = {}                 -- key -> true: Elwynn's pieces still to explore (all of them at first)
S = { viewHooks = {}, exploredHooks = {}, built = true }
function S.IsBuilt() return S.built end
function S.Rect(mapID) if mapID == 1429 then return 0.4, 0.5, 0.6, 0.7 end return 0.1, 0.2, 0.1, 0.2 end
stale = false                   -- the map's pieces as built at login: everything unexplored, whatever the game says
function S.Pieces(mapID)
    if mapID ~= 1429 then return nil end
    local list = {}
    for key in pairs(ns.MapExplore.pieces[1228]) do list[key] = { key = key, unexplored = stale or unexplored[key] ~= false } end
    return list
end
function S.PinSet(key, minZoom, level)
    if not made[key] then made[key] = { key = key, on = true, minZoom = minZoom, pins = {}, lines = {} } end
    return made[key]
end
function S.ClearPinSet(set) set.pins = {} set.lines = {} set.cleared = (set.cleared or 0) + 1 end
function S.SetPinSetOn(set, on) set.on = on and true or false end
local Pin = {}
Pin.__index = Pin
function Pin:SetScript() end
function Pin:CreateFontString() return setmetatable({}, { __index = function() return function() end end }) end
function S.AddPin(set, u, v, look, data)
    local pin = setmetatable({ u = u, v = v }, Pin)
    set.pins[#set.pins + 1] = pin
    return pin
end
function S.AddPath(set, pts) for _ = 1, #pts / 2 - 1 do set.lines[#set.lines + 1] = true end end
ns.MapStitch = S
ns.L = setmetatable({}, { __index = function(_, k) return k end })
mod = { defaults = {}, db = {} }
function ns:GetModule() return mod end
-- the game's own list of what's explored: Elwynn's pieces marked explored in `unexplored`
redrawn = nil                   -- px: the game lists the zone's newer art's pieces, other sizes and that far off
ground = {}                     -- area ID -> true: the areas the game says are explored (at any position)
C_MapExplorationInfo = { GetExploredMapTextures = function(mapID)
    local out = {}
    if mapID ~= 1429 then return out end
    for key, un in pairs(unexplored) do
        if un == false then
            local w, h, x, y = key:match("^(%d+):(%d+):(%d+):(%d+)$")
            w, h, x, y = tonumber(w), tonumber(h), tonumber(x), tonumber(y)
            if redrawn then w, h, x, y = 256, 256, x + redrawn, y - redrawn end
            out[#out + 1] = { textureWidth = w, textureHeight = h, offsetX = x, offsetY = y }
        end
    end
    return out
end, GetExploredAreaIDsAtPosition = function(mapID, pos)
    local out = {}
    if mapID ~= 1429 or not (pos and pos.x and pos.y) then return out end
    for area in pairs(ground) do out[#out + 1] = area end
    return out
end }
CreateVector2D = function(x, y) return { x = x, y = y } end
function strsplit(sep, s)
    local out = {}
    for part in (s .. sep):gmatch("(.-)%" .. sep) do out[#out + 1] = part end
    return unpack(out)
end
events = {}
function ns.RegisterEvent(owner, event, fn) events[event] = fn end
function ns.UnregisterEvent(owner, event) events[event] = nil end
ns.Safe = { Value = function(v) return v end, Call = function(fn, ...) local ok, v = pcall(fn, ...) if ok then return v end end,
    Finite = function(...) for i = 1, select("#", ...) do local v = select(i, ...) if type(v) ~= "number" or v ~= v or v == math.huge or v == -math.huge then return false end end return true end }
shift, ctrl, alt = false, false, false
function IsShiftKeyDown() return shift end
function IsControlKeyDown() return ctrl end
function IsAltKeyDown() return alt end
function wipe(t) for k in pairs(t) do t[k] = nil end return t end
C_Timer = { After = function(_, fn) fn() end }
mapShown = false
WorldMapFrame = { IsShown = function() return mapShown end, HookScript = function(self, _, fn) self.onShow = fn end }
here = 1429                     -- the map you're on (a zone, or a cave in one: 9001, Elwynn's)
C_Map = { GetAreaInfo = function(area) return "Area " .. area end, GetBestMapForUnit = function() return here end,
    GetMapInfo = function(id) return { name = "?", parentMapID = id == 9001 and 1429 or 0 } end }
function GetAchievementInfo(id) return id, "Explore" end
function UnitName() return "Tester" end
-- the achievements' criteria: criteria[id] = { completed, who } (none: not completed, no one named)
criteria, criteriaCalls, criteriaError = {}, 0, false
local ofAch = {}                -- ach -> its criteria IDs, in order
for art, keys in pairs(ns.MapExploreCriteria) do
    for key, id in pairs(keys) do
        local ach = ns.MapExplore.pieces[art][key][1]
        ofAch[ach] = ofAch[ach] or {}
        table.insert(ofAch[ach], id)
    end
end
for _, list in pairs(ofAch) do table.sort(list) end
local function Row(id)
    local c = criteria[id] or {}
    return "Place", 43, c[1] or false, 0, 1, c[2], 0, 0, "", id
end
function GetAchievementNumCriteria(ach) criteriaCalls = criteriaCalls + 1 return #(ofAch[ach] or {}) end
function GetAchievementCriteriaInfo(ach, i)
    criteriaCalls = criteriaCalls + 1
    if criteriaError then error("criteria") end
    local id = (ofAch[ach] or {})[i]
    if id then return Row(id) end
end
function GetAchievementCriteriaInfoByID(ach, id)
    criteriaCalls = criteriaCalls + 1
    if criteriaError then error("criteria") end
    for _, own in ipairs(ofAch[ach] or {}) do if own == id then return Row(id) end end
end
function ElwynnCriterion(key) return ns.MapExploreCriteria[1228][key] end
function tinsert(t, v) t[#t + 1] = v end
GameTooltip_Hide = function() end
function View(u, v, hu, hv, zoom) for _, fn in ipairs(S.viewHooks) do fn(u, v, hu, hv, zoom) end end
function Explored() for _, fn in ipairs(S.exploredHooks) do fn() end end
function Made() return made end
"""


class ModuleTests(unittest.TestCase):
    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        load_data(self.lua)
        self.lua.execute(STUB)
        fn = self.lua.eval("function(src) return assert(loadstring(src, 'Explore.lua')) end")(
            (ADDON / "Map" / "Explore.lua").read_text(encoding="utf-8"))
        fn("OpenMap", self.lua.eval("ns"))
        self.mod = self.lua.eval("mod")
        # (WorldMap.lua's Setup hands it the map once Blizzard's map has loaded)
        self.lua.execute("mod:SetupExplore(WorldMapFrame)")
        self.made = self.lua.eval("Made()")
        self.pieces = len(items(self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)))

    def view(self, zoom):
        self.lua.eval("View")(0.45, 0.65, 0.02, 0.02, zoom)

    def test_off_by_default_and_nothing_made(self):
        self.assertIs(self.mod.defaults.explore, False)
        self.mod.db.explore = False
        self.view(8)
        self.mod.RefreshExplore()
        self.assertEqual(len(items(self.made)), 0)

    def test_on_a_zone_in_view(self):
        self.mod.db.explore = True
        self.view(8)
        elwynn = self.made["explore%d" % ELWYNN]
        self.assertIsNotNone(elwynn)
        self.assertTrue(elwynn.on)
        self.assertEqual(len(items(elwynn.pins)), self.pieces)
        self.assertGreater(len(items(elwynn.lines)), self.pieces * 3)
        # (a zone out of view: nothing made for it)
        self.assertIsNone(self.made["explore1426"])
        # the counts, further out: one a zone with places left
        counts = self.made["exploreCount"]
        self.assertGreater(len(items(counts.pins)), 30)

    def test_fewer_once_explored(self):
        self.mod.db.explore = True
        self.view(8)
        key = sorted(k for k, _ in items(self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)))[0]
        self.lua.eval("unexplored")[key] = False
        self.lua.eval("Explored")()
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), self.pieces - 1)

    def test_far_out_only_the_counts(self):
        self.mod.db.explore = True
        self.view(1)
        self.assertIsNone(self.made["explore%d" % ELWYNN])
        self.assertTrue(self.made["exploreCount"].on)

    def test_turned_off(self):
        self.mod.db.explore = True
        self.view(8)
        self.mod.db.explore = False
        self.mod.RefreshExplore()
        self.view(8)
        self.assertFalse(self.made["explore%d" % ELWYNN].on)
        self.assertFalse(self.made["exploreCount"].on)

    def test_nothing_before_the_map_is_built(self):
        self.lua.execute("S.built = false")
        self.mod.db.explore = True
        self.mod.RefreshExplore()
        self.assertEqual(len(items(self.made)), 0)

    def test_the_games_exploring_not_the_maps_pieces(self):
        # (the map's pieces built at login before the game sent what's explored: all unexplored there, while the
        # game says one is explored. The game's word counts: the Barrens showed 3/25 explored, #417 #418)
        self.lua.execute("stale = true")
        key = sorted(k for k, _ in items(self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)))[0]
        self.lua.eval("unexplored")[key] = False
        self.mod.db.explore = True
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), self.pieces - 1)

    def explore_all(self):
        for key, _ in items(self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)):
            self.lua.eval("unexplored")[key] = False

    def test_the_zones_newer_art_the_same_places_in_other_sizes(self):
        # (the game lists the pieces of the zone's newer art: the same places, other sizes, a px or two off.
        # Matched on the whole key a zone long explored read 6/12, Elwynn, or 0/16, Tirisfal: #445 #478)
        self.lua.execute("redrawn = 3")
        self.explore_all()
        self.mod.db.explore = True
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), 0)

    def test_a_piece_somewhere_else_isnt_it(self):
        # (20 px off: another piece, or this one redrawn elsewhere; only its ground can say)
        self.lua.execute("redrawn = 20")
        self.explore_all()
        self.mod.db.explore = True
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), self.pieces)

    def test_a_piece_redrawn_elsewhere_by_its_ground(self):
        # (no piece of the game's at its place, but the game says its own area is explored where its pin is)
        pieces = self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)
        key = sorted(k for k, _ in items(pieces))[0]
        area = pieces[key][2][1]
        self.lua.eval("ground")[area] = True
        mine = sum(1 for _, p in items(pieces) if area in [a for _, a in items(p[2])])
        self.mod.db.explore = True
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), self.pieces - mine)

    def test_made_again_when_the_game_says_something_was_explored(self):
        self.mod.db.explore = True
        self.lua.execute("mapShown = true")
        self.view(8)
        key = sorted(k for k, _ in items(self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)))[0]
        self.lua.eval("unexplored")[key] = False
        self.lua.eval("events.MAP_EXPLORATION_UPDATED")()
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), self.pieces - 1)

    def test_closed_made_again_as_the_map_opens(self):
        self.mod.db.explore = True
        self.view(8)
        key = sorted(k for k, _ in items(self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)))[0]
        self.lua.eval("unexplored")[key] = False
        self.lua.eval("events.MAP_EXPLORATION_UPDATED")()
        self.lua.execute("mapShown = true WorldMapFrame.onShow()")
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), self.pieces - 1)

    def earned(self, mine):
        # (Elwynn's Explore achievement, 776, done: by this character, or by another of the account's)
        self.lua.execute("""
            local mine = ...
            function GetAchievementInfo(id)
                if id == 776 then return id, "Explore", 10, true, 1, 12, 26, "", 0, 0, "", false, mine end
                return id, "Explore"
            end
        """, mine)

    def test_the_achievement_earned_explores_the_whole_zone(self):
        # (a piece neither the game's list nor its ground names, Alterac's Lordamere Internment Camp, stayed out
        # with the achievement done: #572 #575 #577)
        self.earned(True)
        self.mod.db.explore = True
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), 0)
        counts = self.made["exploreCount"]
        self.assertNotIn(ELWYNN, [pin.mapID for _, pin in items(counts.pins)])

    def test_another_characters_achievement_explores_nothing(self):
        self.earned(False)
        self.mod.db.explore = True
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), self.pieces)

    def test_made_again_when_the_achievement_is_earned(self):
        self.mod.db.explore = True
        self.lua.execute("mapShown = true")
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), self.pieces)
        self.earned(True)
        self.lua.eval("events.ACHIEVEMENT_EARNED")()
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), 0)

    # ---- the achievement criteria, asked first (spec 3.1)
    def keys(self):
        return sorted(k for k, _ in items(self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)))

    def criterion(self, key, completed, who=None):
        self.lua.execute("local id, c, who = ... criteria[id] = { c, who }", self.lua.eval("ElwynnCriterion")(key), completed, who)

    def elwynn_pins(self):
        self.mod.db.explore = True
        self.view(8)
        return len(items(self.made["explore%d" % ELWYNN].pins))

    def test_a_criterion_done_hides_its_piece(self):
        # (the map's test says nothing explored; the criterion, done with no one named, is this character's)
        self.criterion(self.keys()[0], True)
        self.assertEqual(self.elwynn_pins(), self.pieces - 1)

    def test_a_criterion_done_by_this_character(self):
        self.criterion(self.keys()[0], True, "Tester")
        self.criterion(self.keys()[1], True, "Tester Brightwood")      # (a surname on one side only)
        self.assertEqual(self.elwynn_pins(), self.pieces - 2)

    def test_a_criterion_done_by_another_character_hides_nothing(self):
        self.criterion(self.keys()[0], True, "Someone")
        self.criterion(self.keys()[1], True, "Testerson")
        self.assertEqual(self.elwynn_pins(), self.pieces)

    def test_criteria_of_an_achievement_another_character_earned_hide_nothing(self):
        # (earned by another of the account's characters: the criteria read done are the account's)
        self.earned(False)
        for key in self.keys(): self.criterion(key, True)
        self.assertEqual(self.elwynn_pins(), self.pieces)

    def test_a_false_criterion_doesnt_override_the_map(self):
        # (a criteria API not per character, or not kept up: the map's test still says explored)
        key = self.keys()[0]
        self.criterion(key, False)
        self.lua.eval("unexplored")[key] = False
        self.assertEqual(self.elwynn_pins(), self.pieces - 1)

    def test_no_by_id_the_criteria_read_in_order(self):
        self.lua.execute("GetAchievementCriteriaInfoByID = nil")
        self.criterion(self.keys()[0], True)
        self.assertEqual(self.elwynn_pins(), self.pieces - 1)

    def test_a_criteria_error_falls_through_to_the_map(self):
        self.lua.execute("criteriaError = true")
        key = self.keys()[0]
        self.lua.eval("unexplored")[key] = False
        self.assertEqual(self.elwynn_pins(), self.pieces - 1)

    def test_option_off_no_criteria_asked(self):
        self.mod.db.explore = False
        self.lua.execute("mapShown = true")
        self.view(8)
        self.mod.RefreshExplore()
        self.lua.eval("Explored")()
        self.assertIsNone(self.lua.eval("events.CRITERIA_UPDATE"))
        self.assertEqual(self.lua.eval("criteriaCalls"), 0)
        # (on, then off again: let go)
        self.mod.db.explore = True
        self.mod.RefreshExplore()
        self.assertIsNotNone(self.lua.eval("events.CRITERIA_UPDATE"))
        self.mod.db.explore = False
        self.mod.RefreshExplore()
        self.assertIsNone(self.lua.eval("events.CRITERIA_UPDATE"))

    def timers(self):
        """C_Timer.After held until run: returns the queue (each { seconds, fn })"""
        self.lua.execute("timers = {} C_Timer.After = function(s, fn) timers[#timers + 1] = { s, fn } end")
        return self.lua.eval("timers")

    def run_timers(self):
        self.lua.execute("local list = timers timers = {} for _, t in ipairs(list) do t[2]() end")

    def test_criteria_updates_once_a_second_and_only_your_zone(self):
        self.lua.execute("mapShown = true")
        self.assertEqual(self.elwynn_pins(), self.pieces)
        timers = self.timers()
        self.criterion(self.keys()[0], True)
        before = self.lua.eval("criteriaCalls")
        for _ in range(20): self.lua.eval("events.CRITERIA_UPDATE")()
        self.assertEqual(len(items(timers)), 1)
        self.assertEqual(timers[1][1], 1)
        self.assertEqual(self.lua.eval("criteriaCalls"), before)       # (nothing asked until it's due)
        self.run_timers()
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), self.pieces - 1)
        # (Elwynn's pieces asked again, counted then made, and no other zone's)
        self.assertLessEqual(self.lua.eval("criteriaCalls") - before, 2 * self.pieces)
        # (the next burst: one more)
        for _ in range(5): self.lua.eval("events.CRITERIA_UPDATE")()
        self.assertEqual(len(items(self.lua.eval("timers"))), 1)

    def test_criteria_update_in_a_cave_of_the_zone(self):
        self.lua.execute("mapShown = true here = 9001")
        self.assertEqual(self.elwynn_pins(), self.pieces)
        self.timers()
        self.criterion(self.keys()[0], True)
        self.lua.eval("events.CRITERIA_UPDATE")()
        self.run_timers()
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), self.pieces - 1)

    def test_criteria_update_with_the_map_closed_asked_as_it_opens(self):
        self.mod.db.explore = True
        self.lua.execute("mapShown = true WorldMapFrame.onShow()")    # (the session's first opening, then closed)
        self.assertEqual(self.elwynn_pins(), self.pieces)
        self.lua.execute("mapShown = false")
        self.timers()
        self.criterion(self.keys()[0], True)
        before = self.lua.eval("criteriaCalls")
        self.lua.eval("events.CRITERIA_UPDATE")()
        self.run_timers()
        self.assertEqual(self.lua.eval("criteriaCalls"), before)       # (closed: nothing asked)
        self.lua.execute("mapShown = true WorldMapFrame.onShow()")
        self.run_timers()
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), self.pieces - 1)
        self.assertLessEqual(self.lua.eval("criteriaCalls") - before, 2 * self.pieces)   # (only your zone asked)

    def load(self, keep):
        """Explore.lua again, with KEEP_LINES set to `keep`"""
        src = (ADDON / "Map" / "Explore.lua").read_text(encoding="utf-8")
        src, n = re.subn(r"\nlocal KEEP_LINES = \d+\n", "\nlocal KEEP_LINES = %d\n" % keep, src)
        self.assertEqual(n, 1, "KEEP_LINES")
        self.setUp()
        self.lua.execute("for k in pairs(Made()) do Made()[k] = nil end S.viewHooks = {} S.exploredHooks = {}")
        fn = self.lua.eval("function(src) return assert(loadstring(src, 'Explore.lua')) end")(src)
        fn("OpenMap", self.lua.eval("ns"))
        self.lua.execute("mod:SetupExplore(WorldMapFrame)")
        self.mod.db.explore = True

    def test_out_of_view_let_go_past_the_budget(self):
        # (every zone toured kept its outlines: thousands of lines laid out again on each zoom frame, #411 #413
        # #419, and their anchors overflowed the stack reading the art frame's regions, #414)
        self.load(0)
        self.view(8)
        elwynn = self.made["explore%d" % ELWYNN]
        n = len(items(elwynn.lines))
        self.assertGreater(n, 0)
        self.lua.eval("View")(0.15, 0.15, 0.02, 0.02, 8)         # (elsewhere: Elwynn out of view)
        self.assertFalse(elwynn.on)
        self.assertEqual(len(items(elwynn.lines)), 0)
        self.view(8)                                             # (back: made again)
        self.assertTrue(elwynn.on)
        self.assertEqual(len(items(elwynn.lines)), n)

    def test_within_the_budget_kept(self):
        self.load(100000)
        self.view(8)
        elwynn = self.made["explore%d" % ELWYNN]
        n, cleared = len(items(elwynn.lines)), elwynn.cleared
        self.lua.eval("View")(0.15, 0.15, 0.02, 0.02, 8)
        self.assertFalse(elwynn.on)
        self.view(8)
        self.assertEqual(len(items(elwynn.lines)), n)
        self.assertEqual(elwynn.cleared, cleared)          # (not made again)

    def test_turned_off_let_go(self):
        self.mod.db.explore = True
        self.view(8)
        self.mod.db.explore = False
        self.mod.RefreshExplore()
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].lines)), 0)

    def test_nothing_new_nothing_made_again(self):
        # (a new subzone with the map open, or an opening after one: nothing explored since, nothing made again.
        # All of it made each time was a hitch at every opening)
        self.mod.db.explore = True
        self.lua.execute("mapShown = true")
        self.view(8)
        elwynn, counts = self.made["explore%d" % ELWYNN], self.made["exploreCount"]
        cleared, countsCleared = elwynn.cleared, counts.cleared
        self.lua.eval("events.ZONE_CHANGED")()
        self.view(8)
        self.assertEqual((elwynn.cleared, counts.cleared), (cleared, countsCleared))
        # (one explored: that zone and the counts made again)
        key = sorted(k for k, _ in items(self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)))[0]
        self.lua.eval("unexplored")[key] = False
        self.lua.eval("events.ZONE_CHANGED")()
        self.view(8)
        self.assertGreater(elwynn.cleared, cleared)
        self.assertGreater(counts.cleared, countsCleared)
        self.assertEqual(len(items(elwynn.pins)), self.pieces - 1)

    def test_explored_with_the_map_closed_cleared_at_the_next_opening_map_loaded_later(self):
        # (Blizzard's map not there as Explore.lua loads: its hook at load never was, and a place explored with
        # the map closed kept its outline and pin until a /reload, the "newly explored not losing the mark")
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        load_data(self.lua)
        self.lua.execute(STUB + "\nrealMap = WorldMapFrame WorldMapFrame = nil")
        fn = self.lua.eval("function(src) return assert(loadstring(src, 'Explore.lua')) end")(
            (ADDON / "Map" / "Explore.lua").read_text(encoding="utf-8"))
        fn("OpenMap", self.lua.eval("ns"))
        self.mod, self.made = self.lua.eval("mod"), self.lua.eval("Made()")
        self.lua.execute("mod:SetupExplore(realMap)")       # (later, from WorldMap.lua's Setup)
        self.mod.db.explore = True
        self.lua.execute("mapShown = true")
        self.view(8)
        self.lua.execute("mapShown = false")
        key = sorted(k for k, _ in items(self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)))[0]
        self.lua.eval("unexplored")[key] = False
        self.lua.eval("events.MAP_EXPLORATION_UPDATED")()  # (explored with the map closed)
        self.lua.execute("mapShown = true realMap.onShow()")
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), self.pieces - 1)

    def test_explored_before_login_counted_at_the_first_opening(self):
        # (the outlines and counts made at login, before the game sent what's explored: put right as the map
        # first opens, the "explored areas never losing the mark")
        self.mod.db.explore = True
        self.mod.RefreshExplore()                            # (login: nothing explored known yet)
        key = sorted(k for k, _ in items(self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)))[0]
        self.lua.eval("unexplored")[key] = False             # (the game's data comes in)
        self.lua.execute("mapShown = true WorldMapFrame.onShow()")
        self.view(8)
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), self.pieces - 1)

    # ---- the places, for the rest of the addon (spec 3.1 "The places")
    def places(self, maps=None):
        f = self.lua.eval("function(maps) if not maps then return mod.ExplorePlaces() end local m = {} for _, id in ipairs(maps) do m[id] = true end return mod.ExplorePlaces({ maps = m }) end")
        return [p for _, p in items(f(self.lua.table(*maps) if maps else None))]

    def test_places_every_one_left(self):
        places = self.places()
        self.assertEqual(len(places), 549)
        data = self.lua.eval("ns.MapExplore")
        art_of = {a[1]: a[2] for _, a in items(data.achievements)}
        seen = set()
        for p in places:
            piece = data.pieces[art_of[p.mapID]][p.key]
            self.assertEqual((p.x, p.y, p.ach), (piece[3], piece[4], piece[1]))
            self.assertEqual(p.name, "Area %d" % piece[2][1])
            self.assertIs(p.indoor, piece.indoor is True)
            seen.add((p.mapID, p.key))
        self.assertEqual(len(seen), 549)
        self.assertEqual([p.mapID for p in places], sorted(p.mapID for p in places))   # (zone by zone, in order)
        self.assertTrue(any(p.indoor for p in places))

    def test_places_of_chosen_zones(self):
        places = self.places([ELWYNN, 1426])
        self.assertEqual({p.mapID for p in places}, {ELWYNN, 1426})
        self.assertEqual(sum(1 for p in places if p.mapID == ELWYNN), self.pieces)
        self.assertEqual(self.places([424242]), [])

    def test_places_explored_left_out_in_the_same_order(self):
        keys = self.keys()
        self.criterion(keys[0], True)                        # (its criterion)
        self.lua.eval("unexplored")[keys[1]] = False          # (the map's test)
        left = [p.key for p in self.places([ELWYNN])]
        self.assertEqual(left, keys[2:])
        self.assertIs(self.mod.ExploreDone(ELWYNN, keys[0]), True)
        self.assertIs(self.mod.ExploreDone(ELWYNN, keys[1]), True)
        self.assertIs(self.mod.ExploreDone(ELWYNN, keys[2]), False)
        self.criterion(keys[2], True, "Someone")             # (another character's)
        self.assertIs(self.mod.ExploreDone(ELWYNN, keys[2]), False)
        self.earned(True)                                     # (the achievement: every place)
        self.assertEqual(self.places([ELWYNN]), [])
        self.assertIs(self.mod.ExploreDone(ELWYNN, keys[2]), True)

    def test_done_asked_afresh_each_time(self):
        key = self.keys()[0]
        self.assertIs(self.mod.ExploreDone(ELWYNN, key), False)
        self.criterion(key, True)
        self.assertIs(self.mod.ExploreDone(ELWYNN, key), True)
        self.assertEqual(len(self.places([ELWYNN])), self.pieces - 1)

    def test_done_of_no_such_place(self):
        self.assertIsNone(self.mod.ExploreDone(ELWYNN, "1:2:3:4"))
        self.assertIsNone(self.mod.ExploreDone(424242, self.keys()[0]))

    def test_zones_and_their_counts(self):
        zones = [z for _, z in items(self.mod.ExploreZones())]
        self.assertEqual(len(zones), 43)
        self.assertEqual([z.mapID for z in zones], sorted(z.mapID for z in zones))
        self.assertEqual(sum(z.all for z in zones), 549)
        elwynn = next(z for z in zones if z.mapID == ELWYNN)
        self.assertEqual((elwynn.ach, elwynn.left, elwynn.all), (776, self.pieces, self.pieces))
        self.criterion(self.keys()[0], True)
        elwynn = next(z for _, z in items(self.mod.ExploreZones()) if z.mapID == ELWYNN)
        self.assertEqual(elwynn.left, self.pieces - 1)
        self.earned(True)
        elwynn = next(z for _, z in items(self.mod.ExploreZones()) if z.mapID == ELWYNN)
        self.assertEqual((elwynn.left, elwynn.all), (0, self.pieces))

    def test_places_with_the_option_off_register_and_make_nothing(self):
        self.mod.db.explore = False
        self.assertEqual(len(self.places()), 549)
        self.mod.ExploreZones()
        self.mod.ExploreDone(ELWYNN, self.keys()[0])
        self.assertEqual(len(items(self.made)), 0)
        self.assertIsNone(self.lua.eval("events.CRITERIA_UPDATE"))
        self.assertGreater(self.lua.eval("criteriaCalls"), 0)          # (it does ask: the tour runs without the overlay)

    # ---- Shift-click a place into the tour (spec 3.3): its pin, or inside its outline (TourPicker.lua's)
    def shifted(self):
        self.lua.execute("shifted = {} function mod.TourShiftPlace(p) shifted[#shifted + 1] = p return true end")
        return self.lua.eval("shifted")

    def test_shift_click_on_a_spot(self):
        got = self.shifted()
        self.mod.db.explore = True
        self.view(8)
        pins = [pin for _, pin in items(self.made["explore%d" % ELWYNN].pins)]
        pin = pins[0]
        piece = self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)[pin.key]
        for keys in ("", "ctrl", "alt", "shift ctrl", "shift alt"):     # (a click, Ctrl-, Alt-click: as they were)
            self.lua.execute("shift, ctrl, alt = %s, %s, %s" % tuple("true" if k in keys.split() else "false" for k in ("shift", "ctrl", "alt")))
            pin.OnClick(pin)
        self.assertEqual(len(items(got)), 0)
        self.lua.execute("shift, ctrl, alt = true, false, false")
        pin.OnClick(pin)
        p = got[1]
        self.assertEqual((p.mapID, p.key, p.x, p.y, p.ach, p.name), (ELWYNN, pin.key, piece[3], piece[4], 776, "Area %d" % piece[2][1]))
        self.assertIs(p.indoor, piece.indoor is True)      # (an indoor one: its middle, as ExplorePlaces has it)

    def outline_point(self, key):
        """a point (Elwynn's map, 0..1) inside `key`'s outline and no other's"""
        pieces = self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)
        others = [q[5] for k, q in items(pieces) if k != key and q[5]]
        for i in range(1, 100):
            for j in range(1, 100):
                x, y = i / 100, j / 100
                if inside(pieces[key][5], x, y) and not any(inside(o, x, y) for o in others):
                    return x, y
        self.fail("no point inside %s alone" % key)

    def test_shift_click_inside_an_outline(self):
        pieces = self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)
        key = next(k for k in self.keys() if pieces[k][5])
        x, y = self.outline_point(key)
        u, v = 0.4 + x * 0.1, 0.6 + y * 0.1                       # (Elwynn's rectangle on the stitched map, S.Rect)
        at = self.lua.eval("function(u, v) return mod.ExplorePlaceAt(u, v) end")
        self.assertIsNone(at(u, v))                                # (the option off: nothing drawn, nothing there)
        self.mod.db.explore = True
        self.view(1)
        self.assertIsNone(at(u, v))                                # (further out: the counts only)
        self.view(8)
        p = at(u, v)
        self.assertEqual((p.mapID, p.key, p.x, p.y), (ELWYNN, key, pieces[key][3], pieces[key][4]))
        self.assertIsNone(at(0.385, 0.65))                         # (outside every outline)
        self.assertIsNone(at(0 / 1, float("nan")))
        # (explored since: not drawn, not there)
        self.lua.eval("unexplored")[key] = False
        self.lua.eval("Explored")()
        self.view(8)
        self.assertIsNone(at(u, v))


def inside(outline, x, y):
    """Explore.lua's Inside: the point in the outline's loops, even-odd"""
    c = False
    for loop in outline.split():
        pts = []
        for i in range(0, len(loop) - 3, 4):
            pts.append(tuple((B64.index(loop[i + k]) * 64 + B64.index(loop[i + k + 1])) / 4095 * 1.25 - 0.125 for k in (0, 2)))
        j = len(pts) - 1
        for i in range(len(pts)):
            (xi, yi), (xj, yj) = pts[i], pts[j]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                c = not c
            j = i
    return c


if __name__ == "__main__":
    unittest.main()
