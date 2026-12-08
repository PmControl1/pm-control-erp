/**
 * AUD-086: the staff geometry URL carried the access token as `?token=`, and
 * the server accepted it there, so the JWT ended up wherever URLs are kept
 * (proxy and access logs, error reports). The URL now carries nothing secret
 * and the token goes as a header, to the staff endpoint only.
 */
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { useAuthStore } from '@/stores/useAuthStore';
import { geometryRequestHeaders, isStaffGeometryUrl, staffGeometryUrl } from './geometryAuth';

const TOKEN = 'synthetic.access.token';

describe('geometry authentication', () => {
  beforeEach(() => {
    useAuthStore.setState({ accessToken: TOKEN });
  });
  afterEach(() => {
    useAuthStore.setState({ accessToken: null });
  });

  it('builds a staff geometry URL with no token in it', () => {
    const url = staffGeometryUrl('11111111-1111-4111-8111-111111111111', '2026-12-07T10:00:00Z');
    expect(url).not.toContain(TOKEN);
    expect(new URL(url, window.location.origin).searchParams.has('token')).toBe(false);
    expect(url).toContain('_t=2026-12-07T10%3A00%3A00Z');
  });

  it('sends the access token as a header to the staff endpoint', () => {
    const url = staffGeometryUrl('11111111-1111-4111-8111-111111111111', 'v1');
    expect(geometryRequestHeaders(url)).toEqual({ Authorization: `Bearer ${TOKEN}` });
    expect(isStaffGeometryUrl('/api/v1/bim-hub/models/abc/geometry/')).toBe(true);
  });

  it('never sends the staff token to the portal or to another origin', () => {
    expect(geometryRequestHeaders('/api/v1/portal/me/bim-models/abc/geometry?token=portal')).toEqual({});
    expect(geometryRequestHeaders('https://elsewhere.example/api/v1/bim_hub/models/abc/geometry/')).toEqual({});
    expect(geometryRequestHeaders('/api/v1/bim_hub/models/abc/elements/')).toEqual({});
  });

  it('sends nothing when signed out', () => {
    useAuthStore.setState({ accessToken: null });
    expect(geometryRequestHeaders(staffGeometryUrl('abc', 'v1'))).toEqual({});
  });
});
