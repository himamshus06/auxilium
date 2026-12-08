"""Extract OSM pedestrian-related ways for the AUXILIUM Mangalore area."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import shutil
import time
import xml.etree.ElementTree as ET
import re

import requests
from shapely.geometry import LineString, MultiLineString, box, mapping, shape


OUTPUT_DIR = Path(__file__).resolve().parent / "output"
OUTPUT_FILE = OUTPUT_DIR / "pedestrian_paths.geojson"
DEFAULT_OVERPASS_URL = "https://overpass.kumi.systems/api/interpreter"
DEFAULT_GEOFABRIK_URL = "https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf"
DEFAULT_PBF_FILE = Path(__file__).resolve().parent / "cache" / "southern-zone-latest.osm.pbf"
DEFAULT_OSM_API_URL = "https://api.openstreetmap.org/api/0.6/map"
USER_AGENT = "AUXILIUM-AccessibilityResearch/1.0 (student project)"

# Same coverage as ingest_mapillary.py: west, south, east, north.
DEFAULT_BBOX = (74.78, 12.80, 75.05, 13.00)
DEFAULT_TILE_SIZE = 0.05
REQUEST_DELAY_SECONDS = 1.0
REQUEST_CONNECT_TIMEOUT_SECONDS = 20
REQUEST_READ_TIMEOUT_SECONDS = 120

# Include dedicated pedestrian ways and roads that can carry pedestrian access.
HIGHWAY_VALUES = "footway|path|pedestrian|steps|crossing|cycleway|bridleway|corridor|service|living_street|residential|track|unclassified|road|tertiary|secondary|primary"
ELIGIBLE_HIGHWAYS = set(HIGHWAY_VALUES.split("|"))


def is_eligible_pedestrian_way(tags):
    if "sidewalk" not in tags and tags.get("highway") not in ELIGIBLE_HIGHWAYS:
        return False
    foot_access = tags.get("foot", "").lower()
    if foot_access == "no":
        return False
    if tags.get("access", "").lower() in {"no", "private"} and foot_access not in {"yes", "designated", "permissive", "official"}:
        return False
    return True


def bbox_tiles(bbox, tile_size):
    west, south, east, north = bbox
    longitude = west
    while longitude < east:
        latitude = south
        tile_east = min(longitude + tile_size, east)
        while latitude < north:
            tile_north = min(latitude + tile_size, north)
            yield (longitude, latitude, tile_east, tile_north)
            latitude = tile_north
        longitude = tile_east


def overpass_query(tile):
    west, south, east, north = tile
    return f"""
[out:json][timeout:90];
(
  way["highway"~"^({HIGHWAY_VALUES})$"]({south},{west},{north},{east});
  way["sidewalk"]({south},{west},{north},{east});
);
out geom;
"""


def parse_bbox(value):
    try:
        parts = tuple(float(part.strip()) for part in value.split(","))
    except ValueError as error:
        raise argparse.ArgumentTypeError("bbox must be west,south,east,north") from error
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("bbox must be west,south,east,north")
    west, south, east, north = parts
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise argparse.ArgumentTypeError("bbox coordinates are invalid")
    return parts


def fetch_tile(tile, session, overpass_url):
    response = session.post(
        overpass_url,
        data={"data": overpass_query(tile)},
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        timeout=(REQUEST_CONNECT_TIMEOUT_SECONDS, REQUEST_READ_TIMEOUT_SECONDS),
    )
    response.raise_for_status()
    return response.json().get("elements", [])


def fetch_osm_api_tile(tile, session, osm_api_url=DEFAULT_OSM_API_URL):
    """Fetch one small bbox from the official OSM XML map endpoint."""
    west, south, east, north = tile
    response = session.get(
        osm_api_url,
        params={"bbox": f"{west},{south},{east},{north}"},
        headers={"User-Agent": USER_AGENT, "Accept": "application/xml"},
        timeout=(REQUEST_CONNECT_TIMEOUT_SECONDS, REQUEST_READ_TIMEOUT_SECONDS),
    )
    response.raise_for_status()
    root = ET.fromstring(response.content)
    nodes = {
        node.attrib["id"]: {"lon": float(node.attrib["lon"]), "lat": float(node.attrib["lat"])}
        for node in root.findall("node")
        if "id" in node.attrib and "lon" in node.attrib and "lat" in node.attrib
    }
    elements = []
    allowed = set(HIGHWAY_VALUES.split("|"))
    for way in root.findall("way"):
        tags = {tag.attrib["k"]: tag.attrib.get("v", "") for tag in way.findall("tag")}
        if "sidewalk" not in tags and tags.get("highway") not in allowed:
            continue
        geometry = [nodes[ref.attrib["ref"]] for ref in way.findall("nd") if ref.attrib.get("ref") in nodes]
        if len(geometry) >= 2:
            elements.append({"type": "way", "id": int(way.attrib["id"]), "tags": tags, "geometry": geometry})
    return elements


def element_to_feature(element):
    if element.get("type") != "way":
        return None
    geometry = element.get("geometry", [])
    tags = element.get("tags", {})
    if isinstance(geometry, dict):
        geojson_geometry = geometry
    else:
        if len(geometry) < 2:
            return None
        coordinates = [[point["lon"], point["lat"]] for point in geometry]
        geojson_geometry = {"type": "LineString", "coordinates": coordinates}
    properties = {
        **tags,
        "osm_id": int(element["id"]),
        "osm_type": "way",
        "path_id": f"osm_way_{element['id']}",
        "highway": tags.get("highway", "unknown"),
        "surface": tags.get("surface", "unknown"),
        "incline": tags.get("incline", "unknown"),
        "stairs": "yes" if tags.get("highway") == "steps" else "unknown",
        "ramp": tags.get("ramp", "unknown"),
        "wheelchair_access": tags.get("wheelchair", "unknown"),
        "sidewalk": tags.get("sidewalk", "unknown"),
        "crossing": tags.get("crossing", "unknown"),
        "kerb": tags.get("kerb", "unknown"),
        "smoothness": tags.get("smoothness", "unknown"),
        "tactile_paving": tags.get("tactile_paving", "unknown"),
        "source": "openstreetmap",
        "verification_status": "unverified",
        "osm_tags": tags,
    }
    return {
        "type": "Feature",
        "id": properties["path_id"],
        "geometry": geojson_geometry,
        "properties": properties,
    }


def clip_geometry_to_bbox(geometry, bbox):
    """Clip a GeoJSON line geometry and return a valid line-only geometry."""
    if not isinstance(geometry, dict) or geometry.get("type") not in {"LineString", "MultiLineString"}:
        return None
    try:
        clipped = shape(geometry).intersection(box(*bbox))
    except (TypeError, ValueError):
        return None
    if clipped.is_empty:
        return None
    if clipped.geom_type == "LineString" and len(clipped.coords) >= 2:
        return mapping(clipped)
    if clipped.geom_type == "MultiLineString":
        parts = [part for part in clipped.geoms if len(part.coords) >= 2]
        if not parts:
            return None
        return mapping(parts[0]) if len(parts) == 1 else mapping(clipped)
    if clipped.geom_type == "GeometryCollection":
        parts = [part for part in clipped.geoms if part.geom_type == "LineString" and len(part.coords) >= 2]
        if not parts:
            return None
        return mapping(parts[0]) if len(parts) == 1 else mapping(MultiLineString(parts))
    return None


def repair_existing_feature(feature, bbox):
    """Upgrade a previously generated feature without discarding its OSM tags."""
    properties = dict(feature.get("properties") or {})
    path_id = str(properties.get("path_id") or feature.get("id") or "")
    raw_id = properties.get("osm_id")
    if raw_id is None:
        match = re.fullmatch(r"osm_way_(\d+)", path_id)
        raw_id = match.group(1) if match else None
    if raw_id is None:
        return None
    try:
        osm_id = int(raw_id)
    except (TypeError, ValueError):
        return None
    tags = dict(properties.get("osm_tags") or {})
    if not tags:
        normalized_keys = {"osm_id", "osm_type", "path_id", "source", "verification_status", "osm_tags"}
        tags = {key: value for key, value in properties.items() if key not in normalized_keys}
    geometry = clip_geometry_to_bbox(feature.get("geometry"), bbox)
    if not geometry:
        return None
    return element_to_feature({"type": "way", "id": osm_id, "tags": tags, "geometry": geometry})


def repair_existing_geojson(input_path, bbox):
    data = json.loads(Path(input_path).read_text(encoding="utf-8"))
    features_by_id = {}
    discarded = {"invalid_or_unidentifiable": 0, "ineligible_by_osm_access_tags": 0, "outside_bbox_or_empty": 0}
    for feature in data.get("features", []):
        tags = dict((feature.get("properties") or {}).get("osm_tags") or {})
        if not is_eligible_pedestrian_way(tags):
            discarded["ineligible_by_osm_access_tags"] += 1
            continue
        repaired = repair_existing_feature(feature, bbox)
        if repaired is None:
            discarded["invalid_or_unidentifiable"] += 1
            continue
        feature_id = repaired["properties"]["path_id"]
        if feature_id not in features_by_id:
            features_by_id[feature_id] = repaired
        else:
            discarded["outside_bbox_or_empty"] += 1
    return sorted(features_by_id.values(), key=lambda item: item["id"]), discarded


def download_pbf(url, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with requests.Session() as session:
        head = session.head(url, headers={"User-Agent": USER_AGENT}, allow_redirects=True, timeout=(20, 30))
        head.raise_for_status()
        expected_size = int(head.headers.get("Content-Length", "0"))
        if destination.exists() and (not expected_size or destination.stat().st_size == expected_size):
            print(f"Using cached Geofabrik PBF: {destination.resolve()} ({destination.stat().st_size} bytes)")
            return destination.stat().st_size

        partial = destination.with_suffix(destination.suffix + ".part")
        offset = partial.stat().st_size if partial.exists() else 0
        headers = {"User-Agent": USER_AGENT}
        if offset and expected_size and offset < expected_size:
            headers["Range"] = f"bytes={offset}-"
        with session.get(url, headers=headers, stream=True, timeout=(20, 300)) as response:
            response.raise_for_status()
            if offset and response.status_code != 206:
                raise RuntimeError("Geofabrik server did not honor the resume Range request; partial file preserved.")
            if offset:
                content_range = response.headers.get("Content-Range", "")
                expected_prefix = f"bytes {offset}-"
                if not content_range.startswith(expected_prefix):
                    raise RuntimeError(f"Unexpected resume Content-Range {content_range!r}; partial file preserved.")
            with partial.open("ab" if offset else "wb") as output:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        output.write(chunk)
        actual_size = partial.stat().st_size
        if expected_size and actual_size != expected_size:
            partial.unlink(missing_ok=True)
            raise RuntimeError(f"PBF size mismatch: expected {expected_size}, received {actual_size}")
        partial.replace(destination)
        print(f"Downloaded Geofabrik PBF: {destination.resolve()} ({actual_size} bytes)")
        return actual_size


def extract_geofabrik(bbox, pbf_url, pbf_file):
    try:
        import osmium
    except ImportError as error:
        raise RuntimeError("The osmium package is required for Geofabrik PBF extraction.") from error

    pbf_size = download_pbf(pbf_url, pbf_file)
    west, south, east, north = bbox
    elements_by_id = {}

    class PedestrianWayHandler(osmium.SimpleHandler):
        def __init__(self):
            super().__init__()
            self.invalid_ways = 0

        def way(self, way):
            tags = dict(way.tags)
            if not is_eligible_pedestrian_way(tags):
                return
            coordinates = []
            for node in way.nodes:
                if not node.location.valid():
                    self.invalid_ways += 1
                    return
                lon, lat = node.location.lon, node.location.lat
                if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                    self.invalid_ways += 1
                    return
                coordinates.append([lon, lat])
            if len(coordinates) < 2:
                self.invalid_ways += 1
                return
            line = LineString(coordinates)
            clipped = line.intersection(box(west, south, east, north))
            if clipped.is_empty:
                return
            if clipped.geom_type == "LineString":
                geometry = {"type": "LineString", "coordinates": list(clipped.coords)}
            elif clipped.geom_type == "MultiLineString":
                geometry = {"type": "MultiLineString", "coordinates": [list(part.coords) for part in clipped.geoms]}
            elif clipped.geom_type == "GeometryCollection":
                parts = [part for part in clipped.geoms if part.geom_type == "LineString" and len(part.coords) >= 2]
                if not parts:
                    return
                geometry = ({"type": "LineString", "coordinates": list(parts[0].coords)}
                            if len(parts) == 1 else
                            {"type": "MultiLineString", "coordinates": [list(part.coords) for part in parts]})
            else:
                return
            elements_by_id[way.id] = {"type": "way", "id": way.id, "tags": tags, "geometry": geometry}

    handler = PedestrianWayHandler()
    handler.apply_file(str(pbf_file), locations=True)
    features = [element_to_feature(element) for element in elements_by_id.values()]
    features = [feature for feature in features if feature]
    features.sort(key=lambda feature: feature["id"])
    return features, pbf_size, handler.invalid_ways


def backup_output():
    if not OUTPUT_FILE.exists():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = OUTPUT_FILE.with_name(f"{OUTPUT_FILE.stem}.backup-{stamp}{OUTPUT_FILE.suffix}")
    shutil.copy2(OUTPUT_FILE, backup)
    return backup


def validate_features(features, bbox):
    west, south, east, north = bbox
    required_properties = {"osm_id", "osm_type", "path_id", "osm_tags"}
    osm_ids = []
    missing_required_properties = 0
    invalid_geometries = 0
    highway_counts = {}
    geometry_counts = {}
    invalid_coordinates = 0
    outside_bbox_coordinates = 0
    for feature in features:
        props = feature["properties"]
        if not required_properties.issubset(props):
            missing_required_properties += 1
        try:
            osm_ids.append(int(props["osm_id"]))
        except (KeyError, TypeError, ValueError):
            osm_ids.append(None)
        highway = props.get("highway", "unknown")
        highway_counts[highway] = highway_counts.get(highway, 0) + 1
        geometry = feature["geometry"]
        try:
            if geometry.get("type") not in {"LineString", "MultiLineString"} or not shape(geometry).is_valid:
                invalid_geometries += 1
        except (AttributeError, TypeError, ValueError):
            invalid_geometries += 1
        geometry_counts[geometry["type"]] = geometry_counts.get(geometry["type"], 0) + 1
        lines = (geometry["coordinates"] if geometry["type"] == "MultiLineString"
                 else [geometry["coordinates"]])
        for line in lines:
            for lon, lat in line:
                if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                    invalid_coordinates += 1
                if not (west - 1e-9 <= lon <= east + 1e-9 and south - 1e-9 <= lat <= north + 1e-9):
                    outside_bbox_coordinates += 1
    return {
        "feature_count": len(features),
        "unique_osm_way_ids": len(set(osm_ids)),
        "duplicate_osm_way_ids": len([item for item in osm_ids if item is not None]) - len({item for item in osm_ids if item is not None}),
        "missing_required_property_count": missing_required_properties,
        "invalid_geometry_count": invalid_geometries,
        "invalid_coordinate_count": invalid_coordinates,
        "outside_bbox_coordinate_count": outside_bbox_coordinates,
        "geometry_types": geometry_counts,
        "highway_counts": dict(sorted(highway_counts.items())),
        "bbox": {"west": west, "south": south, "east": east, "north": north},
        "passed": not any((missing_required_properties, invalid_geometries, invalid_coordinates, outside_bbox_coordinates, len([item for item in osm_ids if item is not None]) - len({item for item in osm_ids if item is not None}))),
    }


def main():
    parser = argparse.ArgumentParser(description="Extract Mangalore pedestrian-related OSM ways.")
    parser.add_argument("--bbox", type=parse_bbox, default=DEFAULT_BBOX, help="west,south,east,north")
    parser.add_argument("--tile-size", type=float, default=DEFAULT_TILE_SIZE, help="Tile size in degrees.")
    parser.add_argument("--delay", type=float, default=REQUEST_DELAY_SECONDS, help="Delay between Overpass requests.")
    parser.add_argument("--overpass-url", default=DEFAULT_OVERPASS_URL, help="Overpass API interpreter URL.")
    parser.add_argument("--source", choices=("overpass", "osm_api", "geofabrik", "existing"), default="geofabrik")
    parser.add_argument("--osm-api-url", default=DEFAULT_OSM_API_URL, help="Official OSM map API URL for small fallback tiles.")
    parser.add_argument("--pbf-url", default=DEFAULT_GEOFABRIK_URL, help="Geofabrik PBF URL.")
    parser.add_argument("--pbf-file", type=Path, default=DEFAULT_PBF_FILE, help="Local PBF cache path.")
    parser.add_argument("--input-geojson", type=Path, help="Existing GeoJSON to repair when --source existing is used.")
    parser.add_argument("--output-file", type=Path, default=OUTPUT_FILE, help="Output GeoJSON path.")
    parser.add_argument("--report-file", type=Path, help="Optional validation report path.")
    args = parser.parse_args()
    if args.tile_size <= 0:
        raise SystemExit("--tile-size must be greater than zero.")
    if args.delay < 0:
        raise SystemExit("--delay cannot be negative.")

    print(f"Extracting OSM pedestrian ways for bbox: {args.bbox}")
    failures = []
    pbf_size = None
    invalid_input_ways = 0
    tiles = []
    discarded = {}
    if args.source == "geofabrik":
        features, pbf_size, invalid_input_ways = extract_geofabrik(args.bbox, args.pbf_url, args.pbf_file)
    elif args.source == "existing":
        if not args.input_geojson:
            raise SystemExit("--input-geojson is required when --source existing is used.")
        features, discarded = repair_existing_geojson(args.input_geojson, args.bbox)
    else:
        tiles = list(bbox_tiles(args.bbox, args.tile_size))
        print(f"Tiles to process: {len(tiles)}")
        elements_by_id = {}
        with requests.Session() as session:
            for index, tile in enumerate(tiles, start=1):
                try:
                    elements = fetch_osm_api_tile(tile, session, args.osm_api_url) if args.source == "osm_api" else fetch_tile(tile, session, args.overpass_url)
                    for element in elements:
                        if element.get("type") == "way":
                            elements_by_id[element["id"]] = element
                    print(f"Tile {index}/{len(tiles)}: {len(elements)} elements, {len(elements_by_id)} unique ways")
                except (requests.RequestException, ValueError) as error:
                    failures.append({"tile": tile, "error": str(error)})
                    print(f"Tile {index}/{len(tiles)} failed: {error}")
                if index < len(tiles):
                    time.sleep(args.delay)
        features = [element_to_feature(element) for element in elements_by_id.values()]
        features = [feature for feature in features if feature]
        features.sort(key=lambda feature: feature["id"])

    validation = validate_features(features, args.bbox)
    if not validation["passed"]:
        raise SystemExit(f"Validation failed; refusing to write output: {json.dumps(validation, sort_keys=True)}")
    backup = backup_output() if args.output_file.resolve() == OUTPUT_FILE.resolve() else None
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output = {
        "type": "FeatureCollection",
        "features": features,
        "metadata": {
            "source": "openstreetmap",
            "bbox": list(args.bbox),
            "extractor": args.source,
            "pbf_url": args.pbf_url if args.source == "geofabrik" else None,
            "osm_api_url": args.osm_api_url if args.source == "osm_api" else None,
            "coverage_complete": tuple(args.bbox) == DEFAULT_BBOX,
            "pbf_size_bytes": pbf_size,
            "tile_size_degrees": args.tile_size,
            "tiles_processed": len(tiles),
            "tiles_failed": len(failures),
            "failed_tiles": failures,
            "unique_osm_ways": len(features),
            "validation": validation,
            "invalid_input_ways_skipped": invalid_input_ways,
            "repaired_from": str(args.input_geojson.resolve()) if args.source == "existing" else None,
            "discarded_during_repair": discarded,
        },
    }
    args.output_file.parent.mkdir(parents=True, exist_ok=True)
    args.output_file.write_text(json.dumps(output, indent=2), encoding="utf-8")
    report_file = args.report_file or (OUTPUT_DIR / "osm_coverage_report.json")
    report_file.parent.mkdir(parents=True, exist_ok=True)
    report_file.write_text(json.dumps({**validation, "source": args.source, "pbf_url": args.pbf_url if args.source == "geofabrik" else None, "pbf_size_bytes": pbf_size, "invalid_input_ways_skipped": invalid_input_ways, "tiles_processed": len(tiles), "tiles_failed": len(failures), "discarded_during_repair": discarded}, indent=2), encoding="utf-8")
    print(f"Unique pedestrian ways: {len(features)}")
    print(f"Tiles failed: {len(failures)}")
    print(f"GeoJSON saved to: {args.output_file.resolve()}")
    print(f"Validation report saved to: {report_file.resolve()}")
    if backup:
        print(f"Previous GeoJSON backed up to: {backup.resolve()}")


if __name__ == "__main__":
    main()
