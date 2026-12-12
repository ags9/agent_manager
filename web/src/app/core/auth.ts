/** Who is signed in, and which workspace they are working in.
    Identity is a bearer token: the company's identity provider issues it (authorization code with PKCE, done here by hand),
    or — in development — this app does after an email-and-password sign-in. Authority is never on the person: it is their
    role in the current workspace, which every request names in the X-Workspace header. */
import { HttpInterceptorFn } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { catchError, throwError } from 'rxjs';
import { Api } from './api';

export type Role = 'member' | 'approver' | 'lead' | 'admin' | 'owner';
export interface MyWorkspace { id: string; name: string; description: string; role: Role; archived: boolean }
export interface User { id: string; email: string; name: string; workspaces: MyWorkspace[] }
export interface SignIn { local: boolean; oidc: { issuer: string; client_id: string; scopes: string } | null }
const KEY = 'agent_manager.token', WS = 'agent_manager.workspace', PKCE = 'agent_manager.pkce';
const ORDER: Role[] = ['member', 'approver', 'lead', 'admin', 'owner'];

function b64url(bytes: Uint8Array) { let s = ''; for (const b of bytes) s += String.fromCharCode(b); return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, ''); }
function random(n = 32) { const a = new Uint8Array(n); crypto.getRandomValues(a); return b64url(a); }

@Injectable({ providedIn: 'root' })
export class Auth {
  private readonly api = inject(Api);
  readonly token = signal<string | null>(this.read(KEY));
  readonly user = signal<User | null>(null);
  readonly wsId = signal<string | null>(this.read(WS));
  readonly workspace = computed<MyWorkspace | null>(() => this.user()?.workspaces.find((w) => w.id === this.wsId()) ?? null);
  readonly role = computed<Role | null>(() => this.workspace()?.role ?? null);
  private read(k: string) { try { return localStorage.getItem(k); } catch { return null; } }
  private keep(k: string, v: string | null) { try { if (v) localStorage.setItem(k, v); else localStorage.removeItem(k); } catch { /* then it lasts as long as the tab */ } }
  private take(u: User) {
    this.user.set(u);
    // a remembered workspace the person no longer belongs to is forgotten; with none remembered, the first open one is taken
    if (!u.workspaces.some((w) => w.id === this.wsId())) { const first = u.workspaces.find((w) => !w.archived) ?? null; this.wsId.set(first?.id ?? null); this.keep(WS, first?.id ?? null); }
  }
  /** What the person may do in the current workspace. An archived workspace is read-only, whatever the role. */
  atLeast(role: Role) { const w = this.workspace(); return !!w && !w.archived && ORDER.indexOf(w.role) >= ORDER.indexOf(role); }
  async load() { if (!this.token()) return; try { this.take(await this.api.get<User>('/api/auth/me')); } catch { this.logout(); } }
  /** Switch workspace. Every page holds data of the old one, so the app starts again at the given address. */
  choose(id: string, url = '/') { this.wsId.set(id); this.keep(WS, id); location.assign(url); }
  private signedInAs(r: { token: string; user: User }) { this.token.set(r.token); this.keep(KEY, r.token); this.take(r.user); }
  async login(email: string, password: string) { this.signedInAs(await this.api.post('/api/auth/login', { email, password })); }
  async register(body: { name: string; email: string; password: string }) { this.signedInAs(await this.api.post('/api/auth/register', body)); }
  logout() { this.token.set(null); this.keep(KEY, null); this.user.set(null); }

  // ── the company sign-in ──
  async beginOidc(cfg: NonNullable<SignIn['oidc']>, next: string) {
    const d = await (await fetch(cfg.issuer.replace(/\/$/, '') + '/.well-known/openid-configuration')).json() as { authorization_endpoint: string; token_endpoint: string };
    const verifier = random(48), state = random(16);
    const challenge = b64url(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier))));
    sessionStorage.setItem(PKCE, JSON.stringify({ verifier, state, next, token_endpoint: d.token_endpoint, client_id: cfg.client_id }));
    const q = new URLSearchParams({ response_type: 'code', client_id: cfg.client_id, redirect_uri: location.origin + '/login/callback', scope: cfg.scopes, state, code_challenge: challenge, code_challenge_method: 'S256' });
    location.assign(d.authorization_endpoint + '?' + q.toString());
  }
  /** Back from the provider with a code: exchange it for the token, then find out who that is here. Returns where to go next. */
  async finishOidc(code: string, state: string): Promise<string> {
    const saved = JSON.parse(sessionStorage.getItem(PKCE) || 'null') as { verifier: string; state: string; next: string; token_endpoint: string; client_id: string } | null;
    sessionStorage.removeItem(PKCE);
    if (!saved || saved.state !== state) throw new Error('This sign-in did not start in this browser tab. Start again.');
    const r = await fetch(saved.token_endpoint, { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams({ grant_type: 'authorization_code', code, redirect_uri: location.origin + '/login/callback', client_id: saved.client_id, code_verifier: saved.verifier }) });
    const t = await r.json() as { access_token?: string; error_description?: string };
    if (!r.ok || !t.access_token) throw new Error(t.error_description || 'The sign-in service did not issue a token.');
    this.token.set(t.access_token); this.keep(KEY, t.access_token);
    await this.load();
    if (!this.user()) throw new Error('The token was not accepted here. Ask whoever runs this instance to check the issuer and audience.');
    return saved.next || '/';
  }
}

export const authInterceptor: HttpInterceptorFn = (req, next) => {
  const auth = inject(Auth); const router = inject(Router);
  const headers: Record<string, string> = {};
  if (auth.token()) headers['Authorization'] = `Bearer ${auth.token()}`;
  if (auth.wsId()) headers['X-Workspace'] = auth.wsId()!;
  return next(req.clone({ setHeaders: headers })).pipe(catchError((e) => {
    if (e.status === 401 && !req.url.includes('/api/auth/')) { auth.logout(); void router.navigateByUrl('/login'); }
    return throwError(() => e);
  }));
};

export const signedIn: CanActivateFn = async (_, state) => {
  const auth = inject(Auth); const router = inject(Router);
  if (auth.token() && !auth.user()) await auth.load();
  return auth.user() ? true : router.createUrlTree(['/login'], { queryParams: state.url !== '/' ? { next: state.url } : {} });
};

/** Everything except the list of workspaces happens inside one. */
export const inWorkspace: CanActivateFn = () => inject(Auth).workspace() ? true : inject(Router).createUrlTree(['/workspaces']);
