import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { LucideAngularModule } from 'lucide-angular';
import { Api } from '../core/api';
import { Auth } from '../core/auth';

/** Sign in — or, on a fresh instance, set up its one organization. */
@Component({
  selector: 'st-login',
  imports: [FormsModule, LucideAngularModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="wrap">
      <form class="card box" (ngSubmit)="submit()" data-testid="login-form">
        <div class="brand"><span class="mark"><lucide-icon name="shield-check" [size]="20" /></span><span class="word">Agent Manager</span></div>
        <p class="lead" style="margin: 6px 0 22px">{{ setup() ? 'Set up this instance. You become its first admin.' : 'Agents do the work. People decide. Everything is on the record.' }}</p>
        <div class="stack">
          @if (setup()) {
            <div class="field"><label class="label" for="l-org">Organization</label><input id="l-org" class="input" name="org" [(ngModel)]="organization" required data-testid="setup-org" /></div>
            <div class="field"><label class="label" for="l-name">Your name</label><input id="l-name" class="input" name="name" [(ngModel)]="name" required data-testid="setup-name" /></div>
          }
          <div class="field"><label class="label" for="l-email">Email</label><input id="l-email" class="input" type="email" name="email" [(ngModel)]="email" required autocomplete="username" data-testid="login-email" /></div>
          <div class="field"><label class="label" for="l-pw">Password</label><input id="l-pw" class="input" type="password" name="password" [(ngModel)]="password" required [autocomplete]="setup() ? 'new-password' : 'current-password'" data-testid="login-password" />@if (setup()) { <span class="hint">At least 8 characters.</span> }</div>
          @if (error()) { <p class="err" data-testid="login-error">{{ error() }}</p> }
          <button class="btn primary" type="submit" [disabled]="busy()" data-testid="login-submit">{{ busy() ? 'One moment…' : setup() ? 'Set up and sign in' : 'Sign in' }}</button>
        </div>
      </form>
    </div>`,
  styles: [`
    .wrap { min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 24px; } .box { width: 400px; padding: 32px; }
    .brand { display: flex; align-items: center; gap: 12px; } .mark { width: 34px; height: 34px; background: var(--accent-syntropy); color: #000; display: inline-flex; align-items: center; justify-content: center; } .word { font-family: var(--font-display); font-size: 22px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; }
    .err { color: var(--red); font-size: 13px; }
  `],
})
export class Login {
  private readonly api = inject(Api); private readonly auth = inject(Auth); private readonly router = inject(Router); private readonly route = inject(ActivatedRoute);
  readonly setup = signal(false); readonly busy = signal(false); readonly error = signal<string | null>(null);
  organization = ''; name = ''; email = ''; password = '';
  constructor() { void this.api.get<{ needs_setup: boolean }>('/api/setup').then((r) => this.setup.set(r.needs_setup)).catch(() => undefined); }
  async submit() {
    this.busy.set(true); this.error.set(null);
    try {
      if (this.setup()) await this.auth.register({ organization: this.organization, name: this.name, email: this.email, password: this.password });
      else await this.auth.login(this.email, this.password);
      void this.router.navigateByUrl(this.route.snapshot.queryParamMap.get('next') || '/');
    } catch (e) { this.error.set(Api.say(e, 'That did not work. Check the server is running.')); }
    finally { this.busy.set(false); }
  }
}
