--------------------------------------------------------------------------------
-- Places to explore (the menu's "Show places to explore", off until turned on): for each zone's
-- "Explore <zone>" achievement, the pieces of the zone's map you haven't explored yet, each with a
-- soft gold outline of the ground that explores it and a pin where to go (ns.MapExplore, from
-- tools/map-data/explore.py). Further out, each zone with places left shows how many.
--   explored the piece's achievement criterion for this character (ns.MapExploreCriteria), else the zone's
--            achievement earned, else what the game lists as explored on the zone's map (Done, below)
--   pieces   the map's own (Reveal.lua's "w:h:x:y")
--   cheap    a zone's outlines and pins are made only once it's in view at the zoom they show from,
--            and made again only when something there is explored; nothing while the map is closed
--   places   mod.ExploreDone, ExplorePlaces, ExploreZones: the same answer for the rest of OpenMap (the tour),
--            option on or off
--   shift    Shift-click a place's pin, or inside its outline (mod.ExplorePlaceAt, for WorldMap.lua's click),
--            adds it to the tour (TourPicker.lua's mod.TourShiftPlace); its tooltip says so, and says indoors
-- WoW Forever's toc only: a client without Explore.lua's data has no option and nothing drawn.
--------------------------------------------------------------------------------

local _, ns = ...
local S = ns.MapStitch
local mod = ns:GetModule("worldmap")
local L = ns.L
local DATA = ns.MapExplore

mod.defaults.explore = false    -- places still to explore for each zone's Explore achievement

if not DATA then return end

local CRITERIA = ns.MapExploreCriteria or {}   -- art -> "w:h:x:y" -> the piece's criteria ID (ExploreCriteria.lua)
local Value = ns.Safe.Value

local ZONE_FROM = 3             -- zoom the outlines and pins show from; the zones' counts until then
local GOLD = { 1, 0.82, 0.25 }
local LINE, LINE_ALPHA = 2, 0.55   -- the outline: px on screen, alpha
local SPOT = { atlas = "WhiteCircle-RaidBlips", texture = "Interface\\Buttons\\WHITE8X8", size = 12, color = { GOLD[1], GOLD[2], GOLD[3], 0.95 } }
local COUNT = { atlas = "WhiteCircle-RaidBlips", texture = "Interface\\Buttons\\WHITE8X8", size = 20, color = { 0.12, 0.09, 0.04, 0.85 } }

local zones = {}                -- mapID -> { ach, art, keys = { key, ... }, set, dirty }
for ach, a in pairs(DATA.achievements) do
	local keys = {}
	for key in pairs(DATA.pieces[a[2]] or {}) do keys[#keys + 1] = key end
	table.sort(keys)
	zones[a[1]] = { mapID = a[1], ach = ach, art = a[2], keys = keys, dirty = true }
end
local counts                    -- the zones' counts (a pin set), further out
local view                      -- the last view: { u, v, hu, hv, zoom }

local function On() return mod.db and mod.db.explore and S.IsBuilt() end

-- whether a piece is explored, asked each time a zone's outlines or counts are made, in this order: its
-- achievement criterion done for this character, else the zone's achievement earned by this character, else
-- the game's own list of what's explored (the map's test). Any one says explored; a "no" from the first two
-- says nothing, so a criteria API that isn't per character, or not kept up, hides nothing the map's test shows.
-- (The achievement is asked first of all: one call a zone, and it says whether the criteria are this
-- character's at all.) Not the map's pieces, S.Pieces: they're set as the map is built, at login, before the
-- game may have sent what you've explored, and only flipped by a later exploring: a zone you'd long explored
-- stayed unexplored here, 3/25 for the Barrens, #417 #418.
--
-- The game's pieces aren't always Explore.lua's: its keys are the pieces of the zones' older art (Elwynn's
-- 1228), the achievements' own, while the game draws most zones with a newer art (2153) and lists that art's
-- pieces: the same places, at the same offsets or a few px off, in other sizes. Matched on the whole key,
-- Elwynn's 12 explored read 6/12 and Tirisfal's 16 read 0/16 (#445 #478). So a piece is explored when the
-- game lists it, or one at its place, or says its own ground is explored where its pin is (a piece redrawn
-- somewhere else: two of Alterac's, one each of Hillsbrad's, Desolace's and Stranglethorn's)
local NEAR = 8                  -- px a piece's corner may sit from its place in the zone's other art (3 at the most, then 20 and up)
-- mapID -> { earned, other, found = { key = explored }, rows, listed = { key = true }, at = { { x, y }, ... } },
-- for the making in hand (Fresh empties it): rows, listed and at only once a piece needs them
local exploredNow = {}
local function Fresh() wipe(exploredNow) end
local function GroundExplored(mapID, p)
	local at = C_MapExplorationInfo.GetExploredAreaIDsAtPosition
	if not at or not CreateVector2D then return false end
	local ok, areas = pcall(at, mapID, CreateVector2D(p[3], p[4]))
	if not ok or type(areas) ~= "table" then return false end
	for _, area in ipairs(areas) do
		for _, own in ipairs(p[2]) do
			if area == own then return true end
		end
	end
	return false
end
-- the zone's Explore achievement earned by this character: all of it explored, whatever the pieces say (a piece
-- neither the game's list nor its ground ever names, Alterac's Lordamere Internment Camp, stayed out with the
-- achievement done: #572 #575 #577). By this character: achievements are the account's, and another character's
-- says nothing of this one's map (no wasEarnedByMe on a client: completed is taken). Earned by another, the
-- criteria are the account's too (other): they say nothing of this one's either
local function Earned(ach)
	local ok, _, _, _, completed, _, _, _, _, _, _, _, _, mine = pcall(GetAchievementInfo, ach)
	completed, mine = Value(completed), Value(mine)
	if not ok or completed ~= true then return false, false end
	return mine ~= false, mine == false
end

-- the criteria's character: none named, or this one. Forever's names can carry a surname, which one side may
-- give and the other not: the whole name, else the name before its first space
local function First(s) return s:match("^%S+") end
local function Mine(who)
	if who == nil or who == "" then return true end
	local me = Value(UnitName("player"))
	if type(who) ~= "string" or type(me) ~= "string" then return false end
	return who == me or First(who) ~= nil and First(who) == First(me)
end
-- the zone's criteria by their IDs (the 10th return), each { completed, who }: read once a making, for a client
-- without GetAchievementCriteriaInfoByID
local function Rows(now, ach)
	if now.rows then return now.rows end
	now.rows = {}
	local ok, n = pcall(GetAchievementNumCriteria, ach)
	n = ok and Value(n)
	if type(n) ~= "number" then return now.rows end
	for i = 1, n do
		local ok2, _, _, completed, _, _, who, _, _, _, id = pcall(GetAchievementCriteriaInfo, ach, i)
		id = ok2 and Value(id)
		if id then now.rows[id] = { Value(completed), Value(who) } end
	end
	return now.rows
end
-- the piece's criterion done for this character (step 1): only a true for this character counts
local function Criterion(now, ach, id)
	if not id or now.other then return false end
	local completed, who, row
	if GetAchievementCriteriaInfoByID then
		local ok, text, _, c, _, _, w = pcall(GetAchievementCriteriaInfoByID, ach, id)
		if ok and (Value(text) ~= nil or Value(c) ~= nil) then row = true completed, who = Value(c), Value(w) end
	end
	if not row and GetAchievementCriteriaInfo and GetAchievementNumCriteria then
		row = Rows(now, ach)[id]
		if row then completed, who = row[1], row[2] end
	end
	return completed == true and Mine(who)
end

-- the game's list of what's explored on the zone's map (step 3): the piece, one at its place, or its ground
local function Listed(mapID, z, now, key)
	if not now.listed then
		now.listed, now.at = {}, {}
		for _, info in ipairs(C_MapExplorationInfo.GetExploredMapTextures(mapID) or {}) do
			now.listed[info.textureWidth .. ":" .. info.textureHeight .. ":" .. info.offsetX .. ":" .. info.offsetY] = true
			now.at[#now.at + 1] = { info.offsetX, info.offsetY }
		end
	end
	if now.listed[key] then return true end
	local _, _, x, y = strsplit(":", key)
	x, y = tonumber(x), tonumber(y)
	for _, at in ipairs(now.at) do
		if math.abs(at[1] - x) <= NEAR and math.abs(at[2] - y) <= NEAR then return true end
	end
	local p = DATA.pieces[z.art][key]
	return p and GroundExplored(mapID, p) or false
end

local function Done(mapID, key)
	local z = zones[mapID]
	local now = exploredNow[mapID]
	if not now then
		local earned, other = Earned(z.ach)
		now = { earned = earned, other = other, found = {} }
		exploredNow[mapID] = now
	end
	if now.earned then return true end
	local found = now.found[key]
	if found == nil then
		found = Criterion(now, z.ach, CRITERIA[z.art] and CRITERIA[z.art][key]) or Listed(mapID, z, now, key)
		now.found[key] = found
	end
	return found
end

-- a zone's explored pieces and its whole count
local function Progress(mapID)
	local z = zones[mapID]
	local done = 0
	for _, key in ipairs(z.keys) do
		if Done(mapID, key) then done = done + 1 end
	end
	return done, #z.keys
end

-- The places, for the rest of OpenMap (the tour, its zone picker): one answer to "explored", the overlay's
-- (Done), asked afresh on each call, with the option on or off. Asking registers nothing and makes nothing.
local order = {}                -- the zones' mapIDs, sorted: the lists come out in the same order each time
for mapID in pairs(zones) do order[#order + 1] = mapID end
table.sort(order)

-- whether a place (Explore.lua's piece `key` of zone `mapID`) is explored; nil if it isn't one
function mod.ExploreDone(mapID, key)
	local z = zones[mapID]
	if not z or not DATA.pieces[z.art][key] then return nil end
	exploredNow[mapID] = nil
	return Done(mapID, key)
end

-- a place as the rest of OpenMap has it: { mapID, key, x, y, name, ach, indoor }
local function Place(mapID, key)
	local z = zones[mapID]
	local p = DATA.pieces[z.art][key]
	return { mapID = mapID, key = key, x = p[3], y = p[4], name = C_Map.GetAreaInfo(p[2][1]), ach = z.ach,
		indoor = p.indoor == true }
end

-- the places left, each { mapID, key, x, y, name, ach, indoor }: x, y where to go on its zone's map (0..1), name
-- the game's for its first area, indoor true for a cave or a building (x, y its piece's middle). filter: nil for
-- every zone, or { maps = { [mapID] = true } }
function mod.ExplorePlaces(filter)
	local maps = filter and filter.maps
	Fresh()
	local out = {}
	for _, mapID in ipairs(order) do
		local z = zones[mapID]
		if not maps or maps[mapID] then
			for _, key in ipairs(z.keys) do
				if not Done(mapID, key) then out[#out + 1] = Place(mapID, key) end
			end
		end
	end
	return out
end

-- every zone with an Explore achievement, each { mapID, ach, left, all }: its places left, and all it has
function mod.ExploreZones()
	Fresh()
	local out = {}
	for _, mapID in ipairs(order) do
		local done, all = Progress(mapID)
		out[#out + 1] = { mapID = mapID, ach = zones[mapID].ach, left = all - done, all = all }
	end
	return out
end

local function Title(z)
	local _, name = GetAchievementInfo(z.ach)
	if name then return name end
	local info = C_Map.GetMapInfo(z.mapID)
	return info and info.name or "?"
end

local function ProgressLine(mapID)
	local done, all = Progress(mapID)
	GameTooltip:AddLine(("%s %d/%d"):format(Title(zones[mapID]), done, all), 1, 1, 1)
end

local function SpotEnter(pin)
	GameTooltip:SetOwner(pin, "ANCHOR_RIGHT")
	local info = C_Map.GetAreaInfo(pin.area)
	GameTooltip:AddLine(info or "?", GOLD[1], GOLD[2], GOLD[3])
	ProgressLine(pin.mapID)
	if pin.indoor then GameTooltip:AddLine(L["Indoors (a cave or a building): the waypoint is at its middle"], 1, 1, 1, true) end
	if mod.TourShiftPlace then        -- (TourPicker.lua)
		local line = L["Shift-click: add to the tour"]
		GameTooltip:AddLine(ns.GoldKeys and ns.GoldKeys(line) or line, 0.6, 0.6, 0.6)
	end
	GameTooltip:Show()
end

-- Shift-click: the place into the tour (TourPicker.lua). A click, Ctrl- and Alt-click as they were (nothing; a
-- map pin dropped on it: WorldMap.lua's OnIcon, before this)
local function SpotClick(pin)
	if not (IsShiftKeyDown() and not IsControlKeyDown() and not IsAltKeyDown()) then return end
	if mod.TourShiftPlace and zones[pin.mapID] and pin.key then mod.TourShiftPlace(Place(pin.mapID, pin.key)) end
end

local function CountEnter(pin)
	GameTooltip:SetOwner(pin, "ANCHOR_RIGHT")
	local info = C_Map.GetMapInfo(pin.mapID)
	GameTooltip:AddLine(info and info.name or "?", GOLD[1], GOLD[2], GOLD[3])
	ProgressLine(pin.mapID)
	GameTooltip:Show()
end

-- an outline's points, decoded (explore.py's enc: two base-64 characters a position)
local B64 = {}
do
	local chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
	for i = 1, #chars do B64[chars:byte(i)] = i - 1 end
end
local function Decode(s, i)
	return ((B64[s:byte(i)] or 0) * 64 + (B64[s:byte(i + 1)] or 0)) / 4095 * 1.25 - 0.125
end

-- a zone's outlines and pins, for the pieces it has still to explore
local function BuildZone(mapID, z)
	z.dirty = false
	exploredNow[mapID] = nil
	local set = z.set or S.PinSet("explore" .. mapID, ZONE_FROM, 2)
	z.set = set
	S.ClearPinSet(set)
	local drawn = {}                -- (the keys drawn: a Shift-click inside one's outline, ExplorePlaceAt)
	z.drawn = drawn
	local l, r, t, b = S.Rect(mapID)
	if not l then return end
	local w, h = r - l, b - t
	for _, key in ipairs(z.keys) do
		local p = DATA.pieces[z.art][key]
		if not Done(mapID, key) then
			for loop in (p[5] or ""):gmatch("%S+") do
				local pts = {}
				for i = 1, #loop - 3, 4 do
					pts[#pts + 1] = l + Decode(loop, i) * w
					pts[#pts + 1] = t + Decode(loop, i + 2) * h
				end
				pts[#pts + 1], pts[#pts + 2] = pts[1], pts[2]          -- (round to its start)
				S.AddPath(set, pts, LINE, GOLD[1], GOLD[2], GOLD[3], LINE_ALPHA)
			end
			local pin = S.AddPin(set, l + p[3] * w, t + p[4] * h, SPOT)
			pin.area, pin.mapID, pin.key, pin.indoor = p[2][1], mapID, key, p.indoor == true
			pin:SetScript("OnEnter", SpotEnter)
			pin:SetScript("OnLeave", GameTooltip_Hide)
			pin.OnClick = SpotClick
			drawn[key] = true
		end
	end
end

-- whether a point (on a zone's map, 0..1) is inside a piece's outline: its loops, even-odd (one inside another
-- is a hole)
local function Inside(outline, x, y)
	local inside = false
	for loop in outline:gmatch("%S+") do
		local n = math.floor(#loop / 4)
		local jx, jy = Decode(loop, n * 4 - 3), Decode(loop, n * 4 - 1)
		for i = 1, n do
			local ix, iy = Decode(loop, i * 4 - 3), Decode(loop, i * 4 - 1)
			if (iy > y) ~= (jy > y) and x < (jx - ix) * (y - iy) / (jy - iy) + ix then inside = not inside end
			jx, jy = ix, iy
		end
	end
	return inside
end

-- the place drawn whose outline holds a point of the stitched map (u, v), of the zones drawn in view: a
-- Shift-click inside it (TourPicker.lua). Of two there, the one whose pin is nearer. nil outside them all, and
-- with the option off or the zones' outlines not shown (further out)
function mod.ExplorePlaceAt(u, v)
	if not On() or not ns.Safe.Finite(u, v) then return end
	local best, bestD
	for _, mapID in ipairs(order) do
		local z = zones[mapID]
		local l, r, t, b = S.Rect(mapID)
		if z.set and z.set.on and not z.dirty and z.drawn and l and r > l and b > t then
			local x, y = (u - l) / (r - l), (v - t) / (b - t)
			if x > -0.2 and x < 1.2 and y > -0.2 and y < 1.2 then
				for _, key in ipairs(z.keys) do
					local p = DATA.pieces[z.art][key]
					if z.drawn[key] and p[5] and Inside(p[5], x, y) then
						local d = (x - p[3]) ^ 2 + (y - p[4]) ^ 2
						if not bestD or d < bestD then best, bestD = Place(mapID, key), d end
					end
				end
			end
		end
	end
	return best
end

-- the zones' counts of places left, at their middles (cheap: one pin a zone, made again on a change)
local function BuildCounts()
	counts = counts or S.PinSet("exploreCount", 1, 2)
	counts.maxZoom = ZONE_FROM
	S.ClearPinSet(counts)
	for mapID in pairs(zones) do
		local done, all = Progress(mapID)
		local l, r, t, b = S.Rect(mapID)
		if l and done < all then
			local pin = S.AddPin(counts, (l + r) / 2, (t + b) / 2, COUNT)
			if not pin.omCount then
				pin.omCount = pin:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall")
				pin.omCount:SetPoint("CENTER")
			end
			pin.omCount:SetText(all - done)
			pin.omCount:Show()
			pin.mapID = mapID
			pin:SetScript("OnEnter", CountEnter)
			pin:SetScript("OnLeave", GameTooltip_Hide)
		end
	end
end

-- the zones in view at the zoom they show from: made (when new or explored since) and shown; the rest off.
-- Out of view, a zone's outlines are kept only up to KEEP_LINES in all, the longest out of view let go first
-- (made again when it's back): every one kept, each zone toured had its lines laid out again on every frame of
-- each zoom and pan (thousands: #411 #413 #419), and their anchors on the art's frame overflowed the stack
-- when its regions were read (#414). Kept a while, a zoom in and back out doesn't make them all again
local KEEP_LINES = 1500
local tick = 0
local function Let(z)
	S.ClearPinSet(z.set)
	z.dirty = true
end
local function Update()
	if not view then return end
	local u, v, hu, hv, zoom = view[1], view[2], view[3], view[4], view[5]
	local near = (zoom or 0) >= ZONE_FROM * 0.8
	tick = tick + 1
	local kept, oldest = 0, {}
	for mapID, z in pairs(zones) do
		local l, r, t, b = S.Rect(mapID)
		local here = near and l and r > u - hu and l < u + hu and b > v - hv and t < v + hv or false
		if here and z.dirty then BuildZone(mapID, z) end
		if z.set and z.set.on ~= here then S.SetPinSetOn(z.set, here) end
		if here then z.seen = tick end
		if z.set and not z.dirty then
			kept = kept + #z.set.lines
			if not here then oldest[#oldest + 1] = z end
		end
	end
	if kept <= KEEP_LINES then return end
	table.sort(oldest, function(a, b) return (a.seen or 0) < (b.seen or 0) end)
	for _, z in ipairs(oldest) do
		if kept <= KEEP_LINES then break end
		kept = kept - #z.set.lines
		Let(z)
	end
end

-- a zone counted again: made again (as it next comes into view) when its count changed
local function Recount(mapID, z)
	local done = Progress(mapID)
	if z.done == done then return false end
	z.done = done
	if z.set and not z.dirty then Let(z) end
	z.dirty = true
	return true
end

-- the game says something was explored (or sent what you'd explored, after login): made again, at once with
-- the map open, else as it next opens; and at the first opening of a session, what it holds by then. (Into a new
-- subzone too: a place explored can come without that event, #422)
-- (the map is WorldMap.lua's, hooked from its Setup: Blizzard's map can load after this file, and a hook made
-- here, on a map not there yet, never was: explored since, a place kept its outline and pin until a /reload)
local owner, pending, theMap = {}, true, nil

-- a criterion done (CRITERIA_UPDATE, registered only with the option on): it comes for every criterion of every
-- kind, often (each kill), so once a second at the most, and only the zone you're in is asked again, the one whose
-- places you can have just explored (anything else comes with the events below, which ask every zone). With the
-- map closed nothing's asked until it opens
local criteriaDue, criteriaLater = false, false
local function HereZone()
	local mapID, steps = ns.Safe.Call(C_Map.GetBestMapForUnit, "player"), 0
	while mapID and not zones[mapID] and steps < 8 do
		local info = C_Map.GetMapInfo(mapID)
		mapID, steps = info and info.parentMapID ~= 0 and info.parentMapID or nil, steps + 1
	end
	return zones[mapID] and mapID or nil
end
local function CriteriaRecount()
	local mapID = HereZone()
	if mapID then
		exploredNow[mapID] = nil
		if Recount(mapID, zones[mapID]) then
			BuildCounts()
			S.SetPinSetOn(counts, true)
		end
		Update()
	end
end
local function CriteriaChanged()
	if criteriaDue then return end
	criteriaDue = true
	C_Timer.After(1, function()
		criteriaDue = false
		if not On() then return end
		if theMap and theMap:IsShown() then CriteriaRecount() else criteriaLater = true end
	end)
end

-- everything off (the option off)
local function Off()
	ns.UnregisterEvent(owner, "CRITERIA_UPDATE")
	for _, z in pairs(zones) do
		if z.set then
			if z.set.on then S.SetPinSetOn(z.set, false) end
			if not z.dirty then Let(z) end
		end
	end
	if counts and counts.on then S.SetPinSetOn(counts, false) end
end

-- the option, or what's explored, changed: made again as each zone comes into view
-- (only the zones where something's explored since are made again, and the counts only then: all of them made
-- again each time, a map opening after a new subzone did thousands of calls, a hitch)
function mod.RefreshExplore()
	if not On() then Off() return end
	ns.RegisterEvent(owner, "CRITERIA_UPDATE", CriteriaChanged)
	Fresh()
	local changed = not counts or not counts.on
	for mapID, z in pairs(zones) do
		if Recount(mapID, z) then changed = true end
	end
	if changed then
		BuildCounts()
		S.SetPinSetOn(counts, true)
	end
	Update()
end

tinsert(S.viewHooks, function(u, v, hu, hv, zoom)
	view = view or {}
	view[1], view[2], view[3], view[4], view[5] = u, v, hu, hv, zoom
	if not (mod.db and mod.db.explore) then return end
	if not counts then mod.RefreshExplore() else Update() end      -- (on before the map was built: made now)
end)

tinsert(S.exploredHooks, function()
	if mod.db and mod.db.explore then mod.RefreshExplore() end
end)

local function Explored()
	if theMap and theMap:IsShown() and mod.db and mod.db.explore then mod.RefreshExplore() else pending = true end
end
ns.RegisterEvent(owner, "MAP_EXPLORATION_UPDATED", Explored)
ns.RegisterEvent(owner, "ZONE_CHANGED", Explored)
ns.RegisterEvent(owner, "ZONE_CHANGED_NEW_AREA", Explored)
ns.RegisterEvent(owner, "ACHIEVEMENT_EARNED", Explored)
function mod:SetupExplore(worldMap)
	if theMap or not worldMap then return end
	theMap = worldMap
	worldMap:HookScript("OnShow", function()
		if not (pending or criteriaLater) or not (mod.db and mod.db.explore) then return end
		local all = pending
		pending, criteriaLater = false, false
		C_Timer.After(0, function()
			if not On() then return end
			if all then mod.RefreshExplore() else CriteriaRecount() end
		end)
	end)
end
