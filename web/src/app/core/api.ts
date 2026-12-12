/** The one way to the platform's doors. Every refusal carries a code and a message in words; `say` returns the words. */
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';

type Params = Record<string, string | number | boolean | undefined | null>;

@Injectable({ providedIn: 'root' })
export class Api {
  private readonly http = inject(HttpClient);
  private clean(params?: Params) { const out: Record<string, string> = {}; for (const [k, v] of Object.entries(params ?? {})) if (v !== undefined && v !== null && v !== '') out[k] = String(v); return out; }
  get<T>(url: string, params?: Params) { return firstValueFrom(this.http.get<T>(url, { params: this.clean(params) })); }
  post<T>(url: string, body: unknown = {}) { return firstValueFrom(this.http.post<T>(url, body)); }
  put<T>(url: string, body: unknown = {}) { return firstValueFrom(this.http.put<T>(url, body)); }
  patch<T>(url: string, body: unknown = {}) { return firstValueFrom(this.http.patch<T>(url, body)); }
  delete<T>(url: string) { return firstValueFrom(this.http.delete<T>(url)); }
  static say(e: unknown, fallback: string): string { const body = (e as HttpErrorResponse)?.error as { message?: string } | undefined; return body?.message || fallback; }
  static code(e: unknown): string | null { return ((e as HttpErrorResponse)?.error as { code?: string } | undefined)?.code ?? null; }
  static context<T = Record<string, unknown>>(e: unknown): T | null { return (((e as HttpErrorResponse)?.error as { context?: T } | undefined)?.context) ?? null; }
}
