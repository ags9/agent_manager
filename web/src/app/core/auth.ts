/** Who is signed in. The token lives in this browser; the seam for single sign-on is this one service. */
import { HttpInterceptorFn } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { catchError, throwError } from 'rxjs';
import { Api } from './api';

export interface User { id: string; email: string; name: string; role: 'member' | 'approver' | 'lead' | 'admin'; organization?: string }
const KEY = 'agent_manager.token';
const ORDER = ['member', 'approver', 'lead', 'admin'];

@Injectable({ providedIn: 'root' })
export class Auth {
  private readonly api = inject(Api);
  readonly token = signal<string | null>(this.read());
  readonly user = signal<User | null>(null);
  readonly signedIn = computed(() => !!this.token());
  private read() { try { return localStorage.getItem(KEY); } catch { return null; } }
  private store(t: string | null) { this.token.set(t); try { if (t) localStorage.setItem(KEY, t); else localStorage.removeItem(KEY); } catch { /* the session then lasts as long as the tab */ } }
  atLeast(role: User['role']) { const u = this.user(); return !!u && ORDER.indexOf(u.role) >= ORDER.indexOf(role); }
  async load() { if (!this.token()) return; try { this.user.set(await this.api.get<User>('/api/auth/me')); } catch { this.store(null); this.user.set(null); } }
  async login(email: string, password: string) { const r = await this.api.post<{ token: string; user: User }>('/api/auth/login', { email, password }); this.store(r.token); this.user.set(r.user); }
  async register(body: { organization: string; name: string; email: string; password: string }) { const r = await this.api.post<{ token: string; user: User }>('/api/auth/register', body); this.store(r.token); this.user.set(r.user); }
  logout() { this.store(null); this.user.set(null); }
}

export const authInterceptor: HttpInterceptorFn = (req, next) => {
  const auth = inject(Auth); const router = inject(Router);
  const t = auth.token();
  return next(t ? req.clone({ setHeaders: { Authorization: `Bearer ${t}` } }) : req).pipe(catchError((e) => {
    if (e.status === 401 && !req.url.includes('/api/auth/')) { auth.logout(); void router.navigateByUrl('/login'); }
    return throwError(() => e);
  }));
};

export const signedIn: CanActivateFn = async (_, state) => {
  const auth = inject(Auth); const router = inject(Router);
  if (auth.token() && !auth.user()) await auth.load();
  return auth.user() ? true : router.createUrlTree(['/login'], { queryParams: state.url !== '/' ? { next: state.url } : {} });
};
