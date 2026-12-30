"""Places to explore (the menu's "Show places to explore"): WoW Forever's Data/Explore.lua against the
map's own pieces (Reveal.lua), and Map/Explore.lua in Lua 5.1 with Stitch.lua's pin sets stubbed: nothing
made with the option off, a zone's outlines and pins once it's in view, fewer once a place is explored,
the zones' counts further out, and the places' names beside their pins (the unexplored ones', none over
another in a zone, on the pooled pins): python -P tools/offline-test/explore.py."""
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
    for name in ("Reveal.lua", "Explore.lua"):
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
    if not made[key] then made[key] = { key = key, on = true, minZoom = minZoom, pins = {}, lines = {}, pool = {} } end
    return made[key]
end
-- (pooled per set as Stitch.lua's are: a pin let go is hidden, and taken again by the set's next AddPin)
function S.ClearPinSet(set)
    for _, pin in ipairs(set.pins) do pin.shown = false set.pool[#set.pool + 1] = pin end
    set.pins = {} set.lines = {} set.cleared = (set.cleared or 0) + 1
end
function S.SetPinSetOn(set, on) set.on = on and true or false end
-- font strings, with made-up metrics: CHAR px a character across, LINE px high
CHAR, LINE = 7, 12
fonts = {}                      -- every font string made
local Font = {}
Font.__index = Font
function Font:SetText(t) self.text = t end
function Font:GetStringWidth() return #(self.text or "") * CHAR end
function Font:GetStringHeight() return LINE end
function Font:SetShown(on) self.shown = on and true or false self.changes = self.changes + 1 end
function Font:Show() self:SetShown(true) end
function Font:Hide() self:SetShown(false) end
function Font:SetPoint(...) self.point = { ... } end
function Font:SetTextColor(...) self.color = { ... } end
function Font:SetShadowColor(...) self.shadow = { ... } end
function Font:SetShadowOffset(...) end
local Pin = {}
Pin.__index = Pin
function Pin:SetScript(name, fn) self.scripts[name] = fn end
function Pin:CreateFontString(name, layer, template)
    local fs = setmetatable({ shown = true, changes = 0, template = template, pin = self }, Font)
    fonts[#fonts + 1] = fs
    return fs
end
function S.AddPin(set, u, v, look, data)
    local pin = table.remove(set.pool) or setmetatable({ scripts = {} }, Pin)
    pin.u, pin.v, pin.shown, pin.set = u, v, true, set
    set.pins[#set.pins + 1] = pin
    return pin
end
-- the view's frame for the icons, and the world's size (units): names are laid out in its px
pinRoot = { width = 1200 }
function pinRoot:GetWidth() return self.width end
function S.Roots() return nil, pinRoot end
function S.Size() return 1002, 668 end
-- the places' names made (not the zones' counts), and those a player sees: shown, on a pin shown, in a set that's on
function Names()
    local out = {}
    for _, fs in ipairs(fonts) do
        if fs.pin.set.key ~= "exploreCount" then out[#out + 1] = fs end
    end
    return out
end
function Seen()
    local out = {}
    for _, fs in ipairs(Names()) do
        if fs.shown and fs.pin.shown and fs.pin.set.on then out[#out + 1] = fs end
    end
    return out
end
tooltip = {}
GameTooltip = { SetOwner = function() end, Show = function() end,
    AddLine = function(self, text) tooltip[#tooltip + 1] = text end }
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
function wipe(t) for k in pairs(t) do t[k] = nil end return t end
C_Timer = { After = function(_, fn) fn() end }
mapShown = false
WorldMapFrame = { IsShown = function() return mapShown end, HookScript = function(self, _, fn) self.onShow = fn end }
C_Map = { GetAreaInfo = function(id) return "Area " .. id end, GetMapInfo = function() return { name = "?" } end }
function GetAchievementInfo(id) return id, "Explore" end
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

    # the places' names, beside their pins
    def zoom_to(self, zoom, u=0.45, v=0.65):
        """a view at `zoom` as the map gives it: the whole world across at zoom 1"""
        self.lua.eval("View")(u, v, 0.5 / zoom, 0.5 / zoom, zoom)

    def seen(self):
        return [fs for _, fs in items(self.lua.eval("Seen()"))]

    def fonts(self):
        return [fs for _, fs in items(self.lua.eval("Names()"))]

    def area_name(self, key):
        p = self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)[key]
        return "Area %d" % p[2][1]

    def test_names_for_the_unexplored_pieces_with_their_areas_names(self):
        pieces = self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)
        keys = sorted(k for k, _ in items(pieces))
        self.lua.eval("unexplored")[keys[0]] = False
        self.mod.db.explore = True
        self.zoom_to(400)                                       # (close enough that none is in another's way)
        elwynn = self.made["explore%d" % ELWYNN]
        names = sorted(fs.text for fs in self.seen())
        self.assertEqual(names, sorted(self.area_name(k) for k in keys[1:]))
        # (one a pin, on its pin, in GameFontNormal: none for the explored piece)
        self.assertEqual(sorted(fs.pin.u for fs in self.seen()), sorted(pin.u for _, pin in items(elwynn.pins)))
        self.assertTrue(all(fs.template == "GameFontNormal" for fs in self.seen()))

    def test_an_explored_pieces_name_goes_with_it(self):
        keys = sorted(k for k, _ in items(self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)))
        self.mod.db.explore = True
        self.lua.execute("mapShown = true")
        self.zoom_to(400)
        before = len(self.seen())
        self.assertEqual(before, self.pieces)
        gone = self.area_name(keys[0])
        self.lua.eval("unexplored")[keys[0]] = False
        self.lua.eval("events.MAP_EXPLORATION_UPDATED")()
        self.zoom_to(400)
        texts = [fs.text for fs in self.seen()]
        self.assertEqual(len(texts), before - 1)
        others = sum(1 for k in keys[1:] if self.area_name(k) == gone)
        self.assertEqual(texts.count(gone), others)

    def boxes(self, zoom):
        """the shown names' boxes in screen px, from the stub's metrics (each starts at its pin, centred on it down)"""
        k = self.lua.eval("pinRoot.width") / (2 * 0.5 / zoom)
        aspect = 668 / 1002
        h = self.lua.eval("LINE")
        out = []
        for fs in self.seen():
            x0, y = fs.pin.u * k, fs.pin.v * aspect * k
            out.append((x0, y - h / 2, x0 + fs.GetStringWidth(fs), y + h / 2, fs.text, fs.pin))
        return out

    def test_names_in_a_zone_dont_overlap(self):
        # (nor cover another place's spot: SPOT px across, centred on its pin; a name starts GAP px right of its own)
        self.mod.db.explore = True
        spot, gap = 12, 2
        shown = {}
        for zoom in (3, 4, 6, 8, 12, 16, 32, 64, 400):
            self.zoom_to(zoom)
            boxes = self.boxes(zoom)
            shown[zoom] = len(boxes)
            hit = lambda a, b: a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
            for i, a in enumerate(boxes):
                for b in boxes[i + 1:]:
                    self.assertFalse(hit(a, b), "zoom %s: %s over %s" % (zoom, a[4], b[4]))
            k = self.lua.eval("pinRoot.width") / (2 * 0.5 / zoom)
            spots = [(pin.u * k - spot / 2, pin.v * 668 / 1002 * k - spot / 2, pin.u * k + spot / 2, pin.v * 668 / 1002 * k + spot / 2, pin)
                     for _, pin in items(self.made["explore%d" % ELWYNN].pins)]
            for a in boxes:
                name = (a[0] + spot / 2 + gap, a[1], a[2] + spot / 2 + gap, a[3])
                for s in spots:
                    if (s[4].u, s[4].v) != (a[5].u, a[5].v):
                        self.assertFalse(hit(name, s), "zoom %s: %s over a spot" % (zoom, a[4]))
        # (crowded at the zoom they show from, every one shown once zooming in has made room)
        self.assertGreater(shown[3], 0)
        self.assertLess(shown[3], self.pieces)
        self.assertEqual(shown[400], self.pieces)
        # (and back out: hidden again, as at the first pass)
        self.zoom_to(3)
        self.assertEqual(len(self.boxes(3)), shown[3])

    def test_the_biggest_piece_named_first(self):
        pieces = self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)
        size = lambda k: int(k.split(":")[0]) * int(k.split(":")[1])
        biggest = max(sorted(k for k, _ in items(pieces)), key=size)
        self.mod.db.explore = True
        self.lua.execute("pinRoot.width = 1")                     # (so small every name is in every other's way)
        self.zoom_to(3)
        self.assertEqual([fs.text for fs in self.seen()], [self.area_name(biggest)])

    def test_names_laid_out_again_only_when_the_zoom_makes_or_takes_room(self):
        self.mod.db.explore = True
        self.zoom_to(5)
        changes = sum(fs.changes for fs in self.fonts())
        self.zoom_to(5, 0.451, 0.651)                           # (a pan: names keep their place against each other)
        self.zoom_to(5)
        self.assertEqual(sum(fs.changes for fs in self.fonts()), changes)

    def test_off_no_names_made(self):
        self.mod.db.explore = False
        self.zoom_to(8)
        self.mod.RefreshExplore()
        self.assertEqual(self.fonts(), [])
        # (on, then off: none left showing)
        self.mod.db.explore = True
        self.zoom_to(8)
        self.assertGreater(len(self.seen()), 0)
        self.mod.db.explore = False
        self.mod.RefreshExplore()
        self.assertEqual(self.seen(), [])

    def test_a_zone_let_go_releases_its_names(self):
        self.load(0)
        self.zoom_to(8)
        self.assertGreater(len(self.seen()), 0)
        made = len(self.fonts())
        self.zoom_to(8, 0.15, 0.15)                             # (elsewhere: Elwynn let go)
        self.assertEqual([fs for fs in self.seen() if fs.pin.set.key == "explore%d" % ELWYNN], [])
        self.assertEqual(len(items(self.made["explore%d" % ELWYNN].pins)), 0)
        elsewhere = len(self.fonts())
        self.zoom_to(8)                                         # (back: its pins' names again, from the set's pool)
        self.assertGreater(len(self.seen()), 0)
        self.assertEqual(len(self.fonts()), elsewhere)
        self.assertGreaterEqual(elsewhere, made)

    def test_made_again_no_new_names(self):
        # (a zone made again, a place explored: the pins' own names reused, none made)
        self.mod.db.explore = True
        self.lua.execute("mapShown = true")
        self.zoom_to(8)
        made = len(self.fonts())
        key = sorted(k for k, _ in items(self.lua.eval("ns.MapExplore.pieces[%d]" % ELWYNN_ART)))[0]
        self.lua.eval("unexplored")[key] = False
        self.lua.eval("events.MAP_EXPLORATION_UPDATED")()
        self.zoom_to(8)
        self.assertEqual(len(self.fonts()), made)

    def test_indoors_named_and_said_in_its_tooltip(self):
        # (Tirisfal's Undercity: a piece indoors, a spot and no outline)
        self.mod.db.explore = True
        self.zoom_to(400, 0.15, 0.15)                           # (the stub's other zones, all at one place)
        pins = [pin for _, pin in items(self.made["explore1420"].pins)]
        indoor = [pin for pin in pins if pin.indoor]
        self.assertEqual(len(indoor), 1)
        self.assertEqual(indoor[0].omName.text, "Area 1497")
        self.lua.execute("tooltip = {}")
        indoor[0].scripts.OnEnter(indoor[0])
        self.assertIn("Indoors: a cave or a building", list(self.lua.eval("tooltip").values()))
        self.lua.execute("tooltip = {}")
        outdoor = next(pin for pin in pins if not pin.indoor)
        outdoor.scripts.OnEnter(outdoor)
        self.assertNotIn("Indoors: a cave or a building", list(self.lua.eval("tooltip").values()))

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


if __name__ == "__main__":
    unittest.main()
