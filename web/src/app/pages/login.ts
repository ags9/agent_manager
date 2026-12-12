import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { LucideAngularModule } from 'lucide-angular';
import { Api } from '../core/api';
import { Auth, SignIn } from '../core/auth';

/** Sign in: with the company account where one is configured; with an email and password in development. */
@Component({
  selector: 'st-login',
  imports: [FormsModule, LucideAngularModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="wrap">
      <form class="card box" (ngSubmit)="submit()" data-testid="login-form">
        <div class="brand"><span class="mark"><lucide-icon name="shield-check" [size]="20" /></span><span class="word">Agent Manager</span></div>
        <p class="lead" style="margin: 6px 0 22px">Agents do the work. People decide. Everything is on the record.</p>
        <div class="stack">
          @if (how()?.oidc; as o) {
            <button class="btn primary" type="button" [disabled]="busy()" (click)="company()" data-testid="login-company"><lucide-icon name="log-in" [size]="14" /> Sign in with your company account</button>
            @if (how()?.local) { <div class="or"><span>or, for development</span></div> }
          }
          @if (how()?.local) {
            @if (creating()) { <div class="field"><label class="label" for="l-name">Your name</label><input id="l-name" class="input" name="name" [(ngModel)]="name" required data-testid="login-name" /></div> }
            <div class="field"><label class="label" for="l-email">Email</label><input id="l-email" class="input" type="email" name="email" [(ngModel)]="email" required autocomplete="username" data-testid="login-email" /></div>
            <div class="field"><label class="label" for="l-pw">Password</label><input id="l-pw" class="input" type="password" name="password" [(ngModel)]="password" required [autocomplete]="creating() ? 'new-password' : 'current-password'" data-testid="login-password" />@if (creating()) { <span class="hint">At least 8 characters.</span> }</div>
            <button class="btn" [class.primary]="!how()?.oidc" type="submit" [disabled]="busy()" data-testid="login-submit">{{ busy() ? 'One moment…' : creating() ? 'Create account' : 'Sign in' }}</button>
            <button class="btn quiet sm" type="button" (click)="creating.set(!creating()); error.set(null)" data-testid="login-toggle">{{ creating() ? 'I already have an account' : 'Create an account' }}</button>
          }
          @if (error()) { <p class="err" data-testid="login-error">{{ error() }}</p> }
        </div>
      </form>
    </div>`,
  styles: [`
    .wrap { min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 24px; } .box { width: 400px; padding: 32px; }
    .brand { display: flex; align-items: center; gap: 12px; } .mark { width: 34px; height: 34px; background: var(--accent-syntropy); color: #000; display: inline-flex; align-items: center; justify-content: center; } .word { font-family: var(--font-display); font-size: 22px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; }
    .err { color: var(--red); font-size: 13px; } .or { display: flex; align-items: center; gap: 10px; font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.06em; text-transform: uppercase; color: var(--text-dim); } .or::before, .or::after { content: ''; flex: 1; height: 1px; background: var(--border-default); }
  `],
})
export class Login {
  private readonly api = inject(Api); private readonly auth = inject(Auth); private readonly router = inject(Router); private readonly route = inject(ActivatedRoute);
  readonly how = signal<SignIn | null>(null); readonly creating = signal(false); readonly busy = signal(false); readonly error = signal<string | null>(null);
  name = ''; email = ''; password = '';
  constructor() { void this.api.get<{ auth: SignIn }>('/api/setup').then((r) => this.how.set(r.auth)).catch(() => this.error.set('The server is not answering. Check that it is running.')); }
  private next() { return this.route.snapshot.queryParamMap.get('next') || '/'; }
  async company() {
    const o = this.how()?.oidc; if (!o) return;
    this.busy.set(true); this.error.set(null);
    try { await this.auth.beginOidc(o, this.next()); } catch { this.error.set('The company sign-in could not be reached.'); this.busy.set(false); }
  }
  async submit() {
    this.busy.set(true); this.error.set(null);
    try {
      if (this.creating()) await this.auth.register({ name: this.name, email: this.email, password: this.password });
      else await this.auth.login(this.email, this.password);
      void this.router.navigateByUrl(this.next());
    } catch (e) { this.error.set(Api.say(e, 'That did not work. Check the server is running.')); }
    finally { this.busy.set(false); }
  }
}
