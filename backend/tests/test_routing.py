from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest

from backend.routing import PedestrianGraph, load_graph, normalize_community_reports


def feature(path_id, coordinates, **properties):
    return {"type": "Feature", "id": path_id, "geometry": {"type": "LineString", "coordinates": coordinates}, "properties": {"path_id": path_id, "verification_status": "unverified", "surface": "unknown", "incline": "unknown", "wheelchair_access": "unknown", **properties}}


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.features = [
            feature("direct", [[0, 0], [0.001, 0]], highway="steps", stairs="yes"),
            feature("safe-a", [[0, 0], [0, 0.001], [0.001, 0.001], [0.001, 0]], highway="footway", wheelchair_access="yes", surface="paved"),
        ]

    def test_wheelchair_prefers_accessible_alternative(self):
        graph = PedestrianGraph(self.features)
        start, goal = graph.nearest_node((0, 0))[0], graph.nearest_node((0.001, 0))[0]
        routes = graph.alternatives(start, goal, "wheelchair", 2)
        self.assertGreaterEqual(len(routes), 2)
        self.assertEqual(routes[0].edges[0].path_id, "safe-a")

    def test_general_does_not_penalize_accessibility_evidence(self):
        evidence = [{"geometry": {"type": "Point", "coordinates": [0.0005, 0]}, "properties": {"verification_status": "verified", "feature_name": "stairs"}}]
        graph = PedestrianGraph([feature("direct", [[0, 0], [0.001, 0]], highway="footway")], evidence)
        start, goal = graph.nearest_node((0, 0))[0], graph.nearest_node((0.001, 0))[0]
        route = graph.shortest_path(start, goal, "general")
        self.assertIsNotNone(route)
        self.assertEqual(route.cost, route.edges[0].duration_s)

    def test_route_validation_requires_complete_edge_chain(self):
        graph = PedestrianGraph([feature("path", [[0, 0], [0.001, 0], [0.002, 0]])])
        start, goal = graph.nearest_node((0, 0))[0], graph.nearest_node((0.002, 0))[0]
        route = graph.shortest_path(start, goal, "general")
        valid, reason = graph.validate_route(route, start, goal)
        self.assertTrue(valid, reason)

    def test_unverified_gemini_evidence_is_warning_not_barrier(self):
        evidence = [{"geometry": {"type": "Point", "coordinates": [0.0005, 0]}, "properties": {"source": "gemini_ai", "feature_name": "stairs", "predicted_value": "present", "verification_status": "needs_review"}}]
        graph = PedestrianGraph([feature("path", [[0, 0], [0.001, 0]], highway="residential")], evidence)
        start, goal = graph.nearest_node((0, 0))[0], graph.nearest_node((0.001, 0))[0]
        route = graph.shortest_path(start, goal, "wheelchair")
        payload = graph.serialize_route(route, (0, 0), (0.001, 0), "wheelchair", [])
        self.assertIsNotNone(route)
        self.assertTrue(any("needs verification" in warning for warning in payload["warnings"]))

    def test_multilinestring_paths_are_loaded(self):
        graph = PedestrianGraph([
            {"type": "Feature", "id": "multi", "geometry": {"type": "MultiLineString", "coordinates": [
                [[0, 0], [0.001, 0]],
                [[0.002, 0], [0.003, 0]],
            ]}, "properties": {"path_id": "multi", "highway": "footway", "osm_tags": {"highway": "footway"}}},
        ])
        self.assertGreaterEqual(len(graph.coordinates), 4)
        self.assertGreaterEqual(sum(len(edges) for edges in graph.adjacency.values()), 4)

    def test_verified_wheelchair_barrier_is_avoided(self):
        blocked = feature("blocked", [[0, 0], [0.001, 0]], highway="steps", stairs="yes", verification_status="verified")
        graph = PedestrianGraph([blocked])
        start, goal = graph.nearest_node((0, 0))[0], graph.nearest_node((0.001, 0))[0]
        self.assertIsNone(graph.shortest_path(start, goal, "wheelchair"))

    def test_community_trust_policy_status_and_expiry(self):
        now = datetime.now(timezone.utc)
        reports = normalize_community_reports([
            {"id": "approved", "status": "approved", "type": "construction", "severity": "low", "latitude": 12.9, "longitude": 74.81},
            {"id": "published", "status": "published", "type": "construction", "severity": "medium", "latitude": 12.9, "longitude": 74.81},
            {"id": "verified", "status": "verified", "type": "blocked", "severity": "high", "latitude": 12.9, "longitude": 74.81},
            {"id": "pending", "status": "pending", "type": "blocked", "severity": "high", "latitude": 12.9, "longitude": 74.81},
            {"id": "rejected", "status": "rejected", "type": "blocked", "severity": "high", "latitude": 12.9, "longitude": 74.81},
            {"id": "legacy-expiry", "status": "published", "type": "blocked", "severity": "high", "latitude": 12.9, "longitude": 74.81, "expiresAt": (now - timedelta(days=1)).isoformat()},
            {"id": "resolved", "status": "resolved", "type": "blocked", "severity": "high", "latitude": 12.9, "longitude": 74.81},
        ], now=now)
        self.assertEqual({report["id"] for report in reports}, {"approved", "published", "verified", "legacy-expiry"})

    def test_duplicate_and_far_reports_do_not_duplicate_penalties(self):
        graph = PedestrianGraph([feature("path", [[0, 0], [0.001, 0]], highway="footway")])
        start, goal = graph.nearest_node((0, 0))[0], graph.nearest_node((0.001, 0))[0]
        reports = normalize_community_reports([
            {"id": "same", "status": "published", "type": "surface_hazard", "severity": "medium", "latitude": 0, "longitude": 0.0005},
            {"id": "same", "status": "published", "type": "surface_hazard", "severity": "medium", "latitude": 0, "longitude": 0.0005},
            {"id": "far", "status": "verified", "type": "blocked", "severity": "high", "latitude": 1, "longitude": 1},
        ])
        route = graph.shortest_path(start, goal, "general", community_reports=reports)
        payload = graph.serialize_route(route, (0, 0), (0.001, 0), "general", [], reports)
        self.assertEqual([report["id"] for report in payload["communityReports"]], ["same"])
        self.assertEqual(sum("Community report" in warning for warning in payload["warnings"]), 1)

    def test_severity_and_profile_change_community_route_cost(self):
        graph = PedestrianGraph(self.features)
        start, goal = graph.nearest_node((0, 0))[0], graph.nearest_node((0.001, 0))[0]
        low = normalize_community_reports([{"id": "r", "status": "published", "type": "construction", "severity": "low", "latitude": 0, "longitude": 0.0005}])
        high = normalize_community_reports([{"id": "r", "status": "verified", "type": "blocked", "severity": "high", "latitude": 0, "longitude": 0.0005}])
        general_low = graph.shortest_path(start, goal, "general", community_reports=low)
        wheelchair_high = graph.shortest_path(start, goal, "wheelchair", community_reports=high)
        base = graph.shortest_path(start, goal, "general")
        self.assertGreater(general_low.cost, base.cost)
        self.assertIsNotNone(wheelchair_high)
        self.assertNotEqual(wheelchair_high.edges[0].path_id, "direct")

    def test_empty_or_unavailable_community_data_preserves_routing(self):
        graph = PedestrianGraph([feature("path", [[0, 0], [0.001, 0]], highway="footway")])
        start, goal = graph.nearest_node((0, 0))[0], graph.nearest_node((0.001, 0))[0]
        without = graph.shortest_path(start, goal, "general")
        with_empty = graph.shortest_path(start, goal, "general", community_reports=[])
        self.assertEqual(without.cost, with_empty.cost)

    def test_real_mangalore_steps_edge_has_profile_specific_costs(self):
        root = Path(__file__).resolve().parents[2]
        graph = load_graph(
            root / "data-pipeline/output/pedestrian_paths.geojson",
            root / "data-pipeline/output/mangalore_mapillary_accessibility.geojson",
        )
        edge = next(edge for edges in graph.adjacency.values() for edge in edges if edge.path_id == "osm_way_1459470346")
        general = graph._edge_cost(edge, "general")[0]
        wheelchair = graph._edge_cost(edge, "wheelchair")[0]
        walking = graph._edge_cost(edge, "walking_difficulty")[0]
        self.assertGreater(wheelchair, general)
        self.assertGreater(walking, general)
        self.assertEqual(edge.properties.get("highway"), "steps")


if __name__ == "__main__":
    unittest.main()
