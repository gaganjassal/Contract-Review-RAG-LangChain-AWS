/**
 * Sign-in with Cognito (OpenID Connect, authorization code + PKCE).
 *
 * Settings come from /config.json, written next to the built app at deploy time (Terraform
 * outputs -> S3), so the same build works in any environment. No config.json (local dev, the
 * offline e2e test) means sign-in is off and the API is called without a token.
 *
 * The API needs the **ID token** (it carries the email and groups the permission checks use).
 */
import { UserManager, WebStorageStateStore, type User } from "oidc-client-ts";

export interface AuthConfig {
  authority: string; // https://cognito-idp.<region>.amazonaws.com/<pool id>
  clientId: string;
  domain: string; // https://<prefix>.auth.<region>.amazoncognito.com (hosted sign-in / logout)
}

let manager: UserManager | null = null;
let config: AuthConfig | null = null;
let user: User | null = null;

const CALLBACK = "/auth/callback";

async function loadConfig(): Promise<AuthConfig | null> {
  try {
    const r = await fetch("/config.json", { cache: "no-store" });
    if (!r.ok) return null;
    const c = (await r.json()) as Partial<AuthConfig>;
    return c.authority && c.clientId && c.domain ? (c as AuthConfig) : null;
  } catch {
    return null; // missing, or the SPA fallback returned index.html
  }
}

/** Call once before rendering. Resolves when the user is signed in (or sign-in is off);
 *  otherwise it redirects to the Cognito sign-in page and never resolves. */
export async function initAuth(): Promise<void> {
  config = await loadConfig();
  if (!config) return;
  const origin = window.location.origin;
  manager = new UserManager({
    authority: config.authority,
    client_id: config.clientId,
    redirect_uri: origin + CALLBACK,
    post_logout_redirect_uri: origin + "/",
    response_type: "code",
    scope: "openid email profile",
    automaticSilentRenew: true, // uses the refresh token before the ID token expires
    userStore: new WebStorageStateStore({ store: window.sessionStorage }),
  });
  manager.events.addUserLoaded((u) => {
    user = u; // after a silent renew
  });

  if (window.location.pathname === CALLBACK) {
    const u = await manager.signinRedirectCallback();
    user = u;
    const back = typeof u.state === "string" ? u.state : "/";
    window.history.replaceState({}, "", back);
    return;
  }
  user = await manager.getUser();
  if (!user || user.expired) {
    const here = window.location.pathname + window.location.search;
    await manager.signinRedirect({ state: here });
    await new Promise(() => {}); // the browser is navigating away
  }
}

export const authEnabled = () => config !== null;

/** Headers for an API call: the ID token when signed in, nothing when sign-in is off. */
export function authHeaders(): Record<string, string> {
  return user?.id_token ? { Authorization: `Bearer ${user.id_token}` } : {};
}

export async function signOut(): Promise<void> {
  if (!manager || !config) return;
  await manager.removeUser();
  // Cognito's logout endpoint is not in its OIDC discovery document, so call it directly.
  const back = encodeURIComponent(window.location.origin + "/");
  window.location.assign(`${config.domain}/logout?client_id=${config.clientId}&logout_uri=${back}`);
}
