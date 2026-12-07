// @vitest-environment jsdom
/**
 * AUD-040: the SSO flow sent no `state` and no PKCE, and the callback page
 * redeemed any `code` in its URL, so a crafted link signed the victim into
 * someone else's account.
 */
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { buildOidcAuthorizeUrl, pkceChallenge, takeOidcVerifier } from '../oidcFlow';
import { OidcCallback } from '../OidcCallback';

const CONFIG = { issuer_url: 'https://sso.example/realms/pm', client_id: 'pmpm', scopes: 'openid email' };

describe('the browser half of the OIDC flow', () => {
  beforeEach(() => sessionStorage.clear());

  it('sends a state and an S256 challenge of the verifier it keeps', async () => {
    const url = new URL(await buildOidcAuthorizeUrl(CONFIG, 'https://app.example'));
    const state = url.searchParams.get('state');
    expect(state).toBeTruthy();
    expect(url.searchParams.get('code_challenge_method')).toBe('S256');
    expect(url.searchParams.get('redirect_uri')).toBe('https://app.example/auth/oidc/callback');

    const verifier = takeOidcVerifier(state);
    expect(verifier).toMatch(/^[A-Za-z0-9_-]{43,128}$/);
    expect(url.searchParams.get('code_challenge')).toBe(await pkceChallenge(verifier as string));
  });

  it('gives the verifier back only for the state it sent, and only once', async () => {
    const url = new URL(await buildOidcAuthorizeUrl(CONFIG, 'https://app.example'));
    expect(takeOidcVerifier('someone-elses-state')).toBeNull();
    // A wrong state used the attempt up.
    expect(takeOidcVerifier(url.searchParams.get('state'))).toBeNull();
  });
});

describe('the callback page', () => {
  const fetchSpy = vi.fn();
  beforeEach(() => {
    sessionStorage.clear();
    fetchSpy.mockReset();
    vi.stubGlobal('fetch', fetchSpy);
  });
  afterEach(() => vi.unstubAllGlobals());

  it('refuses a code this tab did not ask for', async () => {
    render(
      <MemoryRouter initialEntries={['/auth/oidc/callback?code=attacker-code&state=forged']}>
        <OidcCallback />
      </MemoryRouter>,
    );
    expect(await screen.findByText(/not started from this browser tab/)).toBeTruthy();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('redeems its own code with the verifier', async () => {
    fetchSpy.mockResolvedValue(new Response(JSON.stringify({ detail: 'stop here' }), { status: 400 }));
    const url = new URL(await buildOidcAuthorizeUrl(CONFIG, window.location.origin));
    const state = url.searchParams.get('state') as string;
    render(
      <MemoryRouter initialEntries={[`/auth/oidc/callback?code=my-code&state=${state}`]}>
        <OidcCallback />
      </MemoryRouter>,
    );
    await screen.findByText('stop here');
    const init = fetchSpy.mock.calls[0]?.[1] as RequestInit | undefined;
    const body = JSON.parse(String(init?.body));
    expect(body.code).toBe('my-code');
    expect(body.code_verifier).toMatch(/^[A-Za-z0-9_-]{43,128}$/);
  });
});
