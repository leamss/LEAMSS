/**
 * LEAMSS Registered Office & Geofence Utility
 * 
 * Registered Office:
 * Ladhani Education & Migration Services (LEAMSS)
 * Office No. 10, Laxmi Chambers, Londhe Compound, Shivaji Path Cross Rd,
 * Near Goandevi Maidan (Opposite D-Mart Ready / Goandevi Bus Stop),
 * Naupada, Thane West, Maharashtra - 400602
 */

export const LEAMSS_OFFICE = {
  name: "Ladhani Education & Migration Services (Thane HQ)",
  shortName: "LEAMSS Thane HQ",
  address: "Office No. 10, Laxmi Chambers, Londhe Compound, Shivaji Path Cross Rd, Near Goandevi Maidan, Naupada, Thane West, Maharashtra - 400602",
  latitude: 19.189210,
  longitude: 72.975428,
  radiusMeters: 150, // generous envelope for office building, compound, parking & Wi-Fi triangulation
  mapsUrl: "https://www.google.com/maps?q=19.189210,72.975428",
};

/**
 * Calculates Haversine distance in meters between two coordinates.
 */
export function calculateDistanceMeters(lat1, lon1, lat2, lon2) {
  if (lat1 == null || lon1 == null || lat2 == null || lon2 == null) return null;
  const numLat1 = Number(lat1);
  const numLon1 = Number(lon1);
  const numLat2 = Number(lat2);
  const numLon2 = Number(lon2);
  if (isNaN(numLat1) || isNaN(numLon1) || isNaN(numLat2) || isNaN(numLon2)) return null;

  const R = 6371000; // radius of Earth in meters
  const toRad = (deg) => (deg * Math.PI) / 180;
  const dLat = toRad(numLat2 - numLat1);
  const dLon = toRad(numLon2 - numLon1);
  const a =
    Math.sin(dLat / 2) * Math.sin(dLat / 2) +
    Math.cos(toRad(numLat1)) * Math.cos(toRad(numLat2)) * Math.sin(dLon / 2) * Math.sin(dLon / 2);
  const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  return Math.round(R * c);
}

/**
 * Formats distance and determines if employee is inside the office premises.
 */
export function getOfficeDistanceStatus(lat, lng, officeOverride = null) {
  if (lat == null || lng == null) return null;

  const office = {
    name: officeOverride?.name || LEAMSS_OFFICE.name,
    address: officeOverride?.address || LEAMSS_OFFICE.address,
    latitude: officeOverride?.latitude ?? LEAMSS_OFFICE.latitude,
    longitude: officeOverride?.longitude ?? LEAMSS_OFFICE.longitude,
    radiusMeters: officeOverride?.radius_meters ?? officeOverride?.radiusMeters ?? LEAMSS_OFFICE.radiusMeters,
    mapsUrl: officeOverride?.maps_url || officeOverride?.mapsUrl || LEAMSS_OFFICE.mapsUrl,
  };

  const meters = calculateDistanceMeters(lat, lng, office.latitude, office.longitude);
  if (meters == null) return null;

  const isAtOffice = meters <= office.radiusMeters;
  let label = '';
  let badgeType = 'neutral'; // 'office' | 'near' | 'remote'

  if (isAtOffice) {
    badgeType = 'office';
    // Clear and direct: employee is verified in office
    label = 'At Office';
  } else if (meters < 1000) {
    badgeType = 'near';
    label = `${meters}m away from Office`;
  } else {
    badgeType = 'remote';
    const km = (meters / 1000).toFixed(1);
    label = `${km} km away from Office`;
  }

  return {
    meters,
    isAtOffice,
    label,
    badgeType,
    officeName: office.name,
    officeAddress: office.address,
    officeLatitude: office.latitude,
    officeLongitude: office.longitude,
    officeRadiusMeters: office.radiusMeters,
    officeMapsUrl: office.mapsUrl,
  };
}
