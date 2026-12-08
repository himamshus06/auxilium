const MANGALORE_BBOX = { west: 74.78, south: 12.80, east: 75.05, north: 13.00 };
const ROUTE_PROFILES = new Set(["general", "wheelchair", "walking_difficulty"]);

function pointInMangalore(point) {
  const latitude = Number(point?.latitude);
  const longitude = Number(point?.longitude);
  return Number.isFinite(latitude) && Number.isFinite(longitude)
    && latitude >= MANGALORE_BBOX.south && latitude <= MANGALORE_BBOX.north
    && longitude >= MANGALORE_BBOX.west && longitude <= MANGALORE_BBOX.east;
}

export function normalizeRouteRequest(request) {
  if (!request?.details?.trim()) throw new Error("Explain why this missing route is needed.");
  if (!pointInMangalore(request.start) || !pointInMangalore(request.destination)) {
    throw new Error("Select valid start and destination points inside the Mangalore map area.");
  }
  const profile = request.profile || "general";
  if (!ROUTE_PROFILES.has(profile)) throw new Error("Choose a valid mobility profile.");
  return {
    details: request.details.trim(),
    start: { latitude: Number(request.start.latitude), longitude: Number(request.start.longitude) },
    destination: { latitude: Number(request.destination.latitude), longitude: Number(request.destination.longitude) },
    profile,
  };
}

