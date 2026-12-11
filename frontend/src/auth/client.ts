import { InMemoryWebStorage, UserManager, WebStorageStateStore } from 'oidc-client-ts';

const issuer = import.meta.env.VITE_AUTH_ISSUER as string | undefined;
const clientId = import.meta.env.VITE_AUTH_CLIENT_ID as string | undefined;
const redirectUri = import.meta.env.VITE_AUTH_REDIRECT_URI as string | undefined;
const scope = import.meta.env.VITE_AUTH_SCOPE as string | undefined;
const domain = import.meta.env.VITE_AUTH_DOMAIN as string | undefined;
const logoutUri = import.meta.env.VITE_AUTH_LOGOUT_URI as string | undefined;

export const authConfigured = Boolean(issuer && clientId && redirectUri && scope && domain && logoutUri);
export const authManager = authConfigured ? new UserManager({
  authority: issuer!, client_id: clientId!, redirect_uri: redirectUri!,
  response_type: 'code', scope: scope!, disablePKCE: false,
  automaticSilentRenew: false, loadUserInfo: false,
  // Only transient PKCE state survives redirects. Access tokens stay in memory.
  stateStore: new WebStorageStateStore({ store: window.sessionStorage }),
  userStore: new WebStorageStateStore({ store: new InMemoryWebStorage() }),
}) : null;

let initialization: Promise<void> | undefined;
export function initializeAuth() {
  return initialization ??= (async () => {
    if (!authManager) return;
    const params = new URLSearchParams(window.location.search);
    if (params.has('code') || params.has('error')) {
      try { await authManager.signinRedirectCallback(); }
      finally { window.history.replaceState({}, '', window.location.pathname); }
    }
  })();
}

export async function signOut() {
  await authManager?.removeUser();
  if (domain && clientId && logoutUri) {
    const url = new URL('/logout', domain);
    url.searchParams.set('client_id', clientId);
    url.searchParams.set('logout_uri', logoutUri);
    window.location.assign(url.toString());
  }
}
