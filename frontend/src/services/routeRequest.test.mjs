import assert from "node:assert/strict";
import test from "node:test";
import { normalizeRouteRequest } from "./routeRequest.js";

const points = {
  start: { latitude: 12.9, longitude: 74.81 },
  destination: { latitude: 12.91, longitude: 74.82 },
};

test("normalizes a valid request and preserves mobility profile", () => {
  assert.deepEqual(normalizeRouteRequest({ ...points, details: "  Add this connection ", profile: "wheelchair" }), {
    details: "Add this connection",
    ...points,
    profile: "wheelchair",
  });
});

test("rejects missing points and malformed points clearly", () => {
  assert.throws(() => normalizeRouteRequest({ details: "Need route" }), /start and destination/);
  assert.throws(() => normalizeRouteRequest({ ...points, start: { latitude: 91, longitude: 74.81 }, details: "Need route" }), /inside the Mangalore/);
});

test("rejects empty details and invalid profiles", () => {
  assert.throws(() => normalizeRouteRequest({ ...points, details: "   " }), /Explain why/);
  assert.throws(() => normalizeRouteRequest({ ...points, details: "Need route", profile: "unknown" }), /valid mobility profile/);
});
