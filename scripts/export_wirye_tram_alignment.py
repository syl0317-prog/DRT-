"""Export the mapped Wirye tram tracks from OpenStreetMap API map XML files."""
import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET


OUTPUT = Path(__file__).resolve().parents[1] / "data/processed/wirye_tram_osm_alignment.json"
MAIN = ("857253580", "1471729547", "1471729546")
BRANCH = "1465010884"
JUNCTION = "13437053755"
ORDERS = {
    "TRAM_WIRYE_MAIN": ("101", "102", "103", "104", "105", "106", "107", "108", "111", "112"),
    "TRAM_WIRYE_BRANCH": ("108", "109", "110"),
}


def tags(element):
    return {tag.get("k"): tag.get("v") for tag in element.findall("tag")}


def build(files):
    nodes, ways, relations = {}, {}, {}
    for filename in files:
        root = ET.parse(filename).getroot()
        for target, kind in ((nodes, "node"), (ways, "way"), (relations, "relation")):
            target.update({element.get("id"): element for element in root.findall(kind)})

    def track(way_id):
        way = ways[way_id]
        meta = tags(way)
        if meta.get("railway") != "tram" and meta.get("construction:railway") != "tram":
            raise ValueError(f"OSM way {way_id} is not mapped as a tram track")
        return [node.get("ref") for node in reversed(way.findall("nd"))]

    main = track(MAIN[0])
    for way_id in MAIN[1:]:
        segment = track(way_id)
        if main[-1] != segment[0]:
            raise ValueError(f"Disconnected main track at OSM way {way_id}")
        main.extend(segment[1:])
    branch = track(BRANCH)
    if branch[0] != JUNCTION:
        raise ValueError("OSM branch no longer begins at the selected junction")
    branch = main[:main.index(JUNCTION)] + branch

    # Match the published station numbers to the OSM stop areas on these tracks.
    station_members = {}
    for relation in relations.values():
        meta = tags(relation)
        if meta.get("public_transport") == "stop_area":
            station_members.setdefault(meta.get("ref"), set()).update(
                member.get("ref") for member in relation.findall("member")
                if member.get("type") == "node" and member.get("role") == "stop")

    routes = {}
    for route_id, path in zip(ORDERS, (main, branch)):
        order = ORDERS[route_id]
        positions = {}
        for station in order:
            matches = [i for i, node in enumerate(path) if node in station_members[station]]
            if len(matches) != 1:
                raise ValueError(f"{route_id}: expected one mapped stop position for {station}, got {matches}")
            positions[f"TRAM_{station}"] = matches[0]
        indices = list(positions.values())
        if sorted(set(indices)) != indices:
            raise ValueError(f"{route_id}: station positions are out of order")
        first, last = indices[0], indices[-1]
        points = [[float(nodes[node].get(key)) for key in ("lat", "lon")] for node in path[first:last + 1]]
        routes[route_id] = {"stop_indices": {stop: index - first for stop, index in positions.items()},
                            "points": points}

    return {"source": "© OpenStreetMap contributors", "license": "ODbL 1.0",
            "ways": {way_id: {key: ways[way_id].get(key) for key in ("version", "timestamp")}
                     for way_id in (*MAIN, BRANCH)},
            "branch_junction_node": JUNCTION, "routes": routes}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path, help="OSM API map XML excerpts covering the line")
    args = parser.parse_args()
    OUTPUT.write_text(json.dumps(build(args.files), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
