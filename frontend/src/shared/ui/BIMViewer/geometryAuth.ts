/**
 * The Authorization header for the staff geometry endpoint.
 *
 * The 3D viewer used to put the access token into the geometry URL as
 * `?token=` (AUD-086), on the grounds that Three.js loaders cannot set
 * headers. The viewer fetches the bytes with `fetch()` and the other loaders
 * take `setRequestHeader`, so a JWT in a URL - where proxies, access logs and
 * error reports keep it - was never needed. The server no longer reads it.
 *
 * Only same-origin `/api/v1/bim_hub/models/{id}/geometry/` URLs (and the
 * kebab-case spelling) get the header. The client portal's geometry URL
 * carries its own portal session and must not be sent a staff token.
 */
import { useAuthStore } from '@/stores/useAuthStore';

const STAFF_GEOMETRY_PATH = /^\/api\/v1\/bim[_-]hub\/models\/[^/]+\/geometry\/?$/;

export function isStaffGeometryUrl(url: string): boolean {
  let parsed: URL;
  try {
    parsed = new URL(url, window.location.origin);
  } catch {
    return false;
  }
  return parsed.origin === window.location.origin && STAFF_GEOMETRY_PATH.test(parsed.pathname);
}

export function geometryRequestHeaders(url: string): Record<string, string> {
  if (!isStaffGeometryUrl(url)) return {};
  const token = useAuthStore.getState().accessToken;
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/** The staff geometry URL for a model, with nothing secret in it. */
export function staffGeometryUrl(modelId: string, cacheKey: string): string {
  const base = `/api/v1/bim_hub/models/${encodeURIComponent(modelId)}/geometry/`;
  return `${base}?${new URLSearchParams({ _t: cacheKey }).toString()}`;
}
