import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { LucideAngularModule } from 'lucide-angular';
import { Api } from '../core/api';
import { Auth } from '../core/auth';
import { Toasts } from '../core/toast';
import { Connection, Person } from '../core/types';

const ROLES = ['member', 'approver', 'lead', 'admin'];
const ROLE_SAYS: Record<string, string> = { member: 'starts runs, reads everything', approver: 'decides approver gates', lead: 'builds workflows, sets agents’ terms', admin: 'grants autonomy, manages people' };

/** Model connections and people. A key is stored and used; it is never shown again. */
@Component({
  selector: 'st-settings', imports: [FormsModule, LucideAngularModule], changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="page" data-testid="page-settings">
      <div class="page-head"><div class="grow"><div class="eyebrow">Settings</div><h1>{{ auth.user()?.organization || 'This instance' }}</h1></div></div>

      <div class="row"><div class="section-title grow" style="margin-top: 0">Model connections</div>@if (auth.atLeast('lead')) { <button type="button" class="btn sm" (click)="newConn()" data-testid="conn-new"><lucide-icon name="plus" [size]="13" /> Add</button> }</div>
      <p class="muted small" style="margin-bottom: 10px">Agents run on whichever connection they are given. The stub needs no key and answers with labeled sample text, so workflows can be built and rehearsed before any model is chosen.</p>
      <div class="card"><table class="table"><thead><tr><th>Name</th><th>Provider</th><th>Model</th><th>Key</th><th class="num">USD per 1k in / out</th><th></th></tr></thead><tbody>
        @for (c of conns(); track c.id) { <tr><td><strong>{{ c.name }}</strong></td><td><span class="chip mono">{{ c.provider }}</span></td><td class="mono">{{ c.model || '—' }}</td><td>@if (c.provider === 'stub') { <span class="muted small">not needed</span> } @else if (c.key_set) { <span class="chip green"><lucide-icon name="key-round" [size]="11" /> stored</span> } @else { <span class="chip amber">missing</span> }</td><td class="num">{{ c.usd_per_1k_input }} / {{ c.usd_per_1k_output }}</td><td style="text-align: right">@if (auth.atLeast('lead')) { <button type="button" class="btn quiet sm" (click)="editConn(c)">Edit</button> }</td></tr> }
        @empty { <tr><td colspan="6" class="muted">None yet. A template adds the stub.</td></tr> }
      </tbody></table></div>
      @if (cf(); as c) {
        <form class="card pad form" (ngSubmit)="saveConn()" data-testid="conn-form">
          <div class="field"><label class="label" for="c-name">Name</label><input id="c-name" class="input" name="name" [(ngModel)]="c.name" required /></div>
          <div class="field"><label class="label" for="c-prov">Provider</label><select id="c-prov" class="input" name="provider" [(ngModel)]="c.provider">@for (p of providers(); track p) { <option [value]="p">{{ p }}</option> }</select></div>
          <div class="field"><label class="label" for="c-model">Model</label><input id="c-model" class="input mono" name="model" [(ngModel)]="c.model" [disabled]="c.provider === 'stub'" /></div>
          <div class="field"><label class="label" for="c-url">Base URL</label><input id="c-url" class="input mono" name="base_url" [(ngModel)]="c.base_url" [disabled]="c.provider !== 'openai_compatible'" /><span class="hint">Only for OpenAI-compatible endpoints, including models hosted inside your own network.</span></div>
          <div class="field wide"><label class="label" for="c-key">API key</label><input id="c-key" class="input mono" type="password" name="api_key" [(ngModel)]="c.api_key" autocomplete="off" [disabled]="c.provider === 'stub'" [placeholder]="c.id ? 'Leave empty to keep the stored key' : ''" /><span class="hint">Stored on this server and sent only to the provider. It is never returned to a browser.</span></div>
          <div class="field"><label class="label" for="c-in">USD per 1k input tokens</label><input id="c-in" class="input" type="number" step="0.0001" min="0" name="pin" [(ngModel)]="c.usd_per_1k_input" /></div>
          <div class="field"><label class="label" for="c-out">USD per 1k output tokens</label><input id="c-out" class="input" type="number" step="0.0001" min="0" name="pout" [(ngModel)]="c.usd_per_1k_output" /></div>
          <div class="row wide" style="justify-content: flex-end"><button type="button" class="btn quiet" (click)="cf.set(null)">Cancel</button><button type="submit" class="btn primary">Save connection</button></div>
        </form>
      }

      <div class="row" style="margin-top: 28px"><div class="section-title grow" style="margin: 0 0 10px">People</div>@if (auth.atLeast('admin')) { <button type="button" class="btn sm" (click)="adding.set(!adding())" data-testid="person-new"><lucide-icon name="plus" [size]="13" /> Add</button> }</div>
      <div class="card"><table class="table" data-testid="people-table"><thead><tr><th>Name</th><th>Email</th><th>Role</th><th></th></tr></thead><tbody>
        @for (p of people(); track p.id) {
          <tr [class.off]="!p.is_active"><td><strong>{{ p.name }}</strong></td><td class="muted">{{ p.email }}</td>
            <td>@if (auth.atLeast('admin') && p.id !== auth.user()?.id) { <select class="input role" [ngModel]="p.role" (ngModelChange)="patch(p, { role: $event })" [attr.aria-label]="'Role of ' + p.name">@for (r of roles; track r) { <option [value]="r">{{ r }}</option> }</select> } @else { <span class="chip">{{ p.role }}</span> } <span class="muted small">{{ says(p.role) }}</span></td>
            <td style="text-align: right">@if (auth.atLeast('admin') && p.id !== auth.user()?.id) { <button type="button" class="btn quiet sm" (click)="patch(p, { is_active: !p.is_active })">{{ p.is_active ? 'Deactivate' : 'Reactivate' }}</button> }</td></tr>
        }
      </tbody></table></div>
      @if (adding()) {
        <form class="card pad form" (ngSubmit)="addPerson()" data-testid="person-form">
          <div class="field"><label class="label" for="p-name">Name</label><input id="p-name" class="input" name="name" [(ngModel)]="pf.name" required /></div>
          <div class="field"><label class="label" for="p-email">Email</label><input id="p-email" class="input" type="email" name="email" [(ngModel)]="pf.email" required /></div>
          <div class="field"><label class="label" for="p-pw">First password (8 or more characters)</label><input id="p-pw" class="input" type="password" name="password" [(ngModel)]="pf.password" autocomplete="new-password" required /></div>
          <div class="field"><label class="label" for="p-role">Role</label><select id="p-role" class="input" name="role" [(ngModel)]="pf.role">@for (r of roles; track r) { <option [value]="r">{{ r }} — {{ says(r) }}</option> }</select></div>
          <div class="row wide" style="justify-content: flex-end"><button type="button" class="btn quiet" (click)="adding.set(false)">Cancel</button><button type="submit" class="btn primary" data-testid="person-save">Add person</button></div>
        </form>
      }
    </div>`,
  styles: [`.form { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 14px; } .wide { grid-column: 1 / -1; } .role { width: 130px; height: 30px; display: inline-block; margin-right: 8px; } tr.off td { opacity: 0.5; }`],
})
export class SettingsPage {
  readonly auth = inject(Auth); private readonly api = inject(Api); private readonly toasts = inject(Toasts);
  readonly roles = ROLES; readonly conns = signal<Connection[]>([]); readonly providers = signal<string[]>([]); readonly people = signal<Person[]>([]); readonly adding = signal(false);
  readonly cf = signal<{ id: string | null; name: string; provider: string; model: string; base_url: string; api_key: string; usd_per_1k_input: number; usd_per_1k_output: number } | null>(null);
  pf = { name: '', email: '', password: '', role: 'approver' };
  constructor() { void this.load(); }
  async load() { try { const [c, p] = await Promise.all([this.api.get<{ providers: string[]; connections: Connection[] }>('/api/connections'), this.api.get<{ users: Person[] }>('/api/users')]); this.conns.set(c.connections); this.providers.set(c.providers); this.people.set(p.users); } catch (e) { this.toasts.bad(Api.say(e, 'Settings could not be loaded.')); } }
  says(r: string) { return ROLE_SAYS[r] ?? ''; }
  newConn() { this.cf.set({ id: null, name: '', provider: 'anthropic', model: '', base_url: '', api_key: '', usd_per_1k_input: 0, usd_per_1k_output: 0 }); }
  editConn(c: Connection) { this.cf.set({ id: c.id, name: c.name, provider: c.provider, model: c.model, base_url: c.base_url, api_key: '', usd_per_1k_input: c.usd_per_1k_input, usd_per_1k_output: c.usd_per_1k_output }); }
  async saveConn() {
    const c = this.cf(); if (!c) return;
    const body = { name: c.name, provider: c.provider, model: c.model, base_url: c.base_url, api_key: c.api_key || null, usd_per_1k_input: Number(c.usd_per_1k_input), usd_per_1k_output: Number(c.usd_per_1k_output) };
    try { if (c.id) await this.api.put(`/api/connections/${c.id}`, body); else await this.api.post('/api/connections', body); this.cf.set(null); this.toasts.ok('Connection saved.'); await this.load(); } catch (e) { this.toasts.bad(Api.say(e, 'The connection could not be saved.')); }
  }
  async addPerson() { try { await this.api.post('/api/users', this.pf); this.pf = { name: '', email: '', password: '', role: 'approver' }; this.adding.set(false); this.toasts.ok('Added. Give them their first password yourself.'); await this.load(); } catch (e) { this.toasts.bad(Api.say(e, 'That person could not be added.')); } }
  async patch(p: Person, body: Partial<Person>) { try { await this.api.patch(`/api/users/${p.id}`, body); await this.load(); } catch (e) { this.toasts.bad(Api.say(e, 'That change was refused.')); await this.load(); } }
}
