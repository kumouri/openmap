--------------------------------------------------------------------------------
-- The tour: an ordered list of stops, followed one at a time, kept per character (OpenMapCharDB:
-- worldmap -> tour) through a /reload and a logout. Nothing is made and no event is handled until a list
-- is started: the Pins list's Follow in order starts one of your pins (Pins.lua); the exploration tour's
-- picker, or a Shift-click on a place to explore, one of places (TourPicker.lua, WoW Forever's).
--   with TomTom   one stop at a time in TomTom (AddWaypoint, persistent off: never in its saved list), its arrow
--                 on it and a distance callback at the stop's yards; TomTom's "next closest waypoint" held
--                 off while the tour runs (SuppressFeature: for the session, the player's setting as it is).
--                 Our stop removed in TomTom: skipped, and the next one in. TomTom's arrow put on another
--                 waypoint: the tour pauses (the map's menu has "Resume tour" then)
--   without       (or with "TomTom waypoint too" off) the game's waypoint (Nav.lua's TrackPoint), and a
--                 distance check as you change zones and every few seconds, only while a tour runs
--   kinds         explore: done when the game says the place is explored (Explore.lua's ExploreDone),
--                 wherever you are; travel: done at its yards; point: at TomTom's arrival distance
--   waits         nothing moves on in a fight or on a flight: it catches up after
-- A stop: { kind, map (uiMapID), x, y (0..1 on it), title, yards, piece (explore: Explore.lua's key), warn
-- (a line to show with it: a level warning), pin (a map pin's id: Pins.lua) }; done = "done" or "skipped"
-- once it's passed. For the panel, the picker and the planner: mod.TourSet, TourAdd, TourStart, TourPause,
-- TourResume, TourStop, TourSkip, TourState and mod.tourHooks (ARCHITECTURE.md).
--------------------------------------------------------------------------------

local _, ns = ...
local mod = ns:GetModule("worldmap")
local Safe, L = ns.Safe, ns.L

local OWNER = "OpenMap"         -- (TomTom's name for what's ours: the feature it holds off, its waypoint's "from")
local ARRIVAL = 15              -- yards: TomTom's own arrival distance, when its settings can't be read
local TICK = 3                  -- seconds between distance checks without TomTom
local CRITERIA_GAP = 1          -- seconds: CRITERIA_UPDATE comes often, read once a second at most
local KINDS = { explore = true, travel = true, point = true }

mod.tourHooks = {}              -- fn(why) after the tour changes: "set", "add", "start", "next", "skip", "pause",
                                --  "resume", "stop", "end" (a panel redraws)

local owner, ttOwner = {}, {}   -- (the game's events', TomTom's callbacks': only while a tour runs)
local armed = false
local uid                       -- our stop's waypoint in TomTom
local shown                     -- the stop shown, in TomTom or as the game's waypoint
local viaGame = false           -- shown as the game's waypoint (no TomTom)
local moving = false            -- our own waypoint being taken out and the next put in: TomTom's events are ours
local held = false              -- TomTom's arrow.setclosest held off
local ticker
local reached = false           -- the stop in hand reached in a fight: passed as it ends
local skipDue = false           -- our stop taken out of TomTom in a fight or on a flight: skipped after
local criteriaAt, criteriaDue = 0, false
local Next, Check               -- (below)

local function Tour() return mod.char and mod.char.tour end
local function Current()
	local t = Tour()
	return t and t.stops[t.index], t
end
local function Running()
	local t = Tour()
	return t and t.running and not t.paused and t.stops[t.index] ~= nil or false
end

-- in a fight or on a flight: nothing moves on (flown over, a stop isn't reached)
local function OnTaxi() return Safe.Call(UnitOnTaxi, "player") == true end
local function Busy() return InCombatLockdown() or OnTaxi() end

local function Changed(why)
	for _, fn in ipairs(mod.tourHooks) do
		local ok, err = pcall(fn, why)
		if not ok then geterrorhandler()(err) end
	end
	if mod.RefreshPanel then mod:RefreshPanel() end     -- (the menu's Resume tour)
end

local function Title(stop)
	if stop.title and stop.title ~= "" then return stop.title end
	local info = C_Map.GetMapInfo(stop.map)
	return info and info.name or OWNER
end

--------------------------------------------------------------------------------
-- Where you are, and the stops' "done"
--------------------------------------------------------------------------------

-- yards from you to a point on a map; nil off its continent, or where the game doesn't say
local function YardsTo(mapID, x, y)
	if not (C_Map.GetWorldPosFromMapPos and CreateVector2D) then return end
	local here, px, _, pos = Safe.PlayerPos()
	if not (here and px and pos) then return end
	local ok1, c1, w1 = pcall(C_Map.GetWorldPosFromMapPos, here, pos)
	local ok2, c2, w2 = pcall(C_Map.GetWorldPosFromMapPos, mapID, CreateVector2D(x, y))
	c1, c2 = Safe.Value(c1), Safe.Value(c2)
	if not (ok1 and ok2) or c1 == nil or c1 ~= c2 then return end
	local ax, ay = Safe.XY(w1)
	local bx, by = Safe.XY(w2)
	if not (ax and bx) then return end
	return math.sqrt((ax - bx) ^ 2 + (ay - by) ^ 2)
end

-- TomTom's arrival distance (its Waypoint Arrow settings), else its default
local function Arrival()
	local tt = _G.TomTom
	local arrow = type(tt) == "table" and type(tt.profile) == "table" and tt.profile.arrow
	local yards = type(arrow) == "table" and arrow.arrival
	return type(yards) == "number" and yards > 0 and yards or ARRIVAL
end
local function Yards(stop) return stop.yards or Arrival() end

local function Explored(stop)
	if stop.kind ~= "explore" or not mod.ExploreDone then return false end
	local ok, done = pcall(mod.ExploreDone, stop.map, stop.piece)
	return ok and done == true
end

--------------------------------------------------------------------------------
-- The stop in hand: in TomTom, else the game's waypoint
--------------------------------------------------------------------------------

-- TomTom, when it's there and OpenMap's "TomTom waypoint too" is on (Nav.lua)
local function TT()
	local tt = _G.TomTom
	if type(tt) ~= "table" or mod.db.tomtom == false then return end
	if type(tt.AddWaypoint) ~= "function" then return end
	return tt
end

-- TomTom's arrow left on our stop as ours goes (on) or let go to its closest waypoint again (off)
local function Hold(on)
	local tt = _G.TomTom
	if on == held or type(tt) ~= "table" then return end
	local fn = on and tt.SuppressFeature or tt.ReleaseFeature
	if type(fn) ~= "function" then return end
	pcall(fn, tt, OWNER, "arrow.setclosest")
	held = on
end

local function Tick(on)
	if on and not ticker then ticker = C_Timer.NewTicker(TICK, function() Check() end)
	elseif not on and ticker then ticker:Cancel() ticker = nil end
end

local function SamePlace(stop, mapID, x, y)
	return mapID == stop.map and x and math.abs(x - stop.x) < 1e-3 and math.abs(y - stop.y) < 1e-3
end

-- the stop shown taken off: out of TomTom; and the game's waypoint too, if it's still ours (keepGame: not, as the
-- next stop's replaces it)
local function Unshow(keepGame)
	local tt, id = _G.TomTom, uid
	uid = nil                     -- (first: TomTom's WaypointRemoved for it is then not the player's)
	moving = true
	if id and type(tt) == "table" and type(tt.RemoveWaypoint) == "function" then pcall(tt.RemoveWaypoint, tt, id) end
	moving = false
	if viaGame and not keepGame and shown and mod.WaypointPoint and mod.ClearPin then
		local mapID, x, y = mod.WaypointPoint()
		if SamePlace(shown, mapID, x, y) then mod.ClearPin() end
	end
	viaGame, shown = false, nil
	Tick(false)
end

-- our stop's distance callback: reached (an explore stop only when the game says so)
local function Arrived(id)
	if id == nil or id ~= uid or not Running() then return end
	local stop = Current()
	if stop.kind == "explore" then Check() return end
	if InCombatLockdown() then reached = true return end
	if OnTaxi() then return end
	Next("next", "done")
end

local function Show()
	local stop = Current()
	Unshow(true)
	if not stop then return end
	shown = stop
	local tt = TT()
	if tt then
		Hold(true)
		local yards = Yards(stop)
		local opts = { title = Title(stop), from = OWNER, persistent = false, crazy = true, silent = true,
			minimap = true, world = true, cleardistance = 0, arrivaldistance = yards }
		-- (TomTom's own callbacks kept, its tooltips and its arrival ping: ours added at the stop's yards)
		local callbacks
		if type(tt.DefaultCallbacks) == "function" then
			local ok, cb = pcall(tt.DefaultCallbacks, tt, opts)
			if ok and type(cb) == "table" then callbacks = cb end
		end
		callbacks = callbacks or {}
		if type(callbacks.distance) ~= "table" then callbacks.distance = {} end
		local theirs = callbacks.distance[yards]
		callbacks.distance[yards] = function(event, id, ...)
			if theirs then pcall(theirs, event, id, ...) end
			Arrived(id)
		end
		opts.callbacks = callbacks
		moving = true
		-- (AddWaypoint's options table, not SetCustomWaypoint: its arguments are positional in some TomToms)
		local ok, id = pcall(tt.AddWaypoint, tt, stop.map, stop.x, stop.y, opts)
		moving = false
		if ok and id then uid = id return end
		Hold(false)               -- (TomTom took no waypoint there: the game's, below)
	end
	viaGame = true
	if mod.TrackPoint then mod.TrackPoint(stop.map, stop.x, stop.y, Title(stop)) end
	Tick(true)
end

--------------------------------------------------------------------------------
-- Moving on
--------------------------------------------------------------------------------

local function Disarm()
	if not armed then return end
	armed = false
	for _, e in ipairs({ "ZONE_CHANGED", "ZONE_CHANGED_NEW_AREA", "ZONE_CHANGED_INDOORS", "MAP_EXPLORATION_UPDATED",
		"CRITERIA_UPDATE", "PLAYER_REGEN_ENABLED", "PLAYER_CONTROL_GAINED", "PLAYER_ENTERING_WORLD" }) do
		ns.UnregisterEvent(owner, e)
	end
	local tt = _G.TomTom
	if type(tt) == "table" and type(tt.UnregisterCallback) == "function" then
		pcall(tt.UnregisterCallback, ttOwner, "WaypointRemoved")
		pcall(tt.UnregisterCallback, ttOwner, "ArrowTargetChanged")
	end
	reached, skipDue = false, false
end

-- the tour off TomTom and the map: stopped, paused or at its end
local function Let(keepGame)
	Unshow(keepGame)
	Hold(false)
	Disarm()
end

local function End()
	local t = Tour()
	t.running, t.paused = false, false
	Let(false)
	local skipped = 0
	for _, s in ipairs(t.stops) do if s.done == "skipped" then skipped = skipped + 1 end end
	if skipped > 0 then ns:Print(L["Tour done (skipped: %d)."], skipped) else ns:Print(L["Tour done."]) end
end

-- the stop in hand passed (how: "done" or "skipped"), then on to the next one left: places explored since they
-- were queued are passed over too. Shown, unless the tour is paused
Next = function(why, how)
	local t = Tour()
	if not t then return end
	local stop = t.stops[t.index]
	if how and stop then
		stop.done = how
		if how == "skipped" then t.skipped[#t.skipped + 1] = stop end
		t.index = t.index + 1
	end
	reached, skipDue = false, false
	while t.stops[t.index] do
		local s = t.stops[t.index]
		if not s.done and Explored(s) then s.done = "done" end
		if not s.done then break end
		t.index = t.index + 1
	end
	if not t.stops[t.index] then
		if t.running then End() why = "end" end
	elseif t.running and not t.paused then
		Show()
	end
	Changed(why)
end

-- the stop in hand checked: explored, reached (in a fight, or flown to), taken out of TomTom in a fight
Check = function()
	if not Running() or Busy() then return end
	if skipDue then Next("skip", "skipped") return end
	local stop = Current()
	if stop.kind == "explore" then
		if Explored(stop) then Next("next", "done") end
	elseif reached then
		Next("next", "done")
	else
		local yards = YardsTo(stop.map, stop.x, stop.y)
		if yards and yards <= Yards(stop) then Next("next", "done") end
	end
end

local function Criteria()
	local now = GetTime()
	if now - criteriaAt >= CRITERIA_GAP then
		criteriaAt = now
		Check()
	elseif not criteriaDue then
		criteriaDue = true
		C_Timer.After(CRITERIA_GAP, function()
			criteriaDue, criteriaAt = false, GetTime()
			Check()
		end)
	end
end

-- TomTom's events: our stop removed (the player's: skipped), its arrow on another waypoint (paused)
local function Ours(...)
	for i = 1, select("#", ...) do
		if uid ~= nil and select(i, ...) == uid then return true end
	end
	return false
end
local function Removed(_, ...)
	if moving or not Ours(...) then return end
	uid = nil                     -- (gone from TomTom already)
	if not Running() then return end
	if Busy() then skipDue = true return end
	ns:Print(L["Skipped: %s. On to the next stop."], Title(Current()))
	Next("skip", "skipped")
end
local function Retargeted(_, ...)
	if moving or not uid or not Running() or Ours(...) then return end
	local other = false
	for i = 1, select("#", ...) do if select(i, ...) ~= nil then other = true end end
	if not other then return end  -- (the arrow cleared: nothing chosen instead)
	if mod.TourPause() then ns:Print(L["Tour paused: TomTom's arrow is on another waypoint. Resume it from the map's menu."]) end
end

-- into the world (a /reload, a login): the stop in hand back in TomTom, or as the game's waypoint
local function Entered()
	if Running() and not uid and not viaGame then
		Show()
		Check()
	end
end

local function Arm()
	if armed then return end
	armed = true
	for _, e in ipairs({ "ZONE_CHANGED", "ZONE_CHANGED_NEW_AREA", "ZONE_CHANGED_INDOORS", "MAP_EXPLORATION_UPDATED",
		"PLAYER_REGEN_ENABLED", "PLAYER_CONTROL_GAINED" }) do
		ns.RegisterEvent(owner, e, function() Check() end)
	end
	ns.RegisterEvent(owner, "CRITERIA_UPDATE", Criteria)
	ns.RegisterEvent(owner, "PLAYER_ENTERING_WORLD", Entered)
	local tt = _G.TomTom
	if type(tt) == "table" and type(tt.RegisterCallback) == "function" then
		pcall(tt.RegisterCallback, ttOwner, "WaypointRemoved", Removed)
		pcall(tt.RegisterCallback, ttOwner, "ArrowTargetChanged", Retargeted)
	end
end

--------------------------------------------------------------------------------
-- For the panel, the picker and the planner (and the Pins list)
--------------------------------------------------------------------------------

-- a stop as it's kept: its own plain fields, checked (nil: not a stop)
local function Plain(s)
	if type(s) ~= "table" or not KINDS[s.kind] or type(s.map) ~= "number" then return end
	if not (Safe.Finite(s.x, s.y) and s.x >= 0 and s.x <= 1 and s.y >= 0 and s.y <= 1) then return end
	return { kind = s.kind, map = s.map, x = s.x, y = s.y,
		title = type(s.title) == "string" and s.title or nil,
		yards = type(s.yards) == "number" and Safe.Finite(s.yards) and s.yards > 0 and s.yards or nil,
		piece = (type(s.piece) == "string" or type(s.piece) == "number") and s.piece or nil,
		warn = type(s.warn) == "string" and s.warn or nil,
		pin = type(s.pin) == "number" and s.pin or nil }
end

-- what the caller keeps with a tour, as it's saved: plain values, and tables of plain values one level deep
-- (the picker's zones, { [mapID] = true }); anything else left out
local function Simple(v) local k = type(v) return k == "string" or k == "number" or k == "boolean" end
local function Keep(info)
	local keep = {}
	for k, v in pairs(type(info) == "table" and info or {}) do
		if Simple(v) then keep[k] = v
		elseif type(v) == "table" then
			local t = {}
			for a, b in pairs(v) do if Simple(a) and Simple(b) then t[a] = b end end
			keep[k] = t
		end
	end
	return keep
end

-- the tour's whole list, replacing the one before (its skipped places too: a re-plan brings them back).
-- `info`: what the caller keeps with it ({ from = "pins" }; Keep, above). A tour running goes on with the new
-- list. The number of stops taken
function mod.TourSet(stops, info)
	if not mod.char then return 0 end
	local was = Tour()
	local going = was and was.running and not was.paused
	if was and was.running then Let(true) end
	local list = {}
	for _, s in ipairs(type(stops) == "table" and stops or {}) do list[#list + 1] = Plain(s) end
	mod.char.tour = { stops = list, index = 1, running = false, paused = false, skipped = {}, info = Keep(info) }
	Changed("set")
	if going then mod.TourStart() end
	return #list
end

-- a stop at the end (a tour of it alone if there's none); its place in the list, or nil. `info`, if given,
-- replaces what's kept with the tour (the picker's: the place added to its scope)
function mod.TourAdd(stop, info)
	local s = Plain(stop)
	if not s or not mod.char then return end
	local t = Tour()
	if not t then
		t = { stops = {}, index = 1, running = false, paused = false, skipped = {}, info = {} }
		mod.char.tour = t
	end
	t.stops[#t.stops + 1] = s
	if info ~= nil then t.info = Keep(info) end
	Changed("add")
	return #t.stops
end

-- followed from the stop in hand; false when there's none left
function mod.TourStart()
	local t = Tour()
	if not t or not t.stops[t.index] then return false end
	t.running, t.paused = true, false
	Arm()
	Next("start")
	if Running() then Check() end
	return t.running
end

function mod.TourPause()
	local t = Tour()
	if not (t and t.running) or t.paused then return false end
	t.paused = true
	Let(true)                     -- (the game's waypoint left: it may be the player's own by now)
	Changed("pause")
	return true
end

function mod.TourResume()
	local t = Tour()
	if not (t and t.running and t.paused) then return false end
	t.paused = false
	Arm()
	Next("resume")                -- (places explored meanwhile passed over)
	if Running() then Check() end
	return true
end

-- stopped: nothing of it in TomTom or on the map; its list kept for a start again (forget: the list gone too)
function mod.TourStop(forget)
	local t = Tour()
	if not t then return false end
	t.running, t.paused = false, false
	Let(false)
	if forget then mod.char.tour = nil end
	Changed("stop")
	return true
end

-- the stop in hand skipped, as the player asks (at once, in a fight too)
function mod.TourSkip()
	if not Running() then return false end
	Next("skip", "skipped")
	return true
end

-- a map pin deleted (Pins.lua): its stops passed over, not kept with the skipped places (it's gone)
function mod.TourDropPin(id)
	local t = Tour()
	if not t or id == nil then return end
	local now = false
	for i = t.index, #t.stops do
		local s = t.stops[i]
		if s.pin == id and not s.done then
			s.done = "skipped"
			if i == t.index then now = true end
		end
	end
	if now then Next("skip") end
end

-- the tour as it is (nil: none): stops (each with done once passed), index (the stop in hand), running, paused,
-- skipped (the places skipped, for a re-plan), info. Read only: change it with the calls above
function mod.TourState()
	local t = Tour()
	if not t then return end
	return { stops = t.stops, index = t.index, current = t.stops[t.index], running = t.running, paused = t.paused,
		skipped = t.skipped, info = t.info }
end

-- the map's menu: "Resume tour" while one is paused (Panel.lua's Rows; nil the rest of the time)
function mod.TourMenuRow(row)
	local t = Tour()
	if not (t and t.running and t.paused) then return end
	return row(L["Resume tour"], nil, { texture = "Interface\\Icons\\Ability_Hunter_Pathfinding", icon = true },
		function() return false end, function(on) if on then mod.TourResume() end end)
end

-- at login: a tour that was running goes on (its stop back in TomTom once you're in the world)
local login = {}
ns.RegisterEvent(login, "PLAYER_LOGIN", function()
	ns.UnregisterEvent(login, "PLAYER_LOGIN")
	if mod.db and mod.db.enabled ~= false and Running() then Arm() end
end)
