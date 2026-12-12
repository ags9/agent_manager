import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { Auth } from '../core/auth';

/** Where the company sign-in sends the person back to, with a one-time code. */
@Component({
  selector: 'st-callback', imports: [RouterLink], changeDetection: ChangeDetectionStrategy.OnPush,
  template: `<div class="wrap"><div class="card pad box" data-testid="callback">@if (error()) { <h3>Sign-in did not complete</h3><p class="muted" style="margin: 8px 0 16px" data-testid="callback-error">{{ error() }}</p><a class="btn" routerLink="/login">Back to sign in</a> } @else { <p class="muted">Signing you in…</p> }</div></div>`,
  styles: [`.wrap { min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 24px; } .box { width: 420px; }`],
})
export class Callback {
  private readonly auth = inject(Auth); private readonly router = inject(Router); private readonly route = inject(ActivatedRoute);
  readonly error = signal<string | null>(null);
  constructor() { void this.finish(); }
  private async finish() {
    const q = this.route.snapshot.queryParamMap;
    if (q.get('error')) { this.error.set(q.get('error_description') || q.get('error')); return; }
    try { void this.router.navigateByUrl(await this.auth.finishOidc(q.get('code') || '', q.get('state') || '')); }
    catch (e) { this.error.set(e instanceof Error ? e.message : 'The sign-in could not be completed.'); }
  }
}
