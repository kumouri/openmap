--------------------------------------------------------------------------------
-- The exploration tour's zone picker, its list of stops, and Shift-click on a place to explore (WoW Forever's
-- toc only: Explore.lua's places). Nothing is made or handled until the picker or the list is opened, or a tour
-- is started here.
--   picker   the menu's "Plan an exploration tour" (and the list's Choose zones): Everything (every zone with
--            places left, both continents), This continent, This zone (the one you're in: a cave's or a subzone's
--            map walked up to it), or Custom (the zones with places left, each with its count and level range,
--            ticked one by one; Select All Unexplored, Clear). Start tour: the places left there, and those you've
--            Shift-clicked into the tour, planned (TourPlan.lua's mod.TourPlan; without it zone by zone, each
--            zone's nearest place next: Order), set and started (Tour.lua). The choice is kept per character
--            (mod.char.tourPick) and comes back as the picker opens again
--   shift    Shift-click a place's pin, or inside its outline (Explore.lua, WorldMap.lua's click): it goes at the
--            end of the tour (re-plan to fold it in), or starts a tour of it alone
--   list     the tour's stops in order, the one in hand marked, travel stops in blue, warnings in orange; its
--            overview at the top; Skip, Pause / Resume, Stop, Re-plan (TourPlan.lua's mod.TourReplan, else the
--            scope's places left again, the skipped ones with them), Choose zones. Opens as a tour starts here;
--            redrawn on mod.tourHooks
-- A tour started here keeps, in its info (Tour.lua): { from = "explore", scope = "all"|"continent"|"zone"|"custom",
-- maps = { [mapID] = true }, singles = { "mapID:key", ... } (the places Shift-clicked in), first, seconds,
-- warnings (the planner's overview) }: mod.TourScopePlaces(info) gives its places left.
--------------------------------------------------------------------------------

local _, ns = ...
local S = ns.MapStitch
local mod = ns:GetModule("worldmap")
local Look, Safe, L = ns.Look, ns.Safe, ns.L
local function Gold(line) return ns.GoldKeys and ns.GoldKeys(line) or line end   -- (a tooltip's keys in gold: Panel.lua)

mod.defaults.tourPickAt = false -- the picker's place once dragged: { point, relPoint, x, y } (UIParent's)
mod.defaults.tourAt = false     -- the tour list's

if not ns.MapExplore then return end

local SCOPES = { "all", "continent", "zone", "custom" }
local PICK_ROWS, LIST_ROWS = 10, 12
local ORANGE = { 1, 0.6, 0.2 }
local TRAVEL = { 0.5, 0.75, 1 }
local CONTINENT = Enum and Enum.UIMapType and Enum.UIMapType.Continent or 2

local picker, list             -- (the frames: made as they first open)
local hooked = false           -- (the list's redraw in mod.tourHooks: once one of them is made)
local planning                 -- the planner's work in hand: { handle }
local zoneList                 -- the zones as the picker last read them (ExploreZones)
local RefreshPicker, RefreshList   -- (below)

local function Pick()
	local c = mod.char
	if not c then return { scope = "all", maps = {} } end
	if type(c.tourPick) ~= "table" then c.tourPick = { scope = "all", maps = {} } end
	if type(c.tourPick.maps) ~= "table" then c.tourPick.maps = {} end
	return c.tourPick
end

local function ZoneName(mapID)
	local info = mapID and C_Map.GetMapInfo(mapID)
	return info and info.name or "?"
end

--------------------------------------------------------------------------------
-- Where you are, and which zones a scope takes
--------------------------------------------------------------------------------

local exploreZone              -- mapID -> true: the zones with an Explore achievement
local function IsZone(mapID)
	if not exploreZone then
		exploreZone = {}
		for _, z in ipairs(mod.ExploreZones and mod.ExploreZones() or {}) do exploreZone[z.mapID] = true end
	end
	return exploreZone[mapID] == true
end

local function Parent(mapID)
	local info = C_Map.GetMapInfo(mapID)
	return info and info.parentMapID ~= 0 and info.parentMapID or nil, info
end

local function PlayerMap() return Safe.Call(C_Map.GetBestMapForUnit, "player") end

-- the zone you're in: your map, or the one above it (a cave's, a subzone's)
local function HereZone()
	local mapID = PlayerMap()
	for _ = 1, 8 do
		if not mapID or IsZone(mapID) then return mapID end
		mapID = Parent(mapID)
	end
end

local continents = {}          -- mapID -> its continent's mapID (false: none)
local function ContinentOf(mapID)
	if not mapID then return end
	local c = continents[mapID]
	if c == nil then
		local id = mapID
		c = false
		for _ = 1, 8 do
			local up, info = Parent(id)
			if not info then break end
			if info.mapType == CONTINENT then c = id break end
			if not up then break end
			id = up
		end
		continents[mapID] = c
	end
	return c or nil
end

-- a scope's zones with places left, { [mapID] = true }, and how many; nil and why where it has none
local function ScopeMaps(scope, ticked, zones)
	zones = zones or mod.ExploreZones()
	local here, continent
	if scope == "zone" then
		here = HereZone()
		if not here then return nil, L["You're not in a zone with places to explore."] end
	elseif scope == "continent" then
		continent = ContinentOf(PlayerMap())
		if not continent then return nil, L["You're not on a continent with places to explore."] end
	end
	local maps, n = {}, 0
	for _, z in ipairs(zones) do
		local take = z.left > 0 and (scope == "all" or (scope == "continent" and ContinentOf(z.mapID) == continent)
			or (scope == "zone" and z.mapID == here) or (scope == "custom" and type(ticked) == "table" and ticked[z.mapID] == true))
		if take then maps[z.mapID] = true n = n + 1 end
	end
	return maps, n
end
mod.TourScopeMaps = function(scope, ticked) return ScopeMaps(scope, ticked) end

local function SingleID(mapID, key) return mapID .. ":" .. key end
local function ParseSingle(s)
	local m, k = tostring(s):match("^(%d+):(.+)$")
	return tonumber(m), k
end

-- the places left of a tour's scope (its info, above): its zones', then the ones Shift-clicked in elsewhere
function mod.TourScopePlaces(info)
	info = type(info) == "table" and info or {}
	local maps = type(info.maps) == "table" and info.maps or {}
	local places = mod.ExplorePlaces({ maps = maps })
	local want, extra = {}, {}
	for _, s in ipairs(type(info.singles) == "table" and info.singles or {}) do
		local m, k = ParseSingle(s)
		if m and not maps[m] then want[SingleID(m, k)] = true extra[m] = true end
	end
	if next(extra) then
		for _, p in ipairs(mod.ExplorePlaces({ maps = extra })) do
			if want[SingleID(p.mapID, p.key)] then places[#places + 1] = p end
		end
	end
	return places
end

-- a place as a stop of the tour (indoors: said in its title, the waypoint at its middle)
function mod.TourExploreStop(p)
	local name = p.name or ZoneName(p.mapID)
	return { kind = "explore", map = p.mapID, x = p.x, y = p.y, piece = p.key,
		title = p.indoor and L["%s (indoors)"]:format(name) or name }
end

--------------------------------------------------------------------------------
-- The simple order, without the planner: zone by zone, the zone with the place nearest where you are (then the
-- last place) next, and through it each nearest place next. On the stitched map, in its px (both ways alike)
--------------------------------------------------------------------------------

local function At(mapID, x, y)
	local l, r, t, b = S.Rect(mapID)
	if not l then return end
	local W, H = S.Size()
	return (l + x * (r - l)) * (W or 1), (t + y * (b - t)) * (H or 1)
end

-- where you are (as At), or nil: on your map, else the maps above it
local function Here()
	local mapID = PlayerMap()
	for _ = 1, 6 do
		if not mapID then return end
		local _, x, y = Safe.PlayerPos(mapID)
		if x then
			local ax, ay = At(mapID, x, y)
			if ax then return ax, ay end
		end
		mapID = Parent(mapID)
	end
end

local function Nearest(items, cx, cy)
	local pick, best = 1, nil
	if cx then
		for i, q in ipairs(items) do
			if q.x then
				local d = (q.x - cx) ^ 2 + (q.y - cy) ^ 2
				if not best or d < best then pick, best = i, d end
			end
		end
	end
	return pick, best
end

-- places in order, from (fx, fy) or the first zone's first place; and the zones in that order, { mapID, places }
local function Order(places, fx, fy)
	local byZone, left = {}, {}
	for _, p in ipairs(places) do
		local items = byZone[p.mapID]
		if not items then
			items = {}
			byZone[p.mapID] = items
			left[#left + 1] = p.mapID
		end
		local x, y = At(p.mapID, p.x, p.y)
		items[#items + 1] = { p = p, x = x, y = y }
	end
	table.sort(left)
	local out, zones = {}, {}
	local cx, cy = fx, fy
	while #left > 0 do
		local pick, best = 1, nil
		if cx then
			for i, id in ipairs(left) do
				local _, d = Nearest(byZone[id], cx, cy)
				if d and (not best or d < best) then pick, best = i, d end
			end
		end
		local id = table.remove(left, pick)
		local items, from = byZone[id], #out
		while #items > 0 do
			local q = table.remove(items, (Nearest(items, cx, cy)))
			out[#out + 1] = q.p
			if q.x then cx, cy = q.x, q.y end
		end
		zones[#zones + 1] = { mapID = id, places = #out - from }
	end
	return out, zones
end

--------------------------------------------------------------------------------
-- Starting a tour
--------------------------------------------------------------------------------

local function ShowList(on)
	if not list then
		if not on then return end
		RefreshList("build")
	end
	if on then
		local at = mod.db.tourAt
		if at then
			list:ClearAllPoints()
			list:SetPoint(at[1], UIParent, at[2], at[3], at[4])
		end
		RefreshList("open")
	end
	list:SetShown(on)
end

-- the stops set and started; the list opened (the map's, as it next opens if it's closed)
local function Begin(stops, info, overview)
	overview = type(overview) == "table" and overview or {}
	info.first = type(overview.first) == "string" and overview.first or nil
	info.seconds = type(overview.seconds) == "number" and overview.seconds or nil
	local warnings = {}
	for _, w in ipairs(type(overview.warnings) == "table" and overview.warnings or {}) do
		if type(w) == "string" then warnings[#warnings + 1] = w end
	end
	info.warnings = #warnings > 0 and warnings or nil
	local n = mod.TourSet(stops, info)
	if n == 0 then ns:Print(L["Nothing left to explore there."]) return false end
	local st = mod.TourState()
	if not (st.running and not st.paused) then mod.TourStart() end   -- (one running goes on with it: TourSet)
	local zones, seen = 0, {}
	for _, s in ipairs(stops) do
		if s.kind == "explore" and not seen[s.map] then seen[s.map] = true zones = zones + 1 end
	end
	ns:Print(L["Exploration tour: %d place(s) in %d zone(s)."], n, zones)
	ShowList(true)
	return true
end

-- the places planned (the planner's, else the simple order), then begun
local function Plan(places, info)
	if planning then
		if planning.handle and planning.handle.Cancel then pcall(planning.handle.Cancel, planning.handle) end
		planning = nil
	end
	if #places == 0 then ns:Print(L["Nothing left to explore there."]) return false end
	if mod.TourPlan then
		local job = {}
		planning = job
		local handle = mod.TourPlan(places, { scope = info.scope }, function(stops, overview)
			if planning ~= job then return end   -- (cancelled: another plan since)
			planning = nil
			Begin(type(stops) == "table" and stops or {}, info, overview)
			if picker and picker:IsShown() then RefreshPicker() end
		end)
		if planning == job then job.handle = handle end
		if picker and picker:IsShown() then RefreshPicker() end
		return true
	end
	local ordered = Order(places, Here())
	local stops = {}
	for i, p in ipairs(ordered) do stops[i] = mod.TourExploreStop(p) end
	return Begin(stops, info)
end

-- the places Shift-clicked into the tour there is now, still left (a new one started from the picker takes them)
local function Singles()
	local st = mod.TourState and mod.TourState()
	local info = st and st.info
	if not (info and info.from == "explore" and type(info.singles) == "table") then return {} end
	local out = {}
	for _, s in ipairs(info.singles) do
		local m, k = ParseSingle(s)
		if m and mod.ExploreDone(m, k) == false then out[#out + 1] = s end
	end
	return out
end

-- the picker's Start tour: the scope's places left, and the ones Shift-clicked into the tour there is
function mod.TourPickStart(scope, ticked)
	local pick = Pick()
	scope = scope or pick.scope
	ticked = ticked or pick.maps
	local maps, n = ScopeMaps(scope, ticked)
	if not maps then ns:Print(n) return false end
	local info = { from = "explore", scope = scope, maps = maps, singles = Singles() }
	return Plan(mod.TourScopePlaces(info), info)
end

-- the list's Re-plan: the planner's, else the scope's places left in the simple order (the skipped ones too:
-- they're left)
local function Replan()
	local st = mod.TourState and mod.TourState()
	if not (st and st.info.from == "explore") then return false end
	if mod.TourReplan then mod.TourReplan() return true end
	local info = {}
	for k, v in pairs(st.info) do info[k] = v end
	return Plan(mod.TourScopePlaces(info), info)
end

--------------------------------------------------------------------------------
-- Shift-click on a place (Explore.lua's pin, or inside its outline: WorldMap.lua)
--------------------------------------------------------------------------------

-- a place (ExplorePlaces' kind) into the tour: at its end (with its scope, for a re-plan), else a tour of it
-- alone, started. True if it went in
function mod.TourShiftPlace(place)
	if type(place) ~= "table" or not place.mapID or not place.key or not mod.TourSet then return false end
	local stop = mod.TourExploreStop(place)
	if mod.ExploreDone(place.mapID, place.key) == true then
		ns:Print(L["%s is explored already."], stop.title)
		return false
	end
	local st = mod.TourState()
	if st and st.stops[st.index] then
		for i = st.index, #st.stops do
			local s = st.stops[i]
			if not s.done and s.kind == "explore" and s.map == place.mapID and s.piece == place.key then
				ns:Print(L["%s is in the tour already."], stop.title)
				return false
			end
		end
		local info
		if st.info.from == "explore" then
			info = {}
			for k, v in pairs(st.info) do info[k] = v end
			local singles = {}
			for i, s in ipairs(type(info.singles) == "table" and info.singles or {}) do singles[i] = s end
			if not (type(info.maps) == "table" and info.maps[place.mapID]) then singles[#singles + 1] = SingleID(place.mapID, place.key) end
			info.singles = singles
		end
		local n = mod.TourAdd(stop, info)
		if not n then return false end
		ns:Print(L["Added to the tour: %s (stop %d)."], stop.title, n)
		return true
	end
	local info = { from = "explore", scope = "custom", maps = {}, singles = { SingleID(place.mapID, place.key) } }
	if mod.TourSet({ stop }, info) == 0 then return false end
	mod.TourStart()
	ns:Print(L["Tour started: %s."], stop.title)
	ShowList(true)
	return true
end

-- a Shift-click on the map (WorldMap.lua's, no pin under it): the place whose outline it's inside, shown on the
-- map, into the tour. False outside them all: the click goes on as it was
function mod.TourShiftClick()
	if not (mod.ExplorePlaceAt and mod.CursorWorld) then return false end
	local u, v = mod.CursorWorld()
	if not u then return false end
	local place = mod.ExplorePlaceAt(u, v)
	if not place then return false end
	mod.TourShiftPlace(place)
	return true
end

--------------------------------------------------------------------------------
-- The frames' common parts
--------------------------------------------------------------------------------

local function Button(parent, width, text, fn, tip)
	local b = CreateFrame("Button", nil, parent, "UIPanelButtonTemplate")
	b:SetSize(width, 22)
	b:SetText(text)
	b:SetScript("OnClick", fn)
	if tip then
		b:SetScript("OnEnter", function(self)
			GameTooltip:SetOwner(self, "ANCHOR_BOTTOM")
			GameTooltip:AddLine(tip, 1, 1, 1, true)
			GameTooltip:Show()
		end)
		b:SetScript("OnLeave", GameTooltip_Hide)
	end
	return b
end

-- a small window over the map: the map window's own frame, its title bar and X; dragged, and kept where it's put
local function Window(name, title, width, height, key, point, x, y)
	local map = _G.WorldMapFrame
	local f = CreateFrame("Frame", name, map or UIParent)
	if mod.padRoots then mod.padRoots[#mod.padRoots + 1] = f end   -- (the gamepad's cursor presses its buttons)
	local sc = map and map.ScrollContainer
	f:SetPoint(point, sc or UIParent, point, x, y)
	f:SetFrameStrata("DIALOG")
	f:EnableMouse(true)
	f:EnableMouseWheel(true)
	local top, head = Look:Window(f, title)
	f:SetSize(width, height + top)
	f.head, f.top = head, top
	f:SetMovable(true)
	f:SetClampedToScreen(true)
	f:RegisterForDrag("LeftButton")
	f:SetScript("OnDragStart", function(self) self:StartMoving() end)
	f:SetScript("OnDragStop", function(self)
		self:StopMovingOrSizing()
		local point, _, relPoint, x, y = self:GetPoint(1)
		if point then mod.db[key] = { point, relPoint, x, y } end
	end)
	f:Hide()
	if not hooked then
		hooked = true
		tinsert(mod.tourHooks, function(why)
			if list and list:IsShown() then RefreshList(why) end
			if picker and picker:IsShown() then RefreshPicker() end
		end)
	end
	return f
end

local function Text(parent, font, width)
	local s = parent:CreateFontString(nil, "OVERLAY", font or "GameFontHighlightSmall")
	s:SetJustifyH("LEFT")
	if width then s:SetWidth(width) end
	return s
end

local function Levels(mapID)
	local lv = ns.MapLevels and ns.MapLevels[mapID]
	return lv and L["Level %d-%d"]:format(lv[1], lv[2]) or ""
end

--------------------------------------------------------------------------------
-- The picker
--------------------------------------------------------------------------------

local SCOPE_TEXT = {
	all = { L["Everything"], L["Every zone with places left, on both continents"] },
	continent = { L["This continent"], L["Every zone with places left on the continent you're on"] },
	zone = { L["This zone"], L["The zone you're in"] },
	custom = { L["Custom"], L["The zones you tick below"] },
}

-- the zones with places left, for the custom list: by continent, then name
local function ReadZones()
	zoneList = mod.ExploreZones()
	local rows = {}
	for _, z in ipairs(zoneList) do
		if z.left > 0 then
			rows[#rows + 1] = { mapID = z.mapID, left = z.left, all = z.all, name = ZoneName(z.mapID),
				continent = ZoneName(ContinentOf(z.mapID)) }
		end
	end
	table.sort(rows, function(a, b)
		if a.continent ~= b.continent then return a.continent < b.continent end
		if a.name ~= b.name then return a.name < b.name end
		return a.mapID < b.mapID
	end)
	picker.zones = rows
end

local function SetScope(scope)
	Pick().scope = scope
	RefreshPicker()
end

RefreshPicker = function()
	local pick = Pick()
	for _, scope in ipairs(SCOPES) do
		local r = picker.scopes[scope]
		r:SetChecked(pick.scope == scope)
		local maps, n = ScopeMaps(scope, pick.maps, zoneList)
		if maps then
			local places = 0
			for _, z in ipairs(zoneList) do if maps[z.mapID] then places = places + z.left end end
			r.count:SetText(L["%d place(s) in %d zone(s)"]:format(places, n))
			r.counts = places
		else
			r.count:SetText(n)
			r.counts = 0
		end
	end
	local rows = picker.zones
	picker.offset = math.max(0, math.min(picker.offset or 0, #rows - PICK_ROWS))
	for i, row in ipairs(picker.rows) do
		local z = rows[picker.offset + i]
		row.zone = z
		if z then
			row.check:SetShown(pick.maps[z.mapID] == true)
			row.text:SetText(z.name)
			row.info:SetText(("%d/%d  %s"):format(z.left, z.all, Levels(z.mapID)))
			row:SetAlpha(pick.scope == "custom" and 1 or 0.6)
		end
		row:SetShown(z ~= nil)
	end
	picker.empty:SetShown(#rows == 0)
	local singles = #Singles()
	picker.singles:SetText(singles > 0 and L["Plus %d place(s) you Shift-clicked into the tour"]:format(singles) or "")
	local chosen = picker.scopes[pick.scope] and picker.scopes[pick.scope].counts or 0
	picker.start:SetText(planning and L["Planning..."] or L["Start tour"])
	picker.start:SetEnabled(not planning and chosen + singles > 0)
end

local function BuildPicker()
	picker = Window("OpenMapTourPicker", L["Plan an exploration tour"], 400, 440, "tourPickAt", "TOPLEFT", 8, -66)
	local top = picker.top
	picker.scopes = {}
	for i, scope in ipairs(SCOPES) do
		local r = CreateFrame("CheckButton", nil, picker, "UIRadioButtonTemplate")
		r:SetSize(16, 16)
		r:SetPoint("TOPLEFT", 16, -12 - top - (i - 1) * 34)
		r.label = Text(r, "GameFontNormal")
		r.label:SetPoint("LEFT", r, "RIGHT", 4, 0)
		r.label:SetText(SCOPE_TEXT[scope][1])
		r.count = Text(r, "GameFontHighlightSmall")
		r.count:SetPoint("LEFT", r.label, "RIGHT", 8, 0)
		r.note = Text(r, "GameFontDisableSmall", 350)
		r.note:SetPoint("TOPLEFT", r, "BOTTOMLEFT", 20, -1)
		r.note:SetText(SCOPE_TEXT[scope][2])
		r:SetScript("OnClick", function() SetScope(scope) end)
		picker.scopes[scope] = r
	end
	local y = -12 - top - #SCOPES * 34 - 4
	picker.all = Button(picker, 160, L["Select All Unexplored"], function()
		local pick = Pick()
		wipe(pick.maps)
		for _, z in ipairs(picker.zones) do pick.maps[z.mapID] = true end
		SetScope("custom")
	end, L["Tick every zone with places left, on both continents."])
	picker.all:SetPoint("TOPLEFT", 36, y)
	picker.clear = Button(picker, 70, L["Clear"], function()
		wipe(Pick().maps)
		SetScope("custom")
	end, L["Untick every zone."])
	picker.clear:SetPoint("LEFT", picker.all, "RIGHT", 6, 0)
	picker.rows = {}
	for i = 1, PICK_ROWS do
		local row = CreateFrame("Button", nil, picker)
		row:SetSize(348, 18)
		row:SetPoint("TOPLEFT", 36, y - 28 - (i - 1) * 18)
		row:SetHighlightTexture("Interface\\QuestFrame\\UI-QuestTitleHighlight", "ADD")
		row.box = row:CreateTexture(nil, "ARTWORK")
		row.box:SetSize(16, 16)
		row.box:SetPoint("LEFT", 0, 0)
		row.box:SetTexture("Interface\\Buttons\\UI-CheckBox-Up")
		row.check = row:CreateTexture(nil, "OVERLAY")
		row.check:SetAllPoints(row.box)
		row.check:SetTexture("Interface\\Buttons\\UI-CheckBox-Check")
		row.text = Text(row, "GameFontHighlightSmall")
		row.text:SetPoint("LEFT", 20, 0)
		row.text:SetWordWrap(false)
		row.info = Text(row, "GameFontDisableSmall")
		row.info:SetPoint("RIGHT", -2, 0)
		row.info:SetJustifyH("RIGHT")
		row.text:SetPoint("RIGHT", row.info, "LEFT", -6, 0)
		row:SetScript("OnClick", function(self)
			local z = self.zone
			if not z then return end
			local pick = Pick()
			pick.maps[z.mapID] = not pick.maps[z.mapID] or nil
			SetScope("custom")       -- (ticking one is the custom scope's)
		end)
		row:SetScript("OnEnter", function(self)
			local z = self.zone
			if not z then return end
			GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
			GameTooltip:AddLine(z.name, 1, 0.82, 0)
			GameTooltip:AddLine(L["Places left to explore: %d of %d"]:format(z.left, z.all), 1, 1, 1)
			local lv = Levels(z.mapID)
			if lv ~= "" then GameTooltip:AddLine(lv, 1, 1, 1) end
			GameTooltip:Show()
		end)
		row:SetScript("OnLeave", GameTooltip_Hide)
		picker.rows[i] = row
	end
	picker:SetScript("OnMouseWheel", function(self, delta)
		self.offset = (self.offset or 0) - delta * 3
		RefreshPicker()
	end)
	picker.empty = Text(picker, "GameFontDisableSmall", 340)
	picker.empty:SetPoint("TOPLEFT", 36, y - 30)
	picker.empty:SetText(L["Every zone is explored."])
	picker.singles = Text(picker, "GameFontHighlightSmall", 360)
	picker.singles:SetPoint("BOTTOMLEFT", 18, 64)
	local hint = Text(picker, "GameFontDisableSmall", 366)
	hint:SetPoint("BOTTOMLEFT", 18, 42)
	hint:SetText(L["Shift-click a place to explore on the map to add it to the tour."])
	picker.start = Button(picker, 120, L["Start tour"], function() mod.TourPickStart() end,
		L["A tour through the places left in the zones chosen, and any you Shift-clicked into the tour: one stop at a time, as the waypoint (and TomTom's arrow, if you use it). It starts where you are."])
	picker.start:SetPoint("BOTTOMRIGHT", -16, 12)
	Button(picker, 110, L["Tour list"], function() ShowList(true) end, L["The tour's stops, in order."]):SetPoint("BOTTOMLEFT", 16, 12)
end

function mod:ToggleTourPicker(on)
	if on == nil then on = not (picker and picker:IsShown()) end
	if not on then
		if picker then picker:Hide() end
		return
	end
	if not picker then BuildPicker() end
	local map = _G.WorldMapFrame
	if map and not map:IsShown() and ToggleWorldMap then ToggleWorldMap() end
	local at = mod.db.tourPickAt
	if at then
		picker:ClearAllPoints()
		picker:SetPoint(at[1], UIParent, at[2], at[3], at[4])
	end
	ReadZones()
	local pick = Pick()
	if not SCOPE_TEXT[pick.scope] then pick.scope = "all" end
	RefreshPicker()
	picker:Show()
end
function mod.TourPickerShown() return picker and picker:IsShown() or false end

--------------------------------------------------------------------------------
-- The tour's list
--------------------------------------------------------------------------------

local function StopTitle(s)
	if s.title and s.title ~= "" then return s.title end
	return ZoneName(s.map)
end

-- what the list's top says: the first leg (before it's begun) or the stop in hand; what's left; the warnings
local function Overview(st)
	if not st then return L["No tour yet: choose its zones, or Shift-click a place to explore on the map."], "", "" end
	local info = st.info or {}
	local first
	if not st.current then first = L["Tour done."]
	elseif st.index == 1 and type(info.first) == "string" then first = info.first
	elseif st.paused or not st.running then first = L["Paused: %s"]:format(StopTitle(st.current))
	else first = L["Now: %s"]:format(StopTitle(st.current)) end
	local places, zones, seen = 0, 0, {}
	local warnings, said = {}, {}
	for _, w in ipairs(type(info.warnings) == "table" and info.warnings or {}) do
		if not said[w] then said[w] = true warnings[#warnings + 1] = w end
	end
	for i = st.index, #st.stops do
		local s = st.stops[i]
		if not s.done then
			if s.kind == "explore" then
				places = places + 1
				if not seen[s.map] then seen[s.map] = true zones = zones + 1 end
			end
			if s.warn and not said[s.warn] then said[s.warn] = true warnings[#warnings + 1] = s.warn end
		end
	end
	local left = L["%d place(s) left in %d zone(s)"]:format(places, zones)
	if st.index == 1 and type(info.seconds) == "number" and info.seconds > 0 then
		left = left .. "  " .. L["About %d min"]:format(math.max(1, math.floor(info.seconds / 60 + 0.5)))
	end
	return first, left, table.concat(warnings, "; ")
end

local function Glide(s)
	if not (S.Rect(s.map) and mod.ToWorld and mod.Glide) then return end
	local u, v = mod.ToWorld(s.map, s.x, s.y)
	local zoom = mod.ViewNow and select(3, mod.ViewNow()) or 1
	mod.Glide(u, v, math.max(zoom or 1, (mod.FitZoom and mod.FitZoom(s.map) or 1) * 1.5))
end

local function RowEnter(self)
	local s = self.stop
	if not s then return end
	GameTooltip:SetOwner(self, "ANCHOR_LEFT")
	GameTooltip:AddLine(StopTitle(s), 1, 0.82, 0, true)
	GameTooltip:AddLine(("%s  %.1f, %.1f"):format(ZoneName(s.map), s.x * 100, s.y * 100), 1, 1, 1)
	if s.kind == "travel" then GameTooltip:AddLine(L["Travel: a flight master, a boat or your hearthstone"], TRAVEL[1], TRAVEL[2], TRAVEL[3], true) end
	if s.warn then GameTooltip:AddLine(s.warn, ORANGE[1], ORANGE[2], ORANGE[3], true) end
	if s.done == "skipped" then GameTooltip:AddLine(L["Skipped: Re-plan brings it back"], 0.6, 0.6, 0.6, true) end
	GameTooltip:AddLine(Gold(L["Click: show it on the map"]), 0.6, 0.6, 0.6)
	GameTooltip:Show()
end

RefreshList = function(why)
	if why == "build" then
		list = Window("OpenMapTour", L["Tour"], 420, LIST_ROWS * 18 + 100, "tourAt", "BOTTOMRIGHT", -8, 40)
		local top = list.top
		list.first = Text(list, "GameFontNormal", 388)
		list.first:SetPoint("TOPLEFT", 16, -10 - top)
		list.first:SetWordWrap(false)
		list.left = Text(list, "GameFontHighlightSmall", 388)
		list.left:SetPoint("TOPLEFT", 16, -28 - top)
		list.warn = Text(list, "GameFontNormalSmall", 388)
		list.warn:SetPoint("TOPLEFT", 16, -42 - top)
		list.warn:SetTextColor(ORANGE[1], ORANGE[2], ORANGE[3])
		list.warn:SetWordWrap(false)
		list.rows = {}
		for i = 1, LIST_ROWS do
			local row = CreateFrame("Button", nil, list)
			row:SetSize(388, 18)
			row:SetPoint("TOPLEFT", 16, -58 - top - (i - 1) * 18)
			row:SetHighlightTexture("Interface\\QuestFrame\\UI-QuestTitleHighlight", "ADD")
			row.mark = row:CreateTexture(nil, "ARTWORK")
			row.mark:SetSize(12, 12)
			row.mark:SetPoint("LEFT", 0, 0)
			row.mark:SetTexture("Interface\\ChatFrame\\ChatFrameExpandArrow")
			row.text = Text(row, "GameFontHighlightSmall")
			row.text:SetPoint("LEFT", 14, 0)
			row.text:SetPoint("RIGHT")
			row.text:SetWordWrap(false)
			row:SetScript("OnClick", function(self) if self.stop then Glide(self.stop) end end)
			row:SetScript("OnEnter", RowEnter)
			row:SetScript("OnLeave", GameTooltip_Hide)
			list.rows[i] = row
		end
		list:SetScript("OnMouseWheel", function(self, delta)
			self.offset = (self.offset or 0) - delta * 3
			RefreshList()
		end)
		local x = 16
		local function Add(width, text, fn, tip)
			local b = Button(list, width, text, fn, tip)
			b:SetPoint("BOTTOMLEFT", x, 12)
			x = x + width + 4
			return b
		end
		list.skip = Add(70, L["Skip"], function() mod.TourSkip() end, L["Skip the stop in hand and go on to the next (Re-plan brings it back)."])
		list.pause = Add(76, L["Pause"], function()
			local st = mod.TourState()
			if not st then return end
			if not st.running then mod.TourStart()
			elseif st.paused then mod.TourResume()
			else mod.TourPause() end
		end, L["Pause the tour (nothing of it in TomTom or as the waypoint meanwhile), or go on with it."])
		list.stop = Add(62, L["Stop"], function() mod.TourStop(true) end, L["Stop the tour and forget its stops."])
		list.replan = Add(76, L["Re-plan"], Replan, L["Plan the rest of the tour again from where you are, with the places you skipped."])
		list.zones = Add(96, L["Choose zones"], function() mod:ToggleTourPicker(true) end, L["Plan a new exploration tour: the zones it goes through."])
		return
	end
	local st = mod.TourState and mod.TourState()
	local first, left, warn = Overview(st)
	list.first:SetText(first)
	list.left:SetText(left)
	list.warn:SetText(warn)
	local stops = st and st.stops or {}
	if why == "open" or why == "next" or why == "start" or why == "set" then
		list.offset = (st and st.index or 1) - 3              -- (the stop in hand in view)
	end
	list.offset = math.max(0, math.min(list.offset or 0, #stops - LIST_ROWS))
	for i, row in ipairs(list.rows) do
		local n = list.offset + i
		local s = stops[n]
		row.stop = s
		if s then
			local now = st.current == s
			row.mark:SetShown(now)
			local text = ("%d. %s"):format(n, StopTitle(s))
			if s.kind == "explore" or s.kind == "point" then text = text .. "  |cff999999" .. ZoneName(s.map) .. "|r" end
			if s.done == "done" then text = text .. "  |cff80f070(" .. L["done"] .. ")|r"
			elseif s.done == "skipped" then text = text .. "  |cff999999(" .. L["skipped"] .. ")|r" end
			if s.warn then text = text .. "  |cffff9933" .. s.warn .. "|r" end
			row.text:SetText(text)
			if s.done then row.text:SetTextColor(0.55, 0.55, 0.55)
			elseif s.kind == "travel" then row.text:SetTextColor(TRAVEL[1], TRAVEL[2], TRAVEL[3])
			elseif now then row.text:SetTextColor(1, 0.82, 0)
			else row.text:SetTextColor(1, 1, 1) end
		end
		row:SetShown(s ~= nil)
	end
	local live = st and st.current ~= nil
	list.skip:SetEnabled(live and st.running and not st.paused or false)
	list.pause:SetText(live and st.running and not st.paused and L["Pause"] or (live and st.running and L["Resume"] or L["Start"]))
	list.pause:SetEnabled(live or false)
	list.stop:SetEnabled(st ~= nil)
	list.replan:SetEnabled(st ~= nil and (st.info or {}).from == "explore" and not planning)
end

function mod:ToggleTourList(on)
	if on == nil then on = not (list and list:IsShown()) end
	local map = _G.WorldMapFrame
	if on and map and not map:IsShown() and ToggleWorldMap then ToggleWorldMap() end
	ShowList(on)
end
function mod.TourListShown() return list and list:IsShown() or false end

-- the map's menu (Panel.lua's Rows, after Show places to explore): the picker, and the tour's list
function mod.TourPickerRows(row)
	return {
		row(L["Plan an exploration tour"], "tourPicker", { texture = "Interface\\Icons\\INV_Misc_Map02", icon = true },
			mod.TourPickerShown, function(on) mod:ToggleTourPicker(on) end),
		row(L["Tour list"], "tourList", { texture = "Interface\\Icons\\Ability_Hunter_Pathfinding", icon = true },
			mod.TourListShown, function(on) mod:ToggleTourList(on) end),
	}
end
