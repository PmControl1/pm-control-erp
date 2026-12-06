// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * The browser half of the OIDC authorization-code flow.
 *
 * The SSO button used to send the user to the provider with neither a `state`
 * nor PKCE, and the callback page redeemed whatever `code` was in its URL. A
 * link to `/auth/oidc/callback?code=<the attacker's code>` therefore signed
 * the victim into the attacker's account (login CSRF, AUD-040).
 *
 * Now each attempt gets a random `state` and a PKCE verifier, kept in this
 * tab's sessionStorage. The callback redeems a code only when the `state`
 * that came back is the one this tab sent, and the server requires the
 * verifier, so a code started in another browser can't be redeemed here.
 */

const STATE_KEY = 'oe_oidc_state';
const VERIFIER_KEY = 'oe_oidc_verifier';

export const OIDC_CALLBACK_PATH = '/auth/oidc/callback';

function base64url(bytes: Uint8Array): string {
  let binary = '';
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function randomToken(byteLength = 32): string {
  const bytes = new Uint8Array(byteLength);
  crypto.getRandomValues(bytes);
  return base64url(bytes);
}

/** RFC 7636 S256: BASE64URL(SHA-256(verifier)). */
export async function pkceChallenge(verifier: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
  return base64url(new Uint8Array(digest));
}

export interface OidcClientConfig {
  issuer_url: string;
  client_id: string;
  scopes: string;
}

/** Build the provider's authorization URL and remember this attempt. */
export async function buildOidcAuthorizeUrl(config: OidcClientConfig, origin: string): Promise<string> {
  const state = randomToken();
  const verifier = randomToken(48);
  sessionStorage.setItem(STATE_KEY, state);
  sessionStorage.setItem(VERIFIER_KEY, verifier);
  const params = new URLSearchParams({
    client_id: config.client_id,
    response_type: 'code',
    scope: config.scopes,
    redirect_uri: `${origin}${OIDC_CALLBACK_PATH}`,
    state,
    code_challenge: await pkceChallenge(verifier),
    code_challenge_method: 'S256',
  });
  return `${config.issuer_url}/protocol/openid-connect/auth?${params}`;
}

/**
 * Finish the attempt this tab started: the verifier when `returnedState`
 * matches, otherwise `null`. Either way the attempt is used up.
 */
export function takeOidcVerifier(returnedState: string | null): string | null {
  const state = sessionStorage.getItem(STATE_KEY);
  const verifier = sessionStorage.getItem(VERIFIER_KEY);
  sessionStorage.removeItem(STATE_KEY);
  sessionStorage.removeItem(VERIFIER_KEY);
  if (!state || !verifier || !returnedState || returnedState !== state) return null;
  return verifier;
}
