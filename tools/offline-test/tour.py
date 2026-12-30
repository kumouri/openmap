"""The tour's queue (Map/Tour.lua) in Lua 5.1, against a fake TomTom and a stubbed client:
python -P tools/offline-test/tour.py.

One stop at a time in TomTom (AddWaypoint, never saved), with its distance callback and
TomTom's "next closest waypoint" held off while the tour runs; explore stops done on the game's word, travel and
point stops at their yards; our stop removed in TomTom skipped, TomTom's arrow put elsewhere pausing it; nothing
moving on in a fight or on a flight, and catching up after; the stop in hand back in TomTom after a /reload;
without TomTom the game's waypoint (Nav.lua's TrackPoint). And the Pins list's Follow in order (Pins.lua).
"""
from pathlib import Path
import unittest

from lupa.lua51 import LuaRuntime


ROOT = Path(__file__).resolve().parents[2] / "OpenMap"
TOUR = (ROOT / "Map" / "Tour.lua").read_text(encoding="utf-8")
PINS = (ROOT / "Map" / "Pins.lua").read_text(encoding="utf-8")
CORE = (ROOT / "Core.lua").read_text(encoding="utf-8")


def chunk(src, start, end):
    i = src.index(start)
    return src[i:src.index(end, i)]


# Core.lua's secret-safe reads, as they are
SAFE = chunk(CORE, "local Safe = {}", "--------------------------------------------------------------------------------\n-- Events")

STUB = r"""
NOW, TIMERS = 1000, {}
function GetTime() return NOW end
C_Timer = {}
function C_Timer.After(d, fn) TIMERS[#TIMERS + 1] = { at = NOW + d, fn = fn } end
function C_Timer.NewTicker(d, fn)
	local t = { at = NOW + d, fn = fn, every = d }
	function t:Cancel() self.cancelled = true end
	TIMERS[#TIMERS + 1] = t
	return t
end
function Wait(seconds)
	local stop = NOW + seconds
	while true do
		local nextT
		for _, t in ipairs(TIMERS) do
			if not t.cancelled and not t.done and t.at <= stop and (not nextT or t.at < nextT.at) then nextT = t end
		end
		if not nextT then break end
		NOW = nextT.at
		nextT.fn(nextT)
		if nextT.every and not nextT.cancelled then nextT.at = NOW + nextT.every else nextT.done = true end
	end
	NOW = stop
end
function Tickers()
	local n = 0
	for _, t in ipairs(TIMERS) do if t.every and not t.cancelled then n = n + 1 end end
	return n
end

fight, taxi = false, false
function InCombatLockdown() return fight end
function UnitOnTaxi() return taxi end
function geterrorhandler() return function(e) error(e, 0) end end

-- the world: every zone 1000 yards a side, side by side on its continent
player = { map = 1429, x = 0.5, y = 0.5 }
CONTINENT = { [1429] = 0, [1436] = 0, [1411] = 1 }
LEFT = { [1429] = 0, [1436] = 1000, [1411] = 0 }
function CreateVector2D(x, y) return { x = x, y = y } end
C_Map = {}
function C_Map.GetBestMapForUnit() return player.map end
function C_Map.GetPlayerMapPosition(mapID) if mapID == player.map then return CreateVector2D(player.x, player.y) end end
function C_Map.GetWorldPosFromMapPos(mapID, pos) return CONTINENT[mapID], CreateVector2D(LEFT[mapID] + pos.x * 1000, pos.y * 1000) end
function C_Map.GetMapInfo(mapID) return { name = "Zone " .. mapID } end

ns = { L = setmetatable({}, { __index = function(_, k) return k end }) }
printed = {}
function ns:Print(fmt, ...) printed[#printed + 1] = select("#", ...) > 0 and fmt:format(...) or fmt end
handlers = {}
function ns.RegisterEvent(owner, event, fn) handlers[event] = handlers[event] or {} handlers[event][owner] = fn return true end
function ns.UnregisterEvent(owner, event) if handlers[event] then handlers[event][owner] = nil end end
function Fire(event, ...)
	local list = {}
	for owner, fn in pairs(handlers[event] or {}) do list[owner] = fn end
	for owner, fn in pairs(list) do fn(owner, event, ...) end
end
function Handled()
	local out = {}
	for event, list in pairs(handlers) do if next(list) then out[#out + 1] = event end end
	table.sort(out)
	return table.concat(out, " ")
end
function ns:GetModule() return mod end

-- Nav.lua's game waypoint, and Explore.lua's answer
tracked, waypoint, cleared = {}, nil, 0
explored = {}
function NewMod(char)
	mod = { db = { enabled = true, tomtom = true }, char = char or {} }
	function mod.TrackPoint(m, x, y, title) tracked[#tracked + 1] = { m = m, x = x, y = y, title = title } waypoint = { m, x, y } end
	function mod.WaypointPoint() if waypoint then return waypoint[1], waypoint[2], waypoint[3] end end
	function mod.ClearPin() waypoint = nil cleared = cleared + 1 end
	function mod.ExploreDone(m, key) return explored[key] == true end
end

-- a fake TomTom: its waypoints, its arrow, the features held off, its two public events
function NewTomTom(opts)
	opts = opts or {}
	local tt = { profile = { arrow = { arrival = opts.arrival or 15 } }, points = {}, added = {}, held = {}, callbacks = {}, pinged = 0 }
	if opts.noProfile then tt.profile = nil end
	local function Event(event, ...)
		local list = {}
		for owner, fn in pairs(tt.callbacks[event] or {}) do list[owner] = fn end
		for _, fn in pairs(list) do fn(event, ...) end
	end
	local function Add(self, m, x, y, o, how)
		local uid = { m = m, x = x, y = y, opts = o, how = how }
		self.points[uid] = true
		self.added[#self.added + 1] = uid
		if o.crazy ~= false then self.arrow = uid Event("ArrowTargetChanged", uid) end
		return uid
	end
	-- (positional, as some TomToms have it: an options table here would be taken for the callbacks)
	if not opts.noCustom then function tt:SetCustomWaypoint(m, x, y, callbacks) return Add(self, m, x, y, { callbacks = callbacks }, "custom") end end
	function tt:AddWaypoint(m, x, y, o) return Add(self, m, x, y, o or {}, "add") end
	function tt:RemoveWaypoint(uid)
		if not self.points[uid] then return end
		self.points[uid] = nil
		Event("WaypointRemoved", uid)
		if self.arrow == uid then self.arrow = nil Event("ArrowTargetChanged", nil) end
	end
	if not opts.noSuppress then
		function tt:SuppressFeature(owner, feature) self.held[feature] = owner end
		function tt:ReleaseFeature(owner, feature) if self.held[feature] == owner then self.held[feature] = nil end end
	end
	function tt:DefaultCallbacks(o)
		return { distance = { [o.arrivaldistance] = function() tt.pinged = tt.pinged + 1 end } }
	end
	function tt.RegisterCallback(owner, event, fn) tt.callbacks[event] = tt.callbacks[event] or {} tt.callbacks[event][owner] = fn end
	function tt.UnregisterCallback(owner, event) if tt.callbacks[event] then tt.callbacks[event][owner] = nil end end
	function tt:Shown()
		local n, one = 0, nil
		for uid in pairs(self.points) do n = n + 1 one = uid end
		return one, n
	end
	-- you come within `yards` of a waypoint: its distance callbacks for every range crossed
	function tt:Near(uid, yards)
		for range, fn in pairs(uid.opts.callbacks.distance) do
			if yards <= range then fn("distance", uid, range, yards, range + 10) end
		end
	end
	function tt:Callbacks(event)
		local n = 0
		for _ in pairs(tt.callbacks[event] or {}) do n = n + 1 end
		return n
	end
	TomTom = tt
	return tt
end

function LoadTour()
	local fn = assert(loadstring(TOUR_SRC, "Tour.lua"))
	fn("OpenMap", ns)
end

-- a /reload: what's saved read back as plain data (a function or a frame in it can't be), the rest of Lua's state gone
local function Plain(t)
	local out = {}
	for k, v in pairs(t) do
		assert(type(v) ~= "function" and type(v) ~= "userdata", "not saved: " .. tostring(k))
		out[k] = type(v) == "table" and Plain(v) or v
	end
	return out
end
function Reload(tomtomOpts)
	local saved = Plain(mod.char)
	handlers, TIMERS = {}, {}
	if TomTom then NewTomTom(tomtomOpts) end
	NewMod(saved)
	LoadTour()
	Fire("PLAYER_LOGIN")
	Fire("PLAYER_ENTERING_WORLD", false, true)
end

function Stops(...)
	local out = {}
	for i, s in ipairs({ ... }) do out[i] = s end
	return out
end
"""


class Base(unittest.TestCase):
    tomtom = True

    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute(STUB)
        self.lua.globals().TOUR_SRC = TOUR
        self.lua.execute(SAFE)
        self.lua.execute("NewMod()" + (" NewTomTom()" if self.tomtom else "") + " LoadTour() Fire('PLAYER_LOGIN')")

    def run_lua(self, code):
        self.lua.execute(code)

    def eval(self, code):
        return self.lua.eval(code)

    # three stops in Elwynn (1429), a place to explore, a flight master, a plain point
    def three(self):
        self.run_lua("""
            mod.TourSet({
                { kind = "explore", map = 1429, x = 0.2, y = 0.2, title = "Goldshire", piece = "a" },
                { kind = "travel", map = 1429, x = 0.6, y = 0.6, title = "Fly from here", yards = 30 },
                { kind = "point", map = 1436, x = 0.5, y = 0.5, title = "Over the border" },
            }, { from = "test" })
            mod.TourStart()
        """)

    def index(self):
        return self.eval("mod.TourState().index")


class TomTomTests(Base):
    def test_nothing_handled_without_a_tour(self):
        self.assertEqual(self.eval("Handled()"), "")
        self.assertEqual(self.eval("TomTom:Callbacks('WaypointRemoved') + TomTom:Callbacks('ArrowTargetChanged')"), 0)
        self.assertIsNone(self.eval("mod.char.tour"))
        self.assertIsNone(self.eval("(TomTom:Shown())"))

    def test_one_stop_at_a_time_in_tomtom(self):
        self.three()
        uid, n = self.eval("TomTom:Shown()")
        self.assertEqual(n, 1)
        self.assertEqual((uid.m, uid.x, uid.y, uid.how), (1429, 0.2, 0.2, "add"))
        o = uid.opts
        self.assertEqual((o.title, o["from"], o.crazy, o.silent, o.cleardistance, o.persistent), ("Goldshire", "OpenMap", True, True, 0, False))
        self.assertEqual(self.eval("TomTom.held['arrow.setclosest']"), "OpenMap")
        self.assertEqual(self.eval("#tracked"), 0)                 # (TomTom's arrow only: not the game's waypoint too)

    def test_explore_stop_done_on_the_games_word_not_its_yards(self):
        self.three()
        self.run_lua("TomTom:Near(TomTom:Shown(), 5)")
        self.assertEqual(self.index(), 1)
        self.run_lua("explored.a = true Fire('MAP_EXPLORATION_UPDATED')")
        self.assertEqual(self.index(), 2)
        uid, n = self.eval("TomTom:Shown()")
        self.assertEqual((n, uid.x, uid.opts.arrivaldistance), (1, 0.6, 30))
        self.assertEqual(self.eval("TomTom.points[TomTom.added[1]]"), None)     # (the one before taken out)

    def test_explored_from_its_edge_on_a_zone_change(self):
        # (explored far from its point: the game says so as you cross into the next subzone)
        self.three()
        self.run_lua("explored.a = true Fire('ZONE_CHANGED')")
        self.assertEqual(self.index(), 2)

    def test_criteria_updates_read_once_a_second(self):
        self.three()
        self.run_lua("""
            calls = 0
            local done = mod.ExploreDone
            mod.ExploreDone = function(...) calls = calls + 1 return done(...) end
            Fire('CRITERIA_UPDATE') Fire('CRITERIA_UPDATE') Fire('CRITERIA_UPDATE')
        """)
        self.assertEqual(self.eval("calls"), 1)
        self.run_lua("explored.a = true Wait(1.1)")
        self.assertEqual(self.eval("calls"), 2)
        self.assertEqual(self.index(), 2)

    def test_travel_and_point_stops_done_at_their_yards(self):
        self.three()
        self.run_lua("explored.a = true Fire('MAP_EXPLORATION_UPDATED')")
        self.run_lua("TomTom:Near(TomTom:Shown(), 40)")
        self.assertEqual(self.index(), 2)
        self.run_lua("TomTom:Near(TomTom:Shown(), 25)")
        self.assertEqual(self.index(), 3)
        uid = self.eval("(TomTom:Shown())")
        self.assertEqual(uid.opts.arrivaldistance, 15)              # (a point: TomTom's arrival distance)
        self.assertIsNotNone(uid.opts.callbacks.distance[15])
        self.run_lua("TomTom:Near(TomTom:Shown(), 10)")
        self.assertEqual(self.index(), 4)

    def test_tomtoms_own_callbacks_kept(self):
        # (its arrival ping at the same range as ours: both run)
        self.three()
        self.run_lua("explored.a = true Fire('MAP_EXPLORATION_UPDATED') TomTom:Near(TomTom:Shown(), 25)")
        self.run_lua("TomTom:Near(TomTom:Shown(), 10)")
        self.assertGreaterEqual(self.eval("TomTom.pinged"), 2)

    def test_arrival_distance_from_tomtoms_settings(self):
        self.run_lua("NewTomTom({ arrival = 22 }) mod.TourSet({ { kind = 'point', map = 1429, x = 0.1, y = 0.1 } }) mod.TourStart()")
        self.assertEqual(self.eval("(TomTom:Shown())").opts.arrivaldistance, 22)
        self.run_lua("mod.TourStop() NewTomTom({ noProfile = true }) mod.TourStart()")
        self.assertEqual(self.eval("(TomTom:Shown())").opts.arrivaldistance, 15)

    def test_add_waypoint_without_set_custom_waypoint(self):
        self.run_lua("mod.TourStop(true) NewTomTom({ noCustom = true })")
        self.three()
        uid = self.eval("(TomTom:Shown())")
        self.assertEqual((uid.how, uid.opts.persistent), ("add", False))

    def test_the_end_lets_go(self):
        self.three()
        self.run_lua("""
            explored.a = true Fire('MAP_EXPLORATION_UPDATED')
            TomTom:Near(TomTom:Shown(), 20) TomTom:Near(TomTom:Shown(), 5)
        """)
        st = self.eval("mod.TourState()")
        self.assertFalse(st.running)
        self.assertIsNone(st.current)
        self.assertIsNone(self.eval("TomTom.held['arrow.setclosest']"))
        self.assertIsNone(self.eval("(TomTom:Shown())"))
        self.assertEqual(self.eval("Handled()"), "")
        self.assertEqual(self.eval("TomTom:Callbacks('WaypointRemoved')"), 0)
        self.assertIn("Tour done.", list(self.eval("printed").values()))

    def test_removed_in_tomtom_skipped_and_remembered(self):
        self.three()
        self.run_lua("TomTom:RemoveWaypoint(TomTom:Shown())")
        st = self.eval("mod.TourState()")
        self.assertEqual(st.index, 2)
        self.assertTrue(st.running)
        self.assertFalse(st.paused)
        self.assertEqual(st.stops[1].done, "skipped")
        self.assertEqual(st.skipped[1].title, "Goldshire")
        self.assertEqual(self.eval("(TomTom:Shown())").x, 0.6)

    def test_another_waypoint_removed_ignored(self):
        self.three()
        self.run_lua("other = TomTom:AddWaypoint(1429, 0.9, 0.9, { crazy = false }) TomTom:RemoveWaypoint(other)")
        self.assertEqual(self.index(), 1)
        self.assertFalse(self.eval("mod.TourState().paused"))

    def test_arrow_on_another_waypoint_pauses_and_resume(self):
        self.three()
        self.run_lua("TomTom:AddWaypoint(1429, 0.9, 0.9, {})")      # (another addon's, or /way: the arrow on it)
        st = self.eval("mod.TourState()")
        self.assertTrue(st.paused)
        self.assertIsNone(self.eval("TomTom.held['arrow.setclosest']"))
        _, n = self.eval("TomTom:Shown()")
        self.assertEqual(n, 1)                                      # (theirs only: ours taken out)
        self.assertTrue(any("Tour paused" in p for p in self.eval("printed").values()))
        self.assertEqual(self.eval("Handled()"), "")
        # the menu's Resume tour, only while paused
        row = self.eval("mod.TourMenuRow(function(label, id, icon, get, set) return { label, get = get, set = set } end)")
        self.assertEqual(row[1], "Resume tour")
        self.run_lua("mod.TourMenuRow(function(_, _, _, _, set) return set end)(true)")
        self.assertFalse(self.eval("mod.TourState().paused"))
        self.assertEqual(self.eval("TomTom.held['arrow.setclosest']"), "OpenMap")
        self.assertEqual(self.eval("TomTom.arrow").x, 0.2)
        self.assertIsNone(self.eval("mod.TourMenuRow(function() return 1 end)"))

    def test_our_own_moves_neither_skip_nor_pause(self):
        # (TomTom without SuppressFeature: taking ours out sends its events as it goes on to another)
        self.run_lua("NewTomTom({ noSuppress = true })")
        self.three()
        self.run_lua("explored.a = true Fire('MAP_EXPLORATION_UPDATED')")
        st = self.eval("mod.TourState()")
        self.assertEqual((st.index, st.paused, st.stops[1].done), (2, False, "done"))

    def test_stop_lets_go(self):
        self.three()
        self.run_lua("mod.TourStop()")
        self.assertIsNone(self.eval("TomTom.held['arrow.setclosest']"))
        self.assertIsNone(self.eval("(TomTom:Shown())"))
        self.assertEqual(self.eval("Handled()"), "")
        self.assertEqual(self.eval("#mod.TourState().stops"), 3)    # (kept: started again from where it was)
        self.run_lua("mod.TourStart()")
        self.assertEqual(self.eval("(TomTom:Shown())").x, 0.2)
        self.run_lua("mod.TourStop(true)")
        self.assertIsNone(self.eval("mod.TourState()"))

    def test_in_a_fight_nothing_moves_on_then_it_catches_up(self):
        self.three()
        self.run_lua("fight = true explored.a = true Fire('MAP_EXPLORATION_UPDATED') Fire('ZONE_CHANGED')")
        self.assertEqual(self.index(), 1)
        self.run_lua("fight = false Fire('PLAYER_REGEN_ENABLED')")
        self.assertEqual(self.index(), 2)
        # (reached in the fight, walked away again: still reached)
        self.run_lua("fight = true TomTom:Near(TomTom:Shown(), 10)")
        self.assertEqual(self.index(), 2)
        self.run_lua("fight = false Fire('PLAYER_REGEN_ENABLED')")
        self.assertEqual(self.index(), 3)
        # (taken out of TomTom in a fight: skipped as it ends)
        self.run_lua("fight = true TomTom:RemoveWaypoint(TomTom:Shown())")
        self.assertEqual(self.index(), 3)
        self.run_lua("fight = false Fire('PLAYER_REGEN_ENABLED')")
        self.assertEqual(self.index(), 4)

    def test_on_a_flight_flown_over_isnt_reached_then_it_catches_up(self):
        self.three()
        self.run_lua("explored.a = true Fire('MAP_EXPLORATION_UPDATED') taxi = true TomTom:Near(TomTom:Shown(), 10)")
        self.assertEqual(self.index(), 2)
        self.run_lua("taxi = false Fire('PLAYER_CONTROL_GAINED')")   # (landed far off: not there)
        self.assertEqual(self.index(), 2)
        self.run_lua("taxi = true player.x, player.y = 0.6, 0.61 Fire('ZONE_CHANGED')")
        self.assertEqual(self.index(), 2)
        self.run_lua("taxi = false Fire('PLAYER_CONTROL_GAINED')")   # (landed at it: reached)
        self.assertEqual(self.index(), 3)

    def test_explored_ones_passed_over_on_the_way(self):
        self.run_lua("""
            explored.b = true
            mod.TourSet({
                { kind = "point", map = 1429, x = 0.1, y = 0.1 },
                { kind = "explore", map = 1429, x = 0.2, y = 0.2, piece = "b" },
                { kind = "point", map = 1429, x = 0.3, y = 0.3 },
            })
            mod.TourStart()
            TomTom:Near(TomTom:Shown(), 1)
        """)
        self.assertEqual(self.index(), 3)
        self.assertEqual(self.eval("mod.TourState().stops[2].done"), "done")

    def test_reload_puts_the_stop_in_hand_back(self):
        self.three()
        self.run_lua("explored.a = true Fire('MAP_EXPLORATION_UPDATED')")
        self.run_lua("Reload()")
        st = self.eval("mod.TourState()")
        self.assertEqual((st.index, st.running), (2, True))
        uid, n = self.eval("TomTom:Shown()")
        self.assertEqual((n, uid.x, uid.opts.arrivaldistance), (1, 0.6, 30))
        self.assertEqual(self.eval("TomTom.held['arrow.setclosest']"), "OpenMap")
        # (into an instance and out: TomTom has it still, not put in twice)
        self.run_lua("Fire('PLAYER_ENTERING_WORLD', false, false)")
        self.assertEqual(self.eval("#TomTom.added"), 1)
        # and it goes on from there
        self.run_lua("TomTom:Near(TomTom:Shown(), 20)")
        self.assertEqual(self.index(), 3)

    def test_reload_paused_or_stopped_stays_so(self):
        self.three()
        self.run_lua("mod.TourPause() Reload()")
        self.assertIsNone(self.eval("(TomTom:Shown())"))
        self.assertEqual(self.eval("Handled()"), "")
        self.assertTrue(self.eval("mod.TourState().paused"))

    def test_skip_and_add(self):
        self.three()
        self.run_lua("mod.TourSkip()")
        self.assertEqual(self.index(), 2)
        self.assertEqual(self.eval("#mod.TourState().skipped"), 1)
        self.assertEqual(self.eval("mod.TourAdd({ kind = 'point', map = 1411, x = 0.5, y = 0.5 })"), 4)
        self.assertIsNone(self.eval("mod.TourAdd({ kind = 'nope', map = 1411, x = 0.5, y = 0.5 })"))
        self.assertIsNone(self.eval("mod.TourAdd({ kind = 'point', map = 1411, x = 2, y = 0.5 })"))

    def test_set_while_running_goes_on_with_the_new_list(self):
        # (a re-plan: the skipped places brought back by the planner, the list replaced)
        self.three()
        self.run_lua("mod.TourSkip() mod.TourSet({ { kind = 'point', map = 1429, x = 0.7, y = 0.7 } })")
        st = self.eval("mod.TourState()")
        self.assertEqual((st.index, st.running, self.eval("#mod.TourState().skipped")), (1, True, 0))
        uid, n = self.eval("TomTom:Shown()")
        self.assertEqual((n, uid.x), (1, 0.7))

    def test_hooks_hear_each_change(self):
        self.run_lua("heard = {} tinsert = table.insert tinsert(mod.tourHooks, function(why) heard[#heard + 1] = why end)")
        self.three()
        self.run_lua("mod.TourPause() mod.TourResume() mod.TourSkip() mod.TourStop()")
        self.assertEqual(list(self.eval("heard").values()), ["set", "start", "pause", "resume", "skip", "stop"])


class TomTomOffTests(Base):
    """no TomTom (or "TomTom waypoint too" off): the game's waypoint, a slow distance check while a tour runs"""
    tomtom = False

    def test_the_games_waypoint_and_a_slow_check(self):
        self.three()
        self.assertEqual(self.eval("#tracked"), 1)
        t = self.eval("tracked[1]")
        self.assertEqual((t.m, t.x, t.y, t.title), (1429, 0.2, 0.2, "Goldshire"))
        self.assertEqual(self.eval("Tickers()"), 1)
        self.run_lua("explored.a = true Fire('MAP_EXPLORATION_UPDATED')")
        self.assertEqual(self.eval("tracked[2].x"), 0.6)
        self.run_lua("player.x, player.y = 0.6, 0.62 Wait(3.5)")      # (20 yards off: within its 30)
        self.assertEqual(self.index(), 3)
        self.assertEqual(self.eval("tracked[3].m"), 1436)
        self.run_lua("player.map, player.x, player.y = 1436, 0.5, 0.505 Fire('ZONE_CHANGED_NEW_AREA')")
        self.assertFalse(self.eval("mod.TourState().running"))
        self.assertEqual(self.eval("Tickers()"), 0)
        self.assertEqual(self.eval("cleared"), 1)                    # (the game's waypoint on our last stop: taken off)
        self.assertEqual(self.eval("Handled()"), "")

    def test_not_on_another_continent(self):
        self.run_lua("mod.TourSet({ { kind = 'point', map = 1411, x = 0.5, y = 0.5 } }) mod.TourStart() Wait(10)")
        self.assertEqual(self.index(), 1)

    def test_tomtom_there_but_its_option_off(self):
        self.run_lua("NewTomTom() mod.db.tomtom = false")
        self.three()
        self.assertIsNone(self.eval("(TomTom:Shown())"))
        self.assertEqual(self.eval("#tracked"), 1)

    def test_stop_leaves_a_waypoint_the_player_set(self):
        self.three()
        self.run_lua("waypoint = { 1411, 0.1, 0.1 } mod.TourStop()")
        self.assertEqual(self.eval("cleared"), 0)
        self.assertEqual(self.eval("Tickers()"), 0)

    def test_reload_sets_the_games_waypoint_again(self):
        self.three()
        self.run_lua("Reload()")
        self.assertEqual(self.eval("tracked[#tracked].x"), 0.2)
        self.assertEqual(self.eval("Tickers()"), 1)


class FollowInOrderTests(Base):
    """the Pins list's Follow in order (Pins.lua): its pins, in the list's order, as point stops"""

    def setUp(self):
        super().setUp()
        code = chunk(PINS, "local function Remove(p)", "--------------------------------------------------------------------------------\n-- On the map")
        code += chunk(PINS, "-- the tour running is the Pins list's own", "RefreshList = function()")
        self.run_lua("""
            pins = { list = {
                { id = 7, map = 1436, x = 0.4, y = 0.4, note = "" },
                { id = 3, map = 1429, x = 0.1, y = 0.2, note = "Mine" },
                { id = 9, map = 1429, x = 0.3, y = 0.3, note = "Herbs" },
            } }
            tinsert, tremove = table.insert, table.remove
            local fresh = {}
            local function DB() return pins end
            local function Followed() return false end
            local function ZoneName(id) return "Zone " .. id end
        """ + code + "\n_G.FollowInOrder, _G.Drop, _G.PinsTour = FollowInOrder, Drop, PinsTour\n")

    def test_the_pins_in_the_lists_order(self):
        self.run_lua("FollowInOrder()")
        st = self.eval("mod.TourState()")
        self.assertEqual(st.info["from"], "pins")
        got = [(s.kind, s.map, s.x, s.y, s.pin, s.title) for _, s in sorted(st.stops.items())]
        self.assertEqual(got, [("point", 1436, 0.4, 0.4, 7, "Zone 1436"), ("point", 1429, 0.1, 0.2, 3, "Mine"),
                               ("point", 1429, 0.3, 0.3, 9, "Herbs")])
        self.assertTrue(self.eval("PinsTour()"))
        self.assertEqual(self.eval("(TomTom:Shown())").m, 1436)
        self.run_lua("TomTom:Near(TomTom:Shown(), 3)")
        self.assertEqual(self.eval("(TomTom:Shown())").opts.title, "Mine")

    def test_again_it_stops(self):
        self.run_lua("FollowInOrder() FollowInOrder()")
        self.assertIsNone(self.eval("mod.TourState()"))
        self.assertIsNone(self.eval("(TomTom:Shown())"))

    def test_a_pin_deleted_while_queued_is_skipped(self):
        self.run_lua("FollowInOrder() Drop(pins.list[2])")         # (the second: not in hand yet)
        self.assertEqual(self.eval("mod.TourState().stops[2].done"), "skipped")
        self.assertEqual(self.eval("(TomTom:Shown())").m, 1436)
        self.run_lua("TomTom:Near(TomTom:Shown(), 3)")
        self.assertEqual(self.eval("(TomTom:Shown())").opts.title, "Herbs")
        self.run_lua("Drop(pins.list[2])")                         # (Herbs, in hand: the tour's end)
        self.assertFalse(self.eval("mod.TourState().running"))
        self.assertIsNone(self.eval("(TomTom:Shown())"))
        self.assertEqual(self.eval("#mod.TourState().skipped"), 0)   # (gone: nothing to bring back)

    def test_another_tour_running_isnt_the_lists(self):
        self.three()
        self.assertFalse(self.eval("PinsTour()"))


class KeptTests(Base):
    """what a caller keeps with the tour (its info): plain values, and tables of them one level deep"""

    def test_info_kept_as_saved(self):
        self.run_lua("""
            mod.TourSet({ { kind = 'point', map = 1429, x = 0.1, y = 0.1 } },
                { from = 'explore', scope = 'all', maps = { [1429] = true, [1436] = true }, singles = { '1411:f' },
                  deep = { { 1 } }, fn = print, odd = { a = print } })
        """)
        info = self.eval("mod.TourState().info")
        self.assertEqual((info["from"], info.scope, info.maps[1429], info.maps[1436], info.singles[1]),
                         ("explore", "all", True, True, "1411:f"))
        self.assertIsNone(info.fn)
        self.assertEqual(self.eval("next(mod.TourState().info.deep)"), None)     # (a table in it: left out)
        self.assertEqual(self.eval("next(mod.TourState().info.odd)"), None)
        self.run_lua("Reload()")
        self.assertTrue(self.eval("mod.TourState().info.maps[1436]"))

    def test_add_with_info_replaces_it(self):
        self.run_lua("mod.TourSet({ { kind = 'point', map = 1429, x = 0.1, y = 0.1 } }, { from = 'pins' })")
        self.run_lua("mod.TourAdd({ kind = 'point', map = 1429, x = 0.2, y = 0.2 })")
        self.assertEqual(self.eval("mod.TourState().info['from']"), "pins")
        self.run_lua("mod.TourAdd({ kind = 'point', map = 1429, x = 0.3, y = 0.3 }, { from = 'explore', singles = { 'x' } })")
        self.assertEqual((self.eval("mod.TourState().info['from']"), self.eval("mod.TourState().info.singles[1]")), ("explore", "x"))
        self.assertEqual(self.eval("#mod.TourState().stops"), 3)


if __name__ == "__main__":
    unittest.main()
