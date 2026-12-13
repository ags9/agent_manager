import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { LucideAngularModule } from 'lucide-angular';
import { Api } from '../core/api';
import { Auth } from '../core/auth';
import { usd, when } from '../core/format';
import { Toasts } from '../core/toast';
import { Connection, Connector, Member, RepoCheck, Workspace } from '../core/types';

const SAYS: Record<string, string> = { member: 'starts runs, reads everything', approver: 'decides approver gates', lead: 'builds workflows, sets agents’ terms', admin: 'adds people, grants autonomy', owner: 'everything, and the workspace itself' };

/** The workspace itself: what it is, who is in it and as what, its rules, its model connections. */
@Component({
  selector: 'st-workspace', imports: [FormsModule, LucideAngularModule], changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (ws(); as w) {
      <div class="page" data-testid="page-workspace">
        <div class="page-head"><div class="grow"><div class="eyebrow">Workspace settings</div><h1>{{ w.name }}</h1><p class="lead">{{ w.description || 'No description yet.' }}</p></div>
          <span class="chip" [class.amber]="w.role === 'owner'">you are {{ w.role }}</span></div>

        <div class="section-title" style="margin-top: 0">Details</div>
        <form class="card pad form" (ngSubmit)="saveDetails()">
          <div class="field wide"><label class="label" for="d-name">Title</label><input id="d-name" class="input" name="name" [(ngModel)]="name" [disabled]="!owner()" maxlength="200" data-testid="ws-title" /></div>
          <div class="field wide"><label class="label" for="d-desc">Description</label><textarea id="d-desc" class="input" rows="3" name="description" [(ngModel)]="description" [disabled]="!owner()" data-testid="ws-description"></textarea></div>
          @if (owner()) { <div class="row wide" style="justify-content: flex-end"><button type="submit" class="btn primary" data-testid="ws-save-details"><lucide-icon name="save" [size]="13" /> Save details</button></div> }
        </form>

        <div class="row" style="margin-top: 28px"><div class="section-title grow" style="margin: 0 0 12px">People · {{ members().length }}</div>@if (admin()) { <button type="button" class="btn sm" (click)="adding.set(!adding())" data-testid="member-new"><lucide-icon name="user-plus" [size]="13" /> Add a person</button> }</div>
        @if (adding()) {
          <form class="card pad form" style="margin-bottom: 12px" (ngSubmit)="addMember()" data-testid="member-form">
            <div class="field"><label class="label" for="m-email">Email</label><input id="m-email" class="input" type="email" name="email" [(ngModel)]="mf.email" required data-testid="member-email" /><span class="hint">The address they sign in with. Someone who has not signed in yet finds this workspace waiting when they do.</span></div>
            <div class="field"><label class="label" for="m-role">Role</label><select id="m-role" class="input" name="role" [(ngModel)]="mf.role" data-testid="member-role">@for (r of grantable(); track r) { <option [value]="r">{{ r }} — {{ says(r) }}</option> }</select></div>
            <div class="row wide" style="justify-content: flex-end"><button type="button" class="btn quiet" (click)="adding.set(false)">Cancel</button><button type="submit" class="btn primary" [disabled]="!mf.email.trim()" data-testid="member-save">Add</button></div>
          </form>
        }
        <div class="card"><table class="table" data-testid="members-table"><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Last seen</th><th></th></tr></thead><tbody>
          @for (m of members(); track m.user_id) {
            <tr data-testid="member-row"><td><strong>{{ m.name }}</strong>@if (m.user_id === auth.user()?.id) { <span class="muted small"> (you)</span> }</td><td class="muted mono">{{ m.email }}</td>
              <td>@if (mayChange(m)) { <select class="input role" [ngModel]="m.role" (ngModelChange)="setRole(m, $event)" [attr.aria-label]="'Role of ' + m.name" data-testid="member-role-select">@for (r of grantable(); track r) { <option [value]="r">{{ r }}</option> }</select> } @else { <span class="chip" [class.amber]="m.role === 'owner'">{{ m.role }}</span> } <span class="muted small" style="margin-left: 6px">{{ says(m.role) }}</span></td>
              <td class="muted small">{{ m.arrived ? (m.last_seen_at ? ago(m.last_seen_at) : 'signed up') : 'has not signed in yet' }}</td>
              <td style="text-align: right">@if (m.user_id === auth.user()?.id) { <button type="button" class="btn quiet sm" (click)="remove(m)" data-testid="member-leave">Leave</button> } @else if (mayChange(m)) { <button type="button" class="btn quiet sm" (click)="remove(m)" data-testid="member-remove">Remove</button> }</td></tr>
          }
        </tbody></table></div>
        <p class="hint" style="margin-top: 8px">A workspace always has at least one owner; two is safer. Removing someone ends their access at once — what they decided stays on the record under their name.</p>

        <div class="section-title">Rules</div>
        <form class="card pad form" (ngSubmit)="savePolicy()" data-testid="policy-form">
          <label class="check wide"><input type="checkbox" name="auto" [(ngModel)]="pf.autonomy_allowed" [disabled]="!owner()" data-testid="policy-autonomy" /> <span><strong>Agents may earn autonomy here.</strong><br /><span class="muted small">Off: every gate is decided by a person, including gates already granted. Grants stay on the record and resume if this is switched back on.</span></span></label>
          <div class="field"><label class="label" for="p-streak">Approvals in a row before autonomy can be granted</label><input id="p-streak" class="input" type="number" min="1" max="1000" name="streak" [(ngModel)]="pf.autonomy_streak" [disabled]="!owner() || !pf.autonomy_allowed" data-testid="policy-streak" /><span class="hint">Counted per agent, per task, with no edits. Any edit, send-back or rejection starts the count again.</span></div>
          <div class="field"><label class="label" for="p-budget">Budget per month (USD)</label><input id="p-budget" class="input" type="number" min="0" step="1" name="budget" [(ngModel)]="pf.monthly_budget_usd" [disabled]="!owner()" placeholder="No cap" data-testid="policy-budget" /><span class="hint">Spent this month: {{ money(w.spend_month_usd || 0) }}. At the cap, nothing more is sent to any agent in this workspace.</span></div>
          <label class="check wide"><input type="checkbox" name="four" [(ngModel)]="pf.four_eyes_always" [disabled]="!owner()" data-testid="policy-four-eyes" /> <span><strong>Four eyes on every gate.</strong><br /><span class="muted small">The person who started a run may never decide its gates, whatever the workflow says.</span></span></label>
          @if (owner()) { <div class="row wide" style="justify-content: flex-end"><button type="submit" class="btn primary" data-testid="policy-save"><lucide-icon name="save" [size]="13" /> Save rules</button></div> } @else { <p class="hint wide">Only an owner changes the rules.</p> }
        </form>

        <div class="row" style="margin-top: 28px"><div class="section-title grow" style="margin: 0 0 12px">Model connections</div>@if (auth.atLeast('lead')) { <button type="button" class="btn sm" (click)="newConn()" data-testid="conn-new"><lucide-icon name="plus" [size]="13" /> Add</button> }</div>
        <div class="card"><table class="table"><thead><tr><th>Name</th><th>Provider</th><th>Model</th><th>Key</th><th class="num">USD per 1k in / out</th><th></th></tr></thead><tbody>
          @for (c of conns(); track c.id) { <tr><td><strong>{{ c.name }}</strong></td><td><span class="chip mono">{{ c.provider }}</span></td><td class="mono">{{ c.model || '—' }}</td><td>@if (c.provider === 'stub') { <span class="muted small">not needed</span> } @else if (c.key_set) { <span class="chip green"><lucide-icon name="key-round" [size]="11" /> stored</span> } @else { <span class="chip amber">missing</span> }</td><td class="num">{{ c.usd_per_1k_input }} / {{ c.usd_per_1k_output }}</td><td style="text-align: right">@if (auth.atLeast('lead')) { <button type="button" class="btn quiet sm" (click)="editConn(c)">Edit</button> }</td></tr> }
          @empty { <tr><td colspan="6" class="muted">None yet. A workflow template adds the stub, which needs no key.</td></tr> }
        </tbody></table></div>
        <p class="hint" style="margin-top: 8px">Connections belong to this workspace. Where the company provides a model gateway, add it as an OpenAI-compatible connection with the gateway's address.</p>
        @if (cf(); as c) {
          <form class="card pad form" style="margin-top: 12px" (ngSubmit)="saveConn()" data-testid="conn-form">
            <div class="field"><label class="label" for="c-name">Name</label><input id="c-name" class="input" name="name" [(ngModel)]="c.name" required /></div>
            <div class="field"><label class="label" for="c-prov">Provider</label><select id="c-prov" class="input" name="provider" [(ngModel)]="c.provider">@for (p of providers(); track p) { <option [value]="p">{{ p }}</option> }</select></div>
            <div class="field"><label class="label" for="c-model">Model</label><input id="c-model" class="input" name="model" [(ngModel)]="c.model" [disabled]="c.provider === 'stub'" /></div>
            <div class="field"><label class="label" for="c-url">Base URL</label><input id="c-url" class="input" name="base_url" [(ngModel)]="c.base_url" [disabled]="c.provider !== 'openai_compatible'" /></div>
            <div class="field wide"><label class="label" for="c-key">API key</label><input id="c-key" class="input" type="password" name="api_key" [(ngModel)]="c.api_key" autocomplete="off" [disabled]="c.provider === 'stub'" [placeholder]="c.id ? 'Leave empty to keep the stored key' : ''" /><span class="hint">Stored on the server and sent only to the provider. It is never returned to a browser.</span></div>
            <div class="field"><label class="label" for="c-in">USD per 1k input tokens</label><input id="c-in" class="input" type="number" step="0.0001" min="0" name="pin" [(ngModel)]="c.usd_per_1k_input" /></div>
            <div class="field"><label class="label" for="c-out">USD per 1k output tokens</label><input id="c-out" class="input" type="number" step="0.0001" min="0" name="pout" [(ngModel)]="c.usd_per_1k_output" /></div>
            <div class="row wide" style="justify-content: flex-end"><button type="button" class="btn quiet" (click)="cf.set(null)">Cancel</button><button type="submit" class="btn primary">Save connection</button></div>
          </form>
        }

        <div class="row" style="margin-top: 28px"><div class="section-title grow" style="margin: 0 0 12px">GitHub connections</div>@if (auth.atLeast('lead')) { <button type="button" class="btn sm" (click)="newHub()" data-testid="hub-new"><lucide-icon name="plug" [size]="13" /> Connect GitHub</button> }</div>
        @for (g of hubs(); track g.id) {
          <div class="card pad hub" data-testid="hub-card">
            <div class="row"><lucide-icon name="git-pull-request" [size]="15" style="color: var(--blue)" /><strong class="grow">{{ g.name }}</strong><span class="muted small mono">{{ g.base_url }}</span>
              @if (g.last_check; as lc) { <span class="chip" [class.green]="lc.ok" [class.red]="!lc.ok" data-testid="hub-status">{{ lc.ok ? 'working' : 'needs attention' }}</span> } @else { <span class="chip">not checked</span> }
              @if (auth.atLeast('lead')) { <button type="button" class="btn sm" (click)="checkHub(g)" [disabled]="checking() === g.id" data-testid="hub-check">{{ checking() === g.id ? 'Checking…' : 'Check' }}</button><button type="button" class="btn quiet sm" (click)="editHub(g)">Edit</button> }</div>
            @if (g.last_check; as lc) { <p class="small muted" style="margin-top: 8px">@if (lc.login) { Signed in to GitHub as <span class="mono">{{ lc.login }}</span> · } {{ lc.message || '' }} checked {{ ago(lc.at) }}</p> }
            <div class="repos">
              @for (r of g.repositories; track r) {
                <div class="repo"><span class="mono grow">{{ r }}</span>
                  @if (repoCheck(g, r); as rc) { @if (rc.ok && rc.can_write) { <span class="chip green">read and write</span> } @else { <span class="chip" [class.red]="!rc.ok" [class.amber]="rc.ok">{{ rc.message }}</span> } }</div>
              } @empty { <p class="muted small">No repositories listed: this connection cannot be used by any step yet.</p> }
            </div>
          </div>
        } @empty { <div class="card empty"><h3>No GitHub connection.</h3><p>Steps that act on GitHub, and coding agents that run there, need one. Until then the simulated steps still work.</p></div> }
        <p class="hint" style="margin-top: 8px">The repository list is a ceiling: no step in this workspace reaches a repository that is not listed here, and an agent also needs the repository in its own scope. Tokens are sealed when stored and never shown again.</p>
        @if (hf(); as h) {
          <form class="card pad form" style="margin-top: 12px" (ngSubmit)="saveHub()" data-testid="hub-form">
            <div class="field"><label class="label" for="h-name">Name</label><input id="h-name" class="input" name="name" [(ngModel)]="h.name" required data-testid="hub-name" /></div>
            <div class="field"><label class="label" for="h-url">API address</label><input id="h-url" class="input" name="base_url" [(ngModel)]="h.base_url" placeholder="https://api.github.com" data-testid="hub-url" /><span class="hint">Leave empty for github.com. GitHub Enterprise Server: https://&lt;host&gt;/api/v3</span></div>
            <div class="field wide"><label class="label" for="h-token">Token</label><input id="h-token" class="input" type="password" name="token" [(ngModel)]="h.token" autocomplete="off" [placeholder]="h.id ? 'Leave empty to keep the stored token' : ''" data-testid="hub-token" /><span class="hint">A fine-grained personal access token limited to the repositories below, with read and write on Contents, Pull requests and Actions, and read on Checks and Commit statuses.</span></div>
            <div class="field wide"><label class="label" for="h-repos">Repositories (one per line, owner/name)</label><textarea id="h-repos" class="input" rows="3" name="repos" [(ngModel)]="h.repositories" data-testid="hub-repos"></textarea></div>
            <div class="row wide" style="justify-content: flex-end">@if (h.id) { <button type="button" class="btn danger" style="margin-right: auto" (click)="removeHub(h.id)">Remove connection</button> }<button type="button" class="btn quiet" (click)="hf.set(null)">Cancel</button><button type="submit" class="btn primary" data-testid="hub-save">Save and check</button></div>
          </form>
        }

        @if (w.role === 'owner') {
          <div class="section-title">{{ w.archived ? 'Archived' : 'Archive' }}</div>
          <div class="card pad arch">
            <p class="grow small">{{ w.archived ? 'This workspace is archived: everything in it can be read, nothing can be changed or started.' : 'Archiving closes the workspace: everything stays readable, including the record, but nothing can be changed or started. Runs in progress must finish or be cancelled first. It can be restored.' }}</p>
            @if (w.archived) { <button type="button" class="btn primary" (click)="restore()" data-testid="ws-restore"><lucide-icon name="archive-restore" [size]="13" /> Restore</button> }
            @else { <button type="button" class="btn danger" (click)="archive()" data-testid="ws-archive"><lucide-icon name="archive" [size]="13" /> Archive workspace</button> }
          </div>
        }
      </div>
    } @else { <div class="page"><div class="empty">Loading…</div></div> }`,
  styles: [`
    .form { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; } .wide { grid-column: 1 / -1; } .role { width: 120px; height: 28px; display: inline-block; margin-right: 8px; }
    .check { display: flex; align-items: flex-start; gap: 10px; font-size: 13px; cursor: pointer; } .check input { margin-top: 3px; } .arch { display: flex; align-items: center; gap: 20px; } .hub { margin-bottom: 10px; } .repos { margin-top: 10px; border-top: 1px solid var(--border-divider); } .repo { display: flex; align-items: center; gap: 10px; padding: 7px 0; border-bottom: 1px solid var(--border-divider); } .repo:last-child { border-bottom: none; }
  `],
})
export class WorkspacePage {
  readonly auth = inject(Auth); private readonly api = inject(Api); private readonly toasts = inject(Toasts);
  readonly ws = signal<Workspace | null>(null); readonly members = signal<Member[]>([]); readonly roles = signal<string[]>([]);
  readonly conns = signal<Connection[]>([]); readonly providers = signal<string[]>([]); readonly adding = signal(false);
  readonly cf = signal<{ id: string | null; name: string; provider: string; model: string; base_url: string; api_key: string; usd_per_1k_input: number; usd_per_1k_output: number } | null>(null);
  readonly hubs = signal<Connector[]>([]); readonly checking = signal<string | null>(null);
  readonly hf = signal<{ id: string | null; name: string; base_url: string; token: string; repositories: string } | null>(null);
  readonly owner = computed(() => this.ws()?.role === 'owner' && !this.ws()?.archived);
  readonly admin = computed(() => ['owner', 'admin'].includes(this.ws()?.role ?? '') && !this.ws()?.archived);
  /** An admin hands out every role but owner; only an owner makes an owner. */
  readonly grantable = computed(() => this.roles().filter((r) => r !== 'owner' || this.ws()?.role === 'owner'));
  name = ''; description = '';
  mf = { email: '', role: 'approver' };
  pf: { autonomy_allowed: boolean; autonomy_streak: number; four_eyes_always: boolean; monthly_budget_usd: number | null } = { autonomy_allowed: true, autonomy_streak: 10, four_eyes_always: false, monthly_budget_usd: null };
  private get base() { return `/api/workspaces/${this.auth.wsId()}`; }
  constructor() { void this.load(); }
  private take(w: Workspace) { this.ws.set(w); this.name = w.name; this.description = w.description; if (w.policy) this.pf = { ...w.policy }; }
  async load() {
    try {
      const [w, m, c, g] = await Promise.all([this.api.get<Workspace>(this.base), this.api.get<{ roles: string[]; members: Member[] }>(`${this.base}/members`), this.api.get<{ providers: string[]; connections: Connection[] }>('/api/connections'), this.api.get<{ connectors: Connector[] }>('/api/connectors')]);
      this.hubs.set(g.connectors);
      this.take(w); this.members.set(m.members); this.roles.set(m.roles); this.conns.set(c.connections); this.providers.set(c.providers);
    } catch (e) { this.toasts.bad(Api.say(e, 'The workspace could not be loaded.')); }
  }
  says(r: string) { return SAYS[r] ?? ''; } ago(s: string) { return when(s); } money(n: number) { return usd(n); }
  mayChange(m: Member) { return this.admin() && m.user_id !== this.auth.user()?.id && (m.role !== 'owner' || this.ws()?.role === 'owner'); }
  async saveDetails() { try { this.take(await this.api.put<Workspace>(this.base, { name: this.name, description: this.description })); this.toasts.ok('Details saved.'); await this.auth.load(); } catch (e) { this.toasts.bad(Api.say(e, 'The details could not be saved.')); } }
  async savePolicy() {
    const p = this.pf;
    try { this.take(await this.api.put<Workspace>(this.base, { policy: { autonomy_allowed: p.autonomy_allowed, autonomy_streak: Number(p.autonomy_streak), four_eyes_always: p.four_eyes_always, monthly_budget_usd: p.monthly_budget_usd === null || String(p.monthly_budget_usd) === '' ? '' : Number(p.monthly_budget_usd) } })); this.toasts.ok('Rules saved, and written to the record.'); }
    catch (e) { this.toasts.bad(Api.say(e, 'The rules could not be saved.')); }
  }
  async addMember() { try { await this.api.post(`${this.base}/members`, this.mf); this.mf = { email: '', role: 'approver' }; this.adding.set(false); this.toasts.ok('Added. They will see this workspace the next time they sign in.'); await this.load(); } catch (e) { this.toasts.bad(Api.say(e, 'That person could not be added.')); } }
  async setRole(m: Member, role: string) { try { await this.api.patch(`${this.base}/members/${m.user_id}`, { role }); this.toasts.ok(`${m.name} is now ${role}.`); } catch (e) { this.toasts.bad(Api.say(e, 'That change was refused.')); } await this.load(); }
  async remove(m: Member) {
    const self = m.user_id === this.auth.user()?.id;
    try { await this.api.delete(`${this.base}/members/${m.user_id}`); if (self) { location.assign('/workspaces'); return; } this.toasts.ok(`${m.name} was removed.`); await this.load(); }
    catch (e) { this.toasts.bad(Api.say(e, self ? 'You could not leave.' : 'That person could not be removed.')); }
  }
  async archive() { try { await this.api.post(`${this.base}/archive`); location.assign('/workspace'); } catch (e) { this.toasts.bad(Api.say(e, 'The workspace could not be archived.')); } }
  async restore() { try { await this.api.post(`${this.base}/restore`); location.assign('/workspace'); } catch (e) { this.toasts.bad(Api.say(e, 'The workspace could not be restored.')); } }
  repoCheck(g: Connector, r: string): RepoCheck | null { return g.last_check?.repositories.find((x) => x.name === r) ?? null; }
  newHub() { this.hf.set({ id: null, name: 'GitHub', base_url: '', token: '', repositories: '' }); }
  editHub(g: Connector) { this.hf.set({ id: g.id, name: g.name, base_url: g.base_url === 'https://api.github.com' ? '' : g.base_url, token: '', repositories: g.repositories.join('\n') }); }
  private put(g: Connector) { this.hubs.update((all) => all.some((x) => x.id === g.id) ? all.map((x) => (x.id === g.id ? g : x)) : [...all, g]); }
  async checkHub(g: Connector) { this.checking.set(g.id); try { this.put(await this.api.post<Connector>(`/api/connectors/${g.id}/check`)); } catch (e) { this.toasts.bad(Api.say(e, 'The connection could not be checked.')); } finally { this.checking.set(null); } }
  async saveHub() {
    const h = this.hf(); if (!h) return;
    const body = { name: h.name, base_url: h.base_url, token: h.token || null, repositories: h.repositories.split('\n').map((r) => r.trim()).filter(Boolean) };
    try { const g = h.id ? await this.api.put<Connector>(`/api/connectors/${h.id}`, body) : await this.api.post<Connector>('/api/connectors', body); this.put(g); this.hf.set(null); await this.checkHub(g); }
    catch (e) { this.toasts.bad(Api.say(e, 'The connection could not be saved.')); }
  }
  async removeHub(id: string) { try { await this.api.delete(`/api/connectors/${id}`); this.hubs.update((all) => all.filter((x) => x.id !== id)); this.hf.set(null); this.toasts.ok('Connection removed.'); } catch (e) { this.toasts.bad(Api.say(e, 'The connection could not be removed.')); } }
  newConn() { this.cf.set({ id: null, name: '', provider: 'anthropic', model: '', base_url: '', api_key: '', usd_per_1k_input: 0, usd_per_1k_output: 0 }); }
  editConn(c: Connection) { this.cf.set({ id: c.id, name: c.name, provider: c.provider, model: c.model, base_url: c.base_url, api_key: '', usd_per_1k_input: c.usd_per_1k_input, usd_per_1k_output: c.usd_per_1k_output }); }
  async saveConn() {
    const c = this.cf(); if (!c) return;
    const body = { name: c.name, provider: c.provider, model: c.model, base_url: c.base_url, api_key: c.api_key || null, usd_per_1k_input: Number(c.usd_per_1k_input), usd_per_1k_output: Number(c.usd_per_1k_output) };
    try { if (c.id) await this.api.put(`/api/connections/${c.id}`, body); else await this.api.post('/api/connections', body); this.cf.set(null); this.toasts.ok('Connection saved.'); await this.load(); } catch (e) { this.toasts.bad(Api.say(e, 'The connection could not be saved.')); }
  }
}
