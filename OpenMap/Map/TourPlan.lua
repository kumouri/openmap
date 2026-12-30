--------------------------------------------------------------------------------
-- The tour's planner (WoW Forever's toc only): an order for the places to explore and the travel between them,
-- counted in estimated seconds, as a list of Tour.lua's stops. Nothing is made and no event handled until a plan
-- is asked for (or an explore tour planned before is running).
--   a leg      the cheapest of: walking, the straight line x ROAD at your speed (mounted: GetUnitSpeed's run
--              speed; else RUN); flying between learned flight masters (Flights.lua's: your measured time, else
--              the path's length at its speed), walking to and from them; your faction's boats and zeppelins
--              (Places.lua's docks and sailings, Routes.lua's faction for each), SAIL_WAIT plus the voyage; and,
--              once a plan where it saves HEARTH_SAVES, the hearthstone off cooldown: HEARTH s to your bind point (the
--              inn Nav.lua noted as you bound, else GetBindLocation's innkeeper in Questie's database, Townsfolk.lua's;
--              neither: not counted). An unlearned flight master a walk passes within LEARN_DETOUR seconds of is
--              learned on the way ("Learn the flight path at ...") and flown from after. No mage portals
--   order      three levels: the continents (yours finished, then one crossing, by the sailing that makes the
--              cheapest whole); a continent's zones (an open path from you to that dock, between their places'
--              middles); a zone's places (an open path, walking, from where you arrive to the place nearest the
--              next zone). Each: nearest neighbour, then 2-opt and Or-opt until nothing improves; and the plan of
--              nearest neighbours alone kept instead if it's cheaper. Ties go to the first, so it's the same each time
--   levels     never what orders it: a leg whose walked or sailed ground (every SAMPLE yards, and its end) is in
--              a zone whose lowest level (Levels.lua) is more than LEVEL_GAP above yours warns on its stop.
--              Flown over isn't through
--   time       a coroutine, BUDGET ms of work a frame (C_Timer.After(0): no OnUpdate), waiting out a fight
--   re-plan    while an explore tour runs: a place explored before its turn, that zone again; landing after a
--              flight OFF_YARDS off the leg, or OFF_YARDS off it for OFF_SECONDS (a check every OFF_TICK s),
--              the rest of the continent from where you are; mod.TourReplan the rest, the skipped back in
-- For the tour's panel and picker: mod.TourPlan(places, opts, done) and mod.TourReplan() (ARCHITECTURE.md).
--------------------------------------------------------------------------------

local _, ns = ...
local mod = ns:GetModule("worldmap")
local Safe, L = ns.Safe, ns.L

local ROAD = 1.3                -- the straight line times this, for roads and hills (to tune in game)
local RUN = 7                   -- yards a second on foot
local FLY_SPEED = 30            -- yards a second flown, where Flights.lua's times aren't there (its SPEED)
local FLY_EXTRA = 10            -- seconds a flight takes besides the flying: the flight master, taking off, landing
local NEAR = 4                  -- the learned flight masters nearest each end of a leg tried for it
local SAIL_WAIT = 90            -- seconds waiting for a boat or zeppelin, on average (to tune in game)
local SAIL_SPEED = 20           -- yards a second sailed
local SEA = 60                  -- seconds for each stretch of open sea between two continents' maps (not in the ways)
local VOYAGE = 180              -- seconds a sailing takes whose way isn't in the tables
local DOCK_NEAR = 1000          -- yards a dock may be from its sailing's way
local HEARTH = 40               -- seconds: the hearthstone's cast and the loading screen
local HEARTH_SAVES = 300        -- seconds it must save to be used (its cooldown is an hour: not spent on a minute)
local HEARTHSTONE = 6948
local LEARN_DETOUR = 60         -- seconds off a walk an unlearned flight master may be, to be learned on the way
local LEVEL_GAP = 3             -- a zone's lowest level more than this above yours warns
local SAMPLE = 100              -- yards between the points of a leg asked for their zone
local CELL = 50                 -- yards: points this close share their zone's answer
local NAMED = 1500              -- yards a dock is named after the flight master nearest it, within this
local BUDGET = 4                -- ms of planning a frame
local CHECK = 50                -- work done between looks at the clock
local PASSES = 50               -- 2-opt and Or-opt rounds at most (each improves, so it ends anyway)
local OFF_YARDS, OFF_SECONDS, OFF_TICK = 300, 20, 5
local YARDS = { fly = 20, learn = 15, sail = 30, hearth = 60 }   -- a travel stop is done this near
local CONTINENT_MAP = { [0] = 1415, [1] = 1414 }                 -- (the Eastern Kingdoms, Kalimdor)
local EPS, HUGE = 1e-6, math.huge
local LEVELS = ns.MapLevels or {}

--------------------------------------------------------------------------------
-- A slice of work a frame
--------------------------------------------------------------------------------

local sliceStart, worked, sinceLook = 0, 0, 0

-- n units of work done; past BUDGET ms this frame, the rest waits for the next (only inside a plan's coroutine)
local function Work(n)
	worked, sinceLook = worked + n, sinceLook + n
	if sinceLook < CHECK then return end
	sinceLook = 0
	if coroutine.running() and debugprofilestop() - sliceStart >= BUDGET then coroutine.yield() end
end

--------------------------------------------------------------------------------
-- Places in yards: { continent, x, y } (the game's world positions, as the flight network's)
--------------------------------------------------------------------------------

local function Dist(a, b)
	local dx, dy = a[2] - b[2], a[3] - b[3]
	return math.sqrt(dx * dx + dy * dy)
end

-- a point on a map (0..1) in yards, nil where the game doesn't say (or not on the two continents)
local function World(mapID, x, y)
	if type(mapID) ~= "number" or not Safe.Finite(x, y) or not (C_Map.GetWorldPosFromMapPos and CreateVector2D) then return end
	local ok, c, pos = pcall(C_Map.GetWorldPosFromMapPos, mapID, CreateVector2D(x, y))
	if not ok then return end
	c = Safe.Value(c)
	local wx, wy = Safe.XY(pos)
	if not (wx and CONTINENT_MAP[c]) then return end
	return { c, wx, wy }
end

local function Pos(p, mapID)
	local ok, _, pos = pcall(C_Map.GetMapPosFromWorldPos, p[1], CreateVector2D(p[2], p[3]), mapID)
	if ok then return Safe.XY(pos) end
end

-- the map at a point (a zone or a city: the game's, under its continent's map) and where on it; the
-- continent's map where there's none. nil where the game can't say
local function MapAt(p)
	local cont = CONTINENT_MAP[p[1]]
	if not (cont and C_Map.GetMapPosFromWorldPos and CreateVector2D) then return end
	local x, y = Pos(p, cont)
	if not x then return end
	local info = C_Map.GetMapInfoAtPosition and Safe.Call(C_Map.GetMapInfoAtPosition, cont, x, y)
	local id = type(info) == "table" and info.mapID
	if id and id ~= cont then
		local zx, zy = Pos(p, id)
		if zx and zx >= 0 and zx <= 1 and zy >= 0 and zy <= 1 then return id, zx, zy end
	end
	if x >= 0 and x <= 1 and y >= 0 and y <= 1 then return cont, x, y end
end

-- the zone with a level range at a point (a city's: its zone's), false if none; kept for the plan, per CELL
local function LevelZone(P, p)
	local key = p[1] .. ":" .. math.floor(p[2] / CELL) .. ":" .. math.floor(p[3] / CELL)
	local z = P.zoneAt[key]
	if z ~= nil then return z end
	local id = MapAt(p)
	for _ = 1, 4 do
		if not id or LEVELS[id] then break end
		local city = ns.MapCityZones and ns.MapCityZones[id]
		local info = not city and Safe.Call(C_Map.GetMapInfo, id)
		id = city or type(info) == "table" and info.parentMapID or nil
	end
	z = id and LEVELS[id] and id or false
	P.zoneAt[key] = z
	Work(2)
	return z
end

local function ZoneName(mapID)
	local info = Safe.Call(C_Map.GetMapInfo, mapID)
	return type(info) == "table" and info.name or "?"
end

local function Short(name)
	if mod.FlightShort and type(name) == "string" then return mod.FlightShort(name) end
	return name or "?"
end

-- a dock's name: the flight master's nearest it (any faction's), else its zone's
local function DockName(p)
	local best, bd
	for _, n in pairs(ns.MapFlights and ns.MapFlights.nodes or {}) do
		if n[2] == p[1] then
			local d = Dist(p, { n[2], n[3], n[4] })
			if d < NAMED and (not bd or d < bd) then best, bd = n[1], d end
		end
	end
	if best then return Short(best) end
	local id = MapAt(p)
	return id and ZoneName(id) or "?"
end

--------------------------------------------------------------------------------
-- What travel there is for this character
--------------------------------------------------------------------------------

-- the flight masters of your faction (and your class's own), the paths between them, the learned ones
local function Network(P)
	P.nodes, P.at, P.edges, P.learned0 = {}, {}, {}, {}
	local F = ns.MapFlights
	if not F then return end
	local bitMine = Safe.Call(UnitFactionGroup, "player") == "Horde" and 2 or 1
	local class = select(2, UnitClass("player"))
	local learned = mod.FlightsLearned and mod.FlightsLearned() or {}
	local ids = {}
	for id in pairs(F.nodes) do ids[#ids + 1] = id end
	table.sort(ids)
	for _, id in ipairs(ids) do
		local n = F.nodes[id]
		if CONTINENT_MAP[n[2]] and bit.band(n[5], bitMine) ~= 0 and (not n[6] or n[6] == class) then
			P.nodes[#P.nodes + 1] = id
			P.at[id] = { n[2], n[3], n[4] }
			if learned[id] then P.learned0[id] = true end
		end
	end
	for _, path in ipairs(F.paths or {}) do
		local a, b = path[1], path[2]
		if P.at[a] and P.at[b] then
			local secs = mod.FlightLegTime and mod.FlightLegTime(path) or path[3] / FLY_SPEED
			P.edges[a] = P.edges[a] or {}
			P.edges[a][#P.edges[a] + 1] = { b, secs }
		end
	end
end

-- a sailing's way between two of its docks: its yards along the pieces, the open sea crossed, the points
local function Voyage(d, from, to)
	local best, score
	for _, sail in ipairs(ns.MapPlaces and ns.MapPlaces.sailings or {}) do
		if sail[1] == d[1] and sail[2] == d[2] then
			local pts = {}
			for piece, part in ipairs(sail[3]) do
				for k = 1, #part[2] - 1, 2 do pts[#pts + 1] = { part[1], part[2][k], part[2][k + 1], piece = piece } end
			end
			local i, di, j, dj
			for k, p in ipairs(pts) do
				if p[1] == from[1] then local dd = Dist(p, from) if not di or dd < di then i, di = k, dd end end
				if p[1] == to[1] then local dd = Dist(p, to) if not dj or dd < dj then j, dj = k, dd end end
			end
			if i and j and i ~= j and di < DOCK_NEAR and dj < DOCK_NEAR and (not score or di + dj < score) then
				best, score = { pts = pts, i = i, j = j }, di + dj
			end
		end
	end
	if not best then return VOYAGE, { from, to } end
	local pts, step = best.pts, best.i < best.j and 1 or -1
	local yards, seas, way = 0, 0, { from }
	for k = best.i, best.j - step, step do
		local a, b = pts[k], pts[k + step]
		if a.piece == b.piece then yards = yards + Dist(a, b) else seas = seas + 1 end
		way[#way + 1] = b
	end
	way[#way + 1] = to
	return yards / SAIL_SPEED + seas * SEA, way
end

-- your faction's boats and zeppelins: those within a continent, and those between them
local function Docks(P)
	P.inner, P.cross = {}, {}
	local mine = Safe.Call(UnitFactionGroup, "player")
	for _, d in ipairs(ns.MapPlaces and ns.MapPlaces.transports or {}) do
		local faction = d.faction or mod.SailingFaction and mod.SailingFaction(d)
		if (d[1] == "boat" or d[1] == "zeppelin") and CONTINENT_MAP[d[3]] and CONTINENT_MAP[d[6]]
			and (not faction or faction == "Neutral" or faction == mine) then
			local from, to = { d[3], d[4], d[5] }, { d[6], d[7], d[8] }
			local secs, way = Voyage(d, from, to)
			local s = { from = from, to = to, secs = secs, way = way, kind = d[1] }
			if from[1] == to[1] then
				P.inner[from[1]] = P.inner[from[1]] or {}
				tinsert(P.inner[from[1]], s)
			else
				local key = from[1] .. ">" .. to[1]
				P.cross[key] = P.cross[key] or {}
				tinsert(P.cross[key], s)
			end
		end
	end
end

-- the hearthstone in your bags, off its cooldown (read now)
local function HearthReady()
	local count
	if C_Item and C_Item.GetItemCount then count = Safe.Call(C_Item.GetItemCount, HEARTHSTONE) end
	if count == nil then count = Safe.Call(GetItemCount, HEARTHSTONE) end
	if type(count) ~= "number" or count < 1 then return false end
	local cooldown = C_Container and C_Container.GetItemCooldown or GetItemCooldown
	if type(cooldown) ~= "function" then return false end
	local ok, start, duration = pcall(cooldown, HEARTHSTONE)
	start, duration = Safe.Value(start), Safe.Value(duration)
	if not ok or type(start) ~= "number" or type(duration) ~= "number" then return false end
	return start == 0 or duration <= 1.5 or start + duration <= GetTime()
end

-- the bind location's innkeeper, from Questie's database (Townsfolk.lua's): one of your faction's whose place
-- is in that town (its zone's name, or the areas explored there). Each name looked for once a session
local inns = {}
local function Named(areaID, name)
	return areaID and Safe.Call(C_Map.GetAreaInfo, areaID) == name
end
local function NamedAt(mapID, x, y, name)
	local at = C_MapExplorationInfo and C_MapExplorationInfo.GetExploredAreaIDsAtPosition
	if not (at and CreateVector2D) then return false end
	local areas = Safe.Call(at, mapID, CreateVector2D(x, y))
	for _, area in ipairs(type(areas) == "table" and areas or {}) do
		if Named(area, name) then return true end
	end
	return false
end
local function Inn(name)
	if inns[name] ~= nil then return inns[name] or nil end
	local QDB, ZoneDB
	if mod.TownsfolkDB then QDB, ZoneDB = mod.TownsfolkDB() end
	local flag = QDB and QDB.npcFlags and QDB.npcFlags.INNKEEPER
	if not (flag and ZoneDB and QDB.NPCPointers and QDB.QueryNPCSingle) then return end   -- (not kept: Questie may still load)
	local faction = Safe.Call(UnitFactionGroup, "player") == "Horde" and "H" or "A"
	local best, bestID
	for id in pairs(QDB.NPCPointers) do
		Work(1)
		local f = (not bestID or id < bestID) and QDB.QueryNPCSingle(id, "npcFlags")
		local friendly = type(f) == "number" and bit.band(f, flag) ~= 0 and QDB.QueryNPCSingle(id, "friendlyToFaction")
		if type(friendly) == "string" and friendly:find(faction, 1, true) then
			local spawns = QDB.QueryNPCSingle(id, "spawns")
			local areas = {}
			for areaID in pairs(type(spawns) == "table" and spawns or {}) do areas[#areas + 1] = areaID end
			table.sort(areas)
			for _, areaID in ipairs(areas) do
				local mapID = ZoneDB.GetUiMapIdByAreaId and ZoneDB:GetUiMapIdByAreaId(areaID)
				for _, c in ipairs(mapID and type(spawns[areaID]) == "table" and spawns[areaID] or {}) do
					local x, y = type(c) == "table" and c[1], type(c) == "table" and c[2]
					if x and y and x >= 0 and (Named(areaID, name) or NamedAt(mapID, x / 100, y / 100, name)) then
						local pt = World(mapID, x / 100, y / 100)
						if pt then best, bestID = { pt = pt, map = mapID, x = x / 100, y = y / 100 }, id break end
					end
				end
				if bestID == id then break end
			end
		end
	end
	inns[name] = best or false
	return best
end

-- where the hearthstone takes you, when it's ready: { pt, map, x, y }, or nil
local function Bind()
	if not HearthReady() then return end
	local name = Safe.Call(GetBindLocation)
	if type(name) ~= "string" or name == "" then return end
	local seen = mod.char and mod.char.hearthstone
	if type(seen) == "table" and seen.name == name then
		local pt = World(seen.map, seen.x, seen.y)
		if pt then return { pt = pt, map = seen.map, x = seen.x, y = seen.y } end
	end
	return Inn(name)
end

local function Speed()
	if Safe.Call(IsMounted) then
		local ok, _, run = pcall(GetUnitSpeed, "player")
		run = ok and Safe.Value(run)
		if type(run) == "number" and run > RUN then return run end
	end
	return RUN
end

-- the plan's state: your speed, level, the network, the docks, the hearthstone
local function Setup()
	local P = { speed = Speed(), zoneAt = {}, high = {}, zm = {}, zones = {}, fly = {}, near = {} }
	local level = Safe.Call(UnitLevel, "player")
	if type(level) == "number" then
		for mapID, r in pairs(LEVELS) do
			if r[1] > level + LEVEL_GAP then P.high[mapID] = r end
		end
	end
	P.anyHigh = next(P.high) ~= nil
	Network(P)
	Docks(P)
	P.learned = P.learned0
	P.bind = Bind()
	return P
end

-- the flight masters learned as the plan began (a plan learns more on the way: each candidate starts afresh)
local function Reset(P)
	if not P.changed then return end
	P.learned, P.fly, P.near, P.changed = P.learned0, {}, {}, false
end

local function Learn(P, id)
	if P.learned == P.learned0 then
		local copy = {}
		for k in pairs(P.learned0) do copy[k] = true end
		P.learned = copy
	end
	P.learned[id] = true
	P.fly, P.near, P.changed = {}, {}, true
end

--------------------------------------------------------------------------------
-- A leg's cost in seconds
--------------------------------------------------------------------------------

local function Walk(P, a, b) return Dist(a, b) * ROAD / P.speed end

-- the seconds from learned flight master `a` to each one it reaches through learned ones
local function FlyFrom(P, a)
	local d = P.fly[a]
	if d then return d end
	d = { [a] = 0 }
	local done = {}
	while true do
		local best, bd
		for _, id in ipairs(P.nodes) do
			local v = d[id]
			if v and not done[id] and (not bd or v < bd) then best, bd = id, v end
		end
		if not best then break end
		done[best] = true
		for _, e in ipairs(P.edges[best] or {}) do
			local to = e[1]
			if P.learned[to] and (not d[to] or bd + e[2] < d[to]) then d[to] = bd + e[2] end
		end
		Work(#P.nodes / 10 + 1)
	end
	P.fly[a] = d
	return d
end

-- the learned flight masters nearest a point (NEAR of them): { { id, yards }, ... }
local function Near(P, p)
	local list = P.near[p]
	if list then return list end
	list = {}
	for _, id in ipairs(P.nodes) do
		local m = P.at[id]
		if P.learned[id] and m[1] == p[1] then
			local d = Dist(p, m)
			local k = #list + 1
			while k > 1 and d < list[k - 1][2] do k = k - 1 end
			if k <= NEAR then
				tinsert(list, k, { id, d })
				list[NEAR + 1] = nil
			end
		end
	end
	P.near[p] = list
	Work(#P.nodes / 10 + 1)
	return list
end

-- over land: walking, or flying between learned flight masters with the walks; the seconds and the masters
local function Ground(P, a, b)
	if a[1] ~= b[1] then return HUGE end
	local best, m1, m2 = Walk(P, a, b), nil, nil
	local to = Near(P, b)
	for _, s in ipairs(Near(P, a)) do
		local w = s[2] * ROAD / P.speed + FLY_EXTRA
		if w < best then
			local d = FlyFrom(P, s[1])
			for _, e in ipairs(to) do
				local f = e[1] ~= s[1] and d[e[1]]
				if f then
					local c = w + f + e[2] * ROAD / P.speed
					if c < best - EPS then best, m1, m2 = c, s[1], e[1] end
				end
			end
		end
	end
	Work(4)
	return best, m1, m2
end

-- the cheapest way on a continent: over land, or by a boat within it (Rut'theran, Feathermoon ...)
local function Leg(P, a, b)
	local best = Ground(P, a, b)
	local by
	for _, s in ipairs(a[1] == b[1] and P.inner[a[1]] or {}) do
		local c = Ground(P, a, s.from) + SAIL_WAIT + s.secs
		if c < best then
			c = c + Ground(P, s.to, b)
			if c < best - EPS then best, by = c, s end
		end
	end
	return best, by
end

local function Crossing(P, a, s, b)
	return Leg(P, a, s.from) + SAIL_WAIT + s.secs + Leg(P, s.to, b)
end

-- a leg as its parts: { "walk", from, to }, { "fly", node, node }, { "sail", sailing }, added to `out`
local function GroundParts(P, a, b, out)
	local _, m1, m2 = Ground(P, a, b)
	if m1 then
		out[#out + 1] = { "walk", a, P.at[m1] }
		out[#out + 1] = { "fly", m1, m2 }
		out[#out + 1] = { "walk", P.at[m2], b }
	else
		out[#out + 1] = { "walk", a, b }
	end
	return out
end
local function Parts(P, a, b, out)
	local _, by = Leg(P, a, b)
	if not by then return GroundParts(P, a, b, out) end
	GroundParts(P, a, by.from, out)
	out[#out + 1] = { "sail", by }
	return GroundParts(P, by.to, b, out)
end

-- where a leg's last walk begins: where you arrive (by flight: where you land)
local function Arrival(P, a, b)
	local parts = Parts(P, a, b, {})
	return parts[#parts][2]
end

--------------------------------------------------------------------------------
-- An open path through nodes 1 .. n of costs C (C[i][j]: from i to j), from 1 to n
--------------------------------------------------------------------------------

local function PathCost(C, o)
	local sum = 0
	for k = 1, #o - 1 do sum = sum + C[o[k]][o[k + 1]] end
	return sum
end

-- a stretch turned round where that's cheaper (the costs needn't be the same both ways)
local function TwoOpt(C, o)
	local m, any = #o, false
	for i = 2, m - 2 do
		local fwd, rev, a = 0, 0, o[i - 1]
		for j = i + 1, m - 1 do
			fwd = fwd + C[o[j - 1]][o[j]]
			rev = rev + C[o[j]][o[j - 1]]
			local b = o[j + 1]
			if C[a][o[j]] + rev + C[o[i]][b] < C[a][o[i]] + fwd + C[o[j]][b] - EPS then
				local x, y = i, j
				while x < y do o[x], o[y] = o[y], o[x] x, y = x + 1, y - 1 end
				fwd, rev, any = rev, fwd, true
			end
		end
		Work(m)
	end
	return any
end

-- one to three in a row moved elsewhere, either way round, where that's cheaper
local function OrOpt(C, o)
	local m, any = #o, false
	for len = 1, 3 do
		local i = 2
		while i + len <= m do
			local s1, sL, p, nx = o[i], o[i + len - 1], o[i - 1], o[i + len]
			local inner, innerRev = 0, 0
			for k = i + 1, i + len - 1 do
				inner, innerRev = inner + C[o[k - 1]][o[k]], innerRev + C[o[k]][o[k - 1]]
			end
			local gain = C[p][s1] + inner + C[sL][nx] - C[p][nx]
			local at, cost, turn
			for k = 1, m - 1 do
				if k < i - 1 or k > i + len - 1 then
					local a, b = o[k], o[k + 1]
					local add = C[a][s1] + inner + C[sL][b] - C[a][b]
					local addR = C[a][sL] + innerRev + C[s1][b] - C[a][b]
					if add < gain - EPS and (not cost or add < cost - EPS) then at, cost, turn = k, add, false end
					if addR < gain - EPS and (not cost or addR < cost - EPS) then at, cost, turn = k, addR, true end
				end
			end
			if at then
				local seg = {}
				for k = i, i + len - 1 do seg[#seg + 1] = o[k] end
				for _ = 1, len do table.remove(o, i) end
				if at > i then at = at - len end
				for k = 1, len do tinsert(o, at + k, turn and seg[len + 1 - k] or seg[k]) end
				any = true
			else
				i = i + 1
			end
			Work(m)
		end
	end
	return any
end

-- nearest neighbour from 1 (ties: the lowest), then (unless `nn`) 2-opt and Or-opt until nothing improves
local function Path(C, n, nn)
	local o, used, cur = { 1 }, {}, 1
	for _ = 2, n - 1 do
		local best, bc
		for j = 2, n - 1 do
			if not used[j] and (not bc or C[cur][j] < bc - EPS) then best, bc = j, C[cur][j] end
		end
		o[#o + 1], used[best], cur = best, true, best
		Work(n)
	end
	if n > 1 then o[#o + 1] = n end
	if nn or n < 4 then return o end
	for _ = 1, PASSES do
		local a = TwoOpt(C, o)
		local b = OrOpt(C, o)
		if not (a or b) then break end
	end
	return o
end

--------------------------------------------------------------------------------
-- The three levels
--------------------------------------------------------------------------------

-- the places asked for, by continent and zone (each sorted: the same order whatever order they came in)
local function Gather(P, places)
	local list, seen = {}, {}
	for _, p in ipairs(type(places) == "table" and places or {}) do
		local id = type(p) == "table" and type(p.mapID) == "number" and Safe.Finite(p.x, p.y) and p.mapID .. ":" .. tostring(p.key)
		if id and not seen[id] then
			seen[id] = true
			list[#list + 1] = p
		end
	end
	table.sort(list, function(a, b)
		if a.mapID ~= b.mapID then return a.mapID < b.mapID end
		return tostring(a.key) < tostring(b.key)
	end)
	P.conts, P.lost = {}, {}
	local byMap = {}
	for _, p in ipairs(list) do
		local pt = World(p.mapID, p.x, p.y)
		if pt then
			local z = byMap[p.mapID]
			if not z then
				z = { mapID = p.mapID, c = pt[1], places = {} }
				byMap[p.mapID] = z
				P.conts[pt[1]] = P.conts[pt[1]] or {}
				tinsert(P.conts[pt[1]], z)
			end
			tinsert(z.places, { place = p, pt = pt })
		else
			P.lost[#P.lost + 1] = { place = p }     -- (the game can't place it: at the end, no leg)
		end
		Work(1)
	end
	for _, zones in pairs(P.conts) do
		for _, z in ipairs(zones) do
			local sx, sy = 0, 0
			for _, q in ipairs(z.places) do sx, sy = sx + q.pt[2], sy + q.pt[3] end
			z.mid = { z.c, sx / #z.places, sy / #z.places }
		end
	end
end

-- level 2: a continent's zones in an open path from s to e (points, or nil: anywhere), between their middles
local function Zones(P, c, s, e, nn)
	local key = c .. tostring(s) .. tostring(e) .. tostring(nn)
	if P.zones[key] then return P.zones[key] end
	local zs = P.conts[c]
	local M = P.zm[c]
	if not M then
		M = {}
		for i, a in ipairs(zs) do
			M[i] = {}
			for j, b in ipairs(zs) do M[i][j] = i == j and 0 or (Leg(P, a.mid, b.mid)) end
		end
		P.zm[c] = M
	end
	local n = #zs + 2
	local C = { [1] = { [n] = s and e and (Leg(P, s, e)) or 0 } }
	for i = 1, #zs do
		C[1][i + 1] = s and (Leg(P, s, zs[i].mid)) or 0
		C[i + 1] = { [n] = e and (Leg(P, zs[i].mid, e)) or 0 }
		for j = 1, #zs do C[i + 1][j + 1] = M[i][j] end
	end
	local o = Path(C, n, nn)
	local out = { order = {}, cost = PathCost(C, o) }
	for k = 2, #o - 1 do out.order[#out.order + 1] = zs[o[k] - 1] end
	P.zones[key] = out
	return out
end

-- level 3: a zone's places in an open path, walking, from A (or anywhere) to the one nearest `target` (or any)
local function InZone(P, places, A, target, nn)
	if #places <= 1 then return { places[1] } end
	local last
	if target then
		local bc
		for i, q in ipairs(places) do
			local c = Leg(P, q.pt, target)
			if not bc or c < bc - EPS then last, bc = i, c end
		end
	end
	local nodes = { A or false }
	for i, q in ipairs(places) do if i ~= last then nodes[#nodes + 1] = q end end
	nodes[#nodes + 1] = last and places[last] or false
	local n = #nodes
	local C = {}
	for i = 1, n do
		C[i] = {}
		local a = i == 1 and A or nodes[i] and nodes[i].pt
		for j = 2, n do
			local b = nodes[j] and nodes[j].pt
			C[i][j] = (a and b and i ~= j) and Dist(a, b) or 0
		end
		Work(n / 4)
	end
	local o = Path(C, n, nn)
	local out = {}
	for k = 2, #o do
		if nodes[o[k]] then out[#out + 1] = nodes[o[k]] end
	end
	return out
end

-- level 1, then 2 and 3: the places in order, each { place, pt, cross = the sailing its leg takes, if any }
local function Sequence(P, cfg, nn)
	local s = cfg.from
	local here = s and s[1]
	local seq = {}
	if cfg.zone then
		for _, q in ipairs(InZone(P, cfg.zone, s, cfg.target, nn)) do seq[#seq + 1] = { place = q.place, pt = q.pt } end
		return seq
	end
	local conts = {}
	for c in pairs(P.conts) do conts[#conts + 1] = c end
	table.sort(conts)
	local route                     -- { { c, s, e, cross } ... }: each continent's part, how it's come to
	if #conts == 1 then
		local c = conts[1]
		route = { { c = c, s = here == c and s or nil, e = cfg.to } }
		if s and here ~= c then
			local best
			for _, x in ipairs(P.cross[here .. ">" .. c] or {}) do
				local cost = Leg(P, s, x.from) + SAIL_WAIT + x.secs + Zones(P, c, x.to, cfg.to, nn).cost
				if not best or cost < best - EPS then best, route = cost, { { c = c, s = x.to, e = cfg.to, cross = x } } end
			end
		end
	elseif #conts == 2 then
		local orders = { { conts[1], conts[2] }, { conts[2], conts[1] } }
		if here == conts[2] then orders = { orders[2] } elseif here == conts[1] then orders = { orders[1] } else s = nil end
		local best
		for _, order in ipairs(orders) do
			local c1, c2 = order[1], order[2]
			for _, x in ipairs(P.cross[c1 .. ">" .. c2] or {}) do
				local cost = Zones(P, c1, s, x.from, nn).cost + SAIL_WAIT + x.secs + Zones(P, c2, x.to, nil, nn).cost
				if not best or cost < best - EPS then
					best, route = cost, { { c = c1, s = s, e = x.from }, { c = c2, s = x.to, cross = x } }
				end
			end
		end
		-- (no sailing between them for you: each on its own, the second from anywhere)
		route = route or { { c = orders[1][1], s = s }, { c = orders[1][2] } }
	else
		route = {}
	end
	local prev = s
	for _, part in ipairs(route) do
		local cross = part.cross
		local zs = Zones(P, part.c, part.s, part.e, nn).order
		if not cross and not part.s then prev = nil end
		for k, z in ipairs(zs) do
			local from = cross and cross.to or prev
			local A = from and Arrival(P, from, z.mid)
			local target = zs[k + 1] and zs[k + 1].mid or part.e
			for _, q in ipairs(InZone(P, z.places, A, target, nn)) do
				seq[#seq + 1] = { place = q.place, pt = q.pt, cross = cross }
				cross, prev = nil, q.pt
			end
		end
	end
	return seq
end

--------------------------------------------------------------------------------
-- The stops
--------------------------------------------------------------------------------

-- where the hearthstone saves most (HEARTH_SAVES at least), if anywhere: the index of that leg's place
local function HearthLeg(P, seq, from)
	if not P.bind then return end
	local b = P.bind.pt
	local cur, at, most = from, nil, HEARTH_SAVES
	for i, item in ipairs(seq) do
		local q = item.pt
		if cur and q and q[1] == b[1] then
			local cost = item.cross and Crossing(P, cur, item.cross, q) or Leg(P, cur, q)
			local save = cost - HEARTH - Leg(P, b, q)
			if save > most + EPS then at, most = i, save end
		end
		cur = q or cur
	end
	return at
end

-- an unlearned flight master within LEARN_DETOUR seconds of a walk (the nearest the way, then the lowest id)
local function Learnable(P, a, b)
	local best, bd
	local direct = Walk(P, a, b)
	for _, id in ipairs(P.nodes) do
		local m = P.at[id]
		if not P.learned[id] and m[1] == a[1] then
			local detour = Walk(P, a, m) + Walk(P, m, b) - direct
			if detour < LEARN_DETOUR and (not bd or detour < bd - EPS) then best, bd = id, detour end
		end
	end
	Work(#P.nodes / 10 + 1)
	return best
end

-- the zones too high a walk or a sailing goes through, waiting for the stop it leads to
local function Through(P, G, pts)
	if not P.anyHigh then return end
	for k = 1, #pts - 1 do
		local a, b = pts[k], pts[k + 1]
		if a[1] == b[1] then
			local n = math.max(1, math.floor(Dist(a, b) / SAMPLE))
			for i = 1, n do
				local z = LevelZone(P, { a[1], a[2] + (b[2] - a[2]) * i / n, a[3] + (b[3] - a[3]) * i / n })
				if z and P.high[z] and not G.pendingSet[z] then
					G.pendingSet[z] = true
					G.pending[#G.pending + 1] = z
				end
			end
		end
	end
end

local function Line(mapID)
	local r = LEVELS[mapID]
	return L["Through %s, level %d-%d"]:format(ZoneName(mapID), r[1], r[2])
end

-- a stop at the end of the list, with the warning its leg has (the highest zone's) and its leg's ground
local function Add(P, G, stop, leg)
	local warn
	for _, z in ipairs(G.pending) do
		if not warn or LEVELS[z][1] > LEVELS[warn][1] then warn = z end
		if not G.warned[z] then
			G.warned[z] = true
			G.warnings[#G.warnings + 1] = Line(z)
		end
	end
	G.pending, G.pendingSet = {}, {}
	stop.warn = warn and Line(warn) or nil
	G.stops[#G.stops + 1] = stop
	G.legs[#G.legs + 1] = leg
end

-- a travel stop at a point (none where the game can't place it on a map: its leg still counted)
local function Travel(P, G, pt, title, yards, leg)
	local mapID, x, y = MapAt(pt)
	if not mapID then return end
	Add(P, G, { kind = "travel", map = mapID, x = x, y = y, title = title, yards = yards }, leg)
end

-- a place's leg (its parts) as stops: the travel ones, then the place
local function Emit(P, G, cur, parts, item)
	local pts, flown, sail = { cur }, {}, false
	local function Leg0(arrive) return { arrive = arrive, pts = pts, flown = flown, sail = sail } end
	local first = not G.placed       -- (the overview's first line tells the first leg)
	local function How(how) if first and (not G.how or G.how[1] == "learn") then G.how = how end end
	local arrive = cur
	for _, part in ipairs(parts) do
		local kind = part[1]
		if kind == "walk" then
			local a, b = part[2], part[3]
			while true do
				local id = Learnable(P, a, b)
				if not id then break end
				local m = P.at[id]
				Through(P, G, { a, m })
				G.seconds = G.seconds + Walk(P, a, m)
				pts[#pts + 1] = m
				Travel(P, G, m, L["Learn the flight path at %s"]:format(Short(ns.MapFlights.nodes[id][1])), YARDS.learn, Leg0(arrive))
				if first and not G.how then G.how = { "learn", Short(ns.MapFlights.nodes[id][1]) } end
				Learn(P, id)
				a, arrive, pts, flown = m, m, { m }, {}
			end
			Through(P, G, { a, b })
			G.seconds = G.seconds + Walk(P, a, b)
			pts[#pts + 1] = b
			arrive = a
		elseif kind == "fly" then
			local m1, m2 = part[2], part[3]
			local names = ns.MapFlights.nodes
			Travel(P, G, P.at[m1], L["Fly from %s to %s"]:format(Short(names[m1][1]), Short(names[m2][1])), YARDS.fly, Leg0(arrive))
			How({ "fly", Short(names[m2][1]) })
			G.seconds = G.seconds + FLY_EXTRA + (FlyFrom(P, m1)[m2] or 0)
			pts, flown = { P.at[m1], P.at[m2] }, { [1] = true }
		elseif kind == "sail" then
			local s = part[2]
			Through(P, G, s.way)
			local title = s.kind == "zeppelin" and L["Take the zeppelin at %s to %s"] or L["Take the boat at %s to %s"]
			Travel(P, G, s.from, title:format(DockName(s.from), DockName(s.to)), YARDS.sail, Leg0(arrive))
			How({ s.kind, DockName(s.to) })
			G.seconds = G.seconds + SAIL_WAIT + s.secs
			pts, flown, sail = { s.to }, {}, true
		elseif kind == "hearth" then
			local b = P.bind
			pts[#pts + 1] = b.pt
			flown[#pts - 1] = true
			Add(P, G, { kind = "travel", map = b.map, x = b.x, y = b.y, title = L["Use your hearthstone"], yards = YARDS.hearth }, Leg0(arrive))
			How({ "hearth" })
			G.seconds = G.seconds + HEARTH
			pts, flown, sail = { b.pt }, {}, false
		end
	end
	local p = item.place
	if item.pt and P.high[p.mapID] and not G.pendingSet[p.mapID] then
		G.pendingSet[p.mapID] = true
		G.pending[#G.pending + 1] = p.mapID
	end
	Add(P, G, { kind = "explore", map = p.mapID, x = p.x, y = p.y, title = p.name, piece = p.key }, Leg0(arrive))
	G.placed = true
	return item.pt or cur
end

-- the sequence as stops, from `from` (a point, or nil: from the first place); its seconds
local function Generate(P, seq, from, walkFirst)
	Reset(P)
	local hearth = HearthLeg(P, seq, from)
	local G = { stops = {}, legs = {}, pending = {}, pendingSet = {}, warned = {}, warnings = {}, seconds = 0 }
	local cur = from
	for i, item in ipairs(seq) do
		local q, parts = item.pt, {}
		if cur and q and (cur[1] == q[1] or item.cross or i == hearth) then
			if i == hearth then
				parts[1] = { "hearth" }
				Parts(P, P.bind.pt, q, parts)
			elseif item.cross then
				Parts(P, cur, item.cross.from, parts)
				parts[#parts + 1] = { "sail", item.cross }
				Parts(P, item.cross.to, q, parts)
			elseif walkFirst and i == 1 then
				parts[1] = { "walk", cur, q }
			else
				Parts(P, cur, q, parts)
			end
		end
		cur = Emit(P, G, cur, parts, item)
	end
	return G
end

local function Count(n) return n == 1 and L["1 place"] or L["%d places"]:format(n) end

-- what the panel shows before you start: the first leg, the zones in order, the places, the time, the warnings
local function Overview(G, from)
	local zones, places = {}, 0
	for _, s in ipairs(G.stops) do
		if s.kind == "explore" then
			places = places + 1
			local z = zones[#zones]
			if not z or z.mapID ~= s.map then
				z = { mapID = s.map, places = 0 }
				zones[#zones + 1] = z
			end
			z.places = z.places + 1
		end
	end
	local first
	local z = zones[1]
	if not z then
		first = L["No places left to explore."]
	else
		local name, n, how = ZoneName(z.mapID), Count(z.places), G.how
		if not how then
			local in_ = false
			local id = from and MapAt(from)
			for _ = 1, 4 do
				if not id then break end
				if id == z.mapID then in_ = true break end
				local info = Safe.Call(C_Map.GetMapInfo, id)
				id = type(info) == "table" and info.parentMapID or nil
			end
			first = (in_ or not from) and L["Start in %s: %s"]:format(name, n) or L["Walk to %s: %s"]:format(name, n)
		elseif how[1] == "fly" then first = L["Fly to %s, then %s: %s"]:format(how[2], name, n)
		elseif how[1] == "boat" then first = L["Take the boat to %s, then %s: %s"]:format(how[2], name, n)
		elseif how[1] == "zeppelin" then first = L["Take the zeppelin to %s, then %s: %s"]:format(how[2], name, n)
		elseif how[1] == "hearth" then first = L["Use your hearthstone, then %s: %s"]:format(name, n)
		else first = L["Learn the flight path at %s, then %s: %s"]:format(how[2], name, n) end
	end
	return { first = first, zones = zones, places = places, seconds = math.floor(G.seconds + 0.5), warnings = G.warnings }
end

local function SameOrder(a, b)
	if #a ~= #b then return false end
	for i = 1, #a do
		if a[i].place ~= b[i].place or a[i].cross ~= b[i].cross then return false end
	end
	return true
end

-- the whole plan (in the coroutine): stops, overview, and each stop's leg
local function Run(places, cfg)
	local P = Setup()
	if cfg.here then cfg.from = cfg.here() end
	Gather(P, places)
	if cfg.zone then
		cfg.zone = {}
		for _, zones in pairs(P.conts) do
			for _, z in ipairs(zones) do
				for _, q in ipairs(z.places) do cfg.zone[#cfg.zone + 1] = q end
			end
		end
	end
	local seq = Sequence(P, cfg, cfg.nn)
	local G = Generate(P, seq, cfg.from, cfg.walkFirst)
	if not cfg.nn then
		Reset(P)
		local seqNN = Sequence(P, cfg, true)
		if not SameOrder(seq, seqNN) then
			local G2 = Generate(P, seqNN, cfg.from, cfg.walkFirst)
			if G2.seconds < G.seconds - EPS then G = G2 end
		end
	end
	for _, item in ipairs(P.lost) do Emit(P, G, nil, {}, item) end
	return G.stops, Overview(G, cfg.from), G.legs
end

--------------------------------------------------------------------------------
-- Planning over frames
--------------------------------------------------------------------------------

-- where you stand, in yards (nil: in an instance, or where the game doesn't say)
local function Here()
	local mapID, x, y = Safe.PlayerPos()
	if x then return World(mapID, x, y) end
end

local recent = {}               -- the last plans handed out: { stops, legs } (their legs for the tour set from them)

local function Plan(places, cfg, done)
	local handle = { frames = 0, ms = 0, slices = {}, work = {} }
	local owner = {}
	local co = coroutine.create(function() return Run(places, cfg) end)
	local function Finish(stops, overview, ways)
		local ok, err = pcall(done, stops, overview, ways)
		if not ok then geterrorhandler()(err) end
	end
	local Step
	Step = function()
		if handle.cancelled then return end
		if InCombatLockdown() then             -- (none of it in a fight: on as it ends)
			ns.RegisterEvent(owner, "PLAYER_REGEN_ENABLED", function()
				ns.UnregisterEvent(owner, "PLAYER_REGEN_ENABLED")
				C_Timer.After(0, Step)
			end)
			return
		end
		sliceStart, worked, sinceLook = debugprofilestop(), 0, 0
		local ok, stops, overview, ways = coroutine.resume(co)
		local ms = debugprofilestop() - sliceStart
		handle.frames, handle.ms = handle.frames + 1, handle.ms + ms
		handle.slices[handle.frames], handle.work[handle.frames] = ms, worked
		if not ok then
			geterrorhandler()(stops)
			Finish({}, { first = L["No places left to explore."], zones = {}, places = 0, seconds = 0, warnings = {} }, {})
		elseif coroutine.status(co) == "dead" then
			handle.done = true
			tinsert(recent, 1, { stops = stops, legs = ways })
			recent[3] = nil
			Finish(stops, overview, ways)
		else
			C_Timer.After(0, Step)
		end
	end
	function handle:Cancel()
		self.cancelled = true
		ns.UnregisterEvent(owner, "PLAYER_REGEN_ENABLED")
	end
	C_Timer.After(0, Step)
	return handle
end

-- A plan through `places` (Explore.lua's ExplorePlaces entries) from where you stand, or opts.from ({ mapID, x, y }
-- or { mapID = , x = , y = }); opts.nn: nearest neighbours alone (to compare). done(stops, overview) once, after
-- the plan's frames; the handle's :Cancel() stops it (done isn't called then)
function mod.TourPlan(places, opts, done)
	opts = type(opts) == "table" and opts or {}
	local cfg = { nn = opts.nn == true }
	local from = opts.from
	if type(from) == "table" then
		local m, x, y = from.mapID or from[1], from.x or from[2], from.y or from[3]
		cfg.here = function() return World(m, x, y) end
	else
		cfg.here = Here
	end
	return Plan(places, cfg, type(done) == "function" and done or function() end)
end

--------------------------------------------------------------------------------
-- Re-planning, while an explore tour runs
--------------------------------------------------------------------------------

local legOf = setmetatable({}, { __mode = "k" })  -- a tour's stop (Tour.lua's) -> its leg, as planned this session
local replanning                -- the re-plan in hand: { handle, kind }

local function Planned()
	local st = mod.TourState and mod.TourState()
	if st and type(st.info) == "table" and st.info.from == "explore" then return st end
end

local function StopPoint(s) return s and World(s.map, s.x, s.y) end

local function Unexplored(s)
	return s.kind == "explore" and not s.done and mod.ExploreDone and mod.ExploreDone(s.map, s.piece) == false
end

local function PlaceOf(s) return { mapID = s.map, key = s.piece, x = s.x, y = s.y, name = s.title } end

-- the new list in, the tour going on with it as it was (running, paused, or not started)
local function Put(st, stops, newLegs)
	local running, paused = st.running, st.paused
	mod.TourSet(stops, st.info)
	if running and paused then
		mod.TourStart()
		mod.TourPause()
	end
	local now = mod.TourState()
	for i, s in ipairs(now and now.stops or {}) do legOf[s] = newLegs[i] end
end

local function Replan(kind, places, cfg, finish)
	if replanning then replanning.handle:Cancel() end
	local st = Planned()
	local stops, index = st.stops, st.index
	local job = { kind = kind }
	job.handle = Plan(places, cfg, function(new, _, newLegs)
		replanning = nil
		local now = Planned()
		-- (the tour changed meanwhile: what was planned is for another one; a zone's place in the list is by index)
		if not now or now.stops ~= stops or kind == "zone" and now.index ~= index then return end
		local list, legsOf = finish(now, new, newLegs)
		Put(now, list, legsOf)
	end)
	replanning = job
	return job.handle
end

-- the scope's places (TourPicker.lua's info: scope, maps as a set, a list or "1429,1436"); nil: none known
local function Scope(info)
	if info.scope == "custom" then return end
	local maps, set = info.maps, nil
	if type(maps) == "string" then
		for id in maps:gmatch("%d+") do set = set or {} set[tonumber(id)] = true end
	elseif type(maps) == "table" then
		for k, v in pairs(maps) do
			set = set or {}
			if v == true then set[k] = true elseif type(v) == "number" then set[v] = true end
		end
	end
	if set then return { maps = set } end
	if info.scope == "all" then return true end
end

-- the places the tour has left (its stops from the one in hand); `back`: with the skipped and its scope's
local function Left(st, back)
	local out, seen = {}, {}
	local function Take(p)
		local id = p.mapID .. ":" .. tostring(p.key)
		if seen[id] then return end
		seen[id] = true
		if mod.ExploreDone and mod.ExploreDone(p.mapID, p.key) == false then out[#out + 1] = p end
	end
	for i = st.index, #st.stops do
		local s = st.stops[i]
		if s.kind == "explore" and not s.done then Take(PlaceOf(s)) end
	end
	if back then
		for _, s in ipairs(st.skipped or {}) do
			if s.kind == "explore" then Take(PlaceOf(s)) end
		end
		local scope = Scope(st.info)
		if scope and mod.ExplorePlaces then
			for _, p in ipairs(mod.ExplorePlaces(scope ~= true and scope or nil)) do Take(p) end
		end
	end
	return out
end

local function Whole(_, new, newLegs) return new, newLegs end   -- (the new plan as it is: nothing kept)

-- Re-plan: the rest of the tour from where you are, the places skipped brought back. False if there's no
-- explore tour (the Pins list's Follow in order isn't one); else the plan's handle
function mod.TourReplan()
	local st = Planned()
	if not st then return false end
	return Replan("all", Left(st, true), { here = Here }, Whole)
end

-- off the plan (landed elsewhere, or walked away from it): the rest of this continent from where you are, up to
-- where the tour leaves it (its boat's stop and what's after it kept); with none of it left here, the whole rest
local function ReplanHere()
	local st = Planned()
	local here = Here()
	if not (st and here) then return end
	local cut
	for i = st.index, #st.stops do
		local p = StopPoint(st.stops[i])
		if p and p[1] ~= here[1] then cut = i break end
	end
	if cut and cut > st.index and st.stops[cut - 1].kind == "travel" then cut = cut - 1 end
	local places, last = {}, cut and cut - 1 or #st.stops
	for i = st.index, last do
		local s = st.stops[i]
		if Unexplored(s) then places[#places + 1] = PlaceOf(s) end
	end
	ns:Print(L["Off the planned route: the tour is planned again from where you are."])
	if #places == 0 then
		return Replan("all", Left(st, false), { here = Here }, Whole)
	end
	local tail = cut and st.stops[cut]
	local to = tail and StopPoint(tail)
	if to and to[1] ~= here[1] then to = nil end
	return Replan("here", places, { here = Here, to = to }, function(now, new, newLegs)
		local at                    -- (where the kept part starts now)
		for i = now.index, #now.stops do if now.stops[i] == tail then at = i break end end
		if tail and at then
			for i = at, #now.stops do
				new[#new + 1] = now.stops[i]
				newLegs[#new] = legOf[now.stops[i]]
			end
		end
		return new, newLegs
	end)
end

-- a place explored before its turn: its zone's places left in the tour planned again (level 3) between the
-- same stops, from where you arrive there (you, if you're in it now)
local function ReplanZone(mapID)
	local st = Planned()
	local stops = st.stops
	local i0, i1
	for i = st.index, #stops do
		local s = stops[i]
		if s.kind == "explore" and not s.done and s.map == mapID then
			i0 = i0 or i
			i1 = i
		elseif i0 and s.kind == "explore" then
			break
		end
	end
	if not i0 then return end
	local places = {}
	for i = i0, i1 do
		if Unexplored(stops[i]) then places[#places + 1] = PlaceOf(stops[i]) end
	end
	local before, after = stops[i0 - 1], stops[i1 + 1]
	local cfg = { zone = true, target = StopPoint(after) }
	if i0 == st.index then
		cfg.here = Here
	else
		local leg = legOf[stops[i0]]
		local from = leg and leg.arrive or StopPoint(before)
		cfg.here = function() return from end
		cfg.walkFirst = before and before.kind == "travel"
	end
	return Replan("zone", places, cfg, function(now, new, newLegs)
		local list, out = {}, {}
		for i = now.index, i0 - 1 do list[#list + 1] = now.stops[i] out[#list] = legOf[now.stops[i]] end
		for i, s in ipairs(new) do list[#list + 1] = s out[#list] = newLegs[i] end
		for i = i1 + 1, #now.stops do list[#list + 1] = now.stops[i] out[#list] = legOf[now.stops[i]] end
		return list, out
	end)
end

-- how far you are from the leg to the stop in hand (its walked and sailed ground: flown isn't on it); nil when
-- it can't be told (a sailing's leg: at sea you're off every map, or no leg known)
local function SegDist(p, a, b)
	local dx, dy = b[2] - a[2], b[3] - a[3]
	local len2 = dx * dx + dy * dy
	local t = len2 > 0 and ((p[2] - a[2]) * dx + (p[3] - a[3]) * dy) / len2 or 0
	t = math.max(0, math.min(1, t))
	local x, y = a[2] + t * dx - p[2], a[3] + t * dy - p[3]
	return math.sqrt(x * x + y * y)
end
local function OffLeg(st)
	local leg = legOf[st.current]
	local pts, flown = leg and leg.pts, leg and leg.flown or {}
	if leg and leg.sail then return end
	if not pts or #pts == 0 or not pts[1] then
		local a, b = StopPoint(st.stops[st.index - 1]), StopPoint(st.current)
		if not (a and b) then return end
		pts = { a, b }
	end
	local here = Here()
	if not here then return end
	local best = HUGE
	for k, a in ipairs(pts) do
		if a[1] == here[1] then
			best = math.min(best, Dist(here, a))
			local b = pts[k + 1]
			if b and b[1] == a[1] and not flown[k] then best = math.min(best, SegDist(here, a, b)) end
		end
	end
	return best
end

local owner, armed, ticker = {}, false, nil
local offSince, flying, scanDue = nil, false, false

local function Going()
	local st = Planned()
	if st and st.running and not st.paused and st.current then return st end
end

local function Scan()
	local st = Going()
	if not st or replanning or InCombatLockdown() then return end
	local maps, id = {}, Safe.Call(C_Map.GetBestMapForUnit, "player")
	for _ = 1, 4 do
		if not id then break end
		maps[id] = true
		local info = Safe.Call(C_Map.GetMapInfo, id)
		id = type(info) == "table" and info.parentMapID or nil
	end
	for i = st.index + 1, #st.stops do
		local s = st.stops[i]
		if s.kind == "explore" and not s.done and maps[s.map] and mod.ExploreDone and mod.ExploreDone(s.map, s.piece) then
			ReplanZone(s.map)
			return
		end
	end
end
local function ScanSoon()
	if scanDue then return end
	scanDue = true
	C_Timer.After(1, function() scanDue = false Scan() end)
end

local function Off()
	local st = Going()
	if not st then return end
	if Safe.Call(UnitOnTaxi, "player") then flying, offSince = true, nil return end
	if InCombatLockdown() or replanning then offSince = nil return end
	local yards = OffLeg(st)
	if not yards or yards <= OFF_YARDS then offSince = nil return end
	local now = GetTime()
	offSince = offSince or now
	if now - offSince >= OFF_SECONDS then
		offSince = nil
		ReplanHere()
	end
end

-- landed (or back in control): after a flight, somewhere the leg doesn't go, the rest planned from there
local function Landed()
	if not flying then return end
	C_Timer.After(1, function()
		local st = Going()
		if not st or Safe.Call(UnitOnTaxi, "player") then return end
		flying = false
		if replanning then return end
		local yards = OffLeg(st)
		if yards and yards > OFF_YARDS then ReplanHere() end
	end)
end

local EVENTS = { "MAP_EXPLORATION_UPDATED", "ZONE_CHANGED", "ZONE_CHANGED_NEW_AREA", "ZONE_CHANGED_INDOORS", "CRITERIA_UPDATE" }
local function Arm(on)
	if on == armed then return end
	armed = on
	if on then
		for _, e in ipairs(EVENTS) do ns.RegisterEvent(owner, e, ScanSoon) end
		ns.RegisterEvent(owner, "PLAYER_CONTROL_GAINED", Landed)
		ticker = C_Timer.NewTicker(OFF_TICK, Off)
	else
		for _, e in ipairs(EVENTS) do ns.UnregisterEvent(owner, e) end
		ns.UnregisterEvent(owner, "PLAYER_CONTROL_GAINED")
		if ticker then ticker:Cancel() ticker = nil end
		offSince, flying = nil, false
	end
end
local function Rearm() Arm(Going() ~= nil) end

-- a tour set from one of the last plans (the picker's Start): its stops' legs, for the check that you're on them
local function Same(a, b)
	return a.kind == b.kind and a.map == b.map and a.x == b.x and a.y == b.y and a.title == b.title and a.piece == b.piece
end
local function Adopt()
	local st = Planned()
	if not st or st.index ~= 1 then return end
	for _, r in ipairs(recent) do
		local ok = #r.stops == #st.stops
		for i = 1, ok and #r.stops or 0 do
			if not Same(r.stops[i], st.stops[i]) then ok = false break end
		end
		if ok then
			for i, s in ipairs(st.stops) do legOf[s] = legOf[s] or r.legs[i] end
			return
		end
	end
end

tinsert(mod.tourHooks, function(why)
	if why == "set" then Adopt() end
	Rearm()
end)
-- at login: an explore tour that was running goes on being watched
local login = {}
ns.RegisterEvent(login, "PLAYER_LOGIN", function()
	ns.UnregisterEvent(login, "PLAYER_LOGIN")
	Rearm()
end)
