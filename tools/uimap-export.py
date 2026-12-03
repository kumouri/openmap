# Exports what uimap.World computes as JSON, for a program outside the game (a web map, a tracker, a
# companion site) that has to place a character's (mapID, x, y) -- or a game map's world yards -- on
# one stitched map. Read-only: it builds nothing under OpenMap/, and changes nothing in the addon.
#
#   python -P tools/uimap-export.py <cache dir> <out.json> [build]
#
# The tables are the same ones the addon's data tools read, fetched as CSV from wago.tools into the
# cache folder (reused if already there). The client is the one the tools build for
# (OPENMAP_CLIENT, tools/clients.py); the build defaults to that client's.
#
# The output (one file, comments here rather than in it):
#   build, client, world     the tables' build, the client's name, and the map everything is on (947)
#   maps[]                    one per map in the game's UiMap table:
#     id, name, parent          its UiMap id, name (the client's language) and parent
#     rect                      [l, r, t, b], normalized on the world map, as C_Map.GetMapRectOnMap
#                               gives it -- or null when the map isn't placed there
#     art                       {id, width, height, tileWidth, tileHeight} (phase 0), or null
#   yards{}                   per game map (Map.dbc id): the regions that place it on the world map,
#                             each {x0, x1, y0, y1, au, bu, av, bv}, where a world position (x, y) in
#                             yards lands at u = au + bu * y, v = av + bv * x (normalized, 947)
#   stitched{}                the client's own stitched world (World.lua: {continents, zones, yards,
#                             minimap}), or null for a client that draws the game's own map instead:
#                             zones maps a UiMap id to the game map its World art is cut from
#
# A consumer that has a position inside one zone: u = l + x * (r - l), v = t + y * (b - t) with that
# zone's rect. One that has world yards and the game map they are on: the yards[] entry whose
# region box holds the point. Both are what the addon does in Map/Stitch.lua.
import json, os, sys, time, urllib.request, csv

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import clients, uimap  # noqa: E402

TABLES = ("UiMap", "UiMapAssignment", "UiMapXMapArt", "UiMapArt", "UiMapArtStyleLayer", "Map")


def fetch(cache, name, build):
    p = os.path.join(cache, "%s-%s.csv" % (name, build))
    if not os.path.exists(p) or os.path.getsize(p) < 100:
        req = urllib.request.Request("https://wago.tools/db2/%s/csv?build=%s" % (name, build),
                                     headers={"User-Agent": "openmap-export/1"})
        open(p, "wb").write(urllib.request.urlopen(req, timeout=60).read())
        time.sleep(0.2)
    return p


def main(argv):
    if len(argv) < 3:
        raise SystemExit("usage: python -P tools/uimap-export.py <cache dir> <out.json> [build]")
    cache, out_path = argv[1], argv[2]
    build = argv[3] if len(argv) > 3 else clients.BUILD
    os.makedirs(cache, exist_ok=True)
    for t in TABLES:
        fetch(cache, t, build)

    w = uimap.World(cache, suffix="-" + build)
    maps = []
    for mid, row in sorted(w.uimap.items()):
        art = w.art(mid)
        maps.append({
            "id": mid,
            "name": row.get("Name_lang", ""),
            "parent": int(row.get("ParentUiMapID") or 0),
            "rect": list(w.rect(mid)) if w.rect(mid) else None,
            "art": ({"id": art[0], "width": art[1], "height": art[2],
                     "tileWidth": art[3], "tileHeight": art[4]} if art else None),
        })
    yards = {}
    for gid in sorted(w.gamemap):
        rows = w.yards(gid)
        if rows:
            yards[str(gid)] = [{"x0": r[0], "x1": r[1], "y0": r[2], "y1": r[3],
                                "au": r[4], "bu": r[5], "av": r[6], "bv": r[7]} for r in rows]

    stitched = uimap.read_world(os.path.join(clients.DATA, "World.lua"))
    if stitched:
        stitched = {"continents": stitched["continents"],
                    "zones": {str(k): v for k, v in stitched["zones"].items()},
                    "yards": {str(k): [list(r) for r in rows] for k, rows in stitched["yards"].items()},
                    "minimap": {str(k): v for k, v in stitched["minimap"].items()}}

    out = {"build": build, "client": clients.NAME, "world": uimap.WORLD,
           "maps": maps, "yards": yards, "stitched": stitched}
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, sort_keys=False)
        f.write("\n")
    placed = sum(1 for m in maps if m["rect"])
    print("%s: %d maps (%d placed on %d), %d game maps with yards -> %s"
          % (build, len(maps), placed, uimap.WORLD, len(yards), out_path))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
