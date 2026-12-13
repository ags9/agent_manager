import { ChangeDetectionStrategy, Component, effect, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { LucideAngularModule } from 'lucide-angular';
import { Api } from '../core/api';
import { Auth } from '../core/auth';
import { STATUS_CHIP, pct, usd, when } from '../core/format';
import { Toasts } from '../core/toast';
import { Agent, Connection, Member, TaskRecord } from '../core/types';

/** One agent: its track record per task, where it has earned the right to pass a gate without a person, and the terms it works under. */
@Component({
  selector: 'st-agent', imports: [FormsModule, RouterLink, LucideAngularModule], changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (agent(); as a) {
      <div class="page" data-testid="page-agent">
        <a class="back" routerLink="/agents"><lucide-icon name="arrow-left" [size]="14" /> Agents</a>
        <div class="page-head"><div class="grow"><div class="eyebrow">{{ a.kind === 'external' ? 'Outside coding agent' : 'Agent' }} · <span class="mono">{{ a.slug }}</span></div><h1>{{ a.name }}</h1><p class="lead">{{ a.description }}</p></div>
          <span class="chip" [class]="'chip ' + chip(a.status)">{{ a.status }}</span>
          @if (auth.atLeast('lead')) { <button type="button" class="btn" (click)="toggle(a)" data-testid="agent-pause">{{ a.status === 'active' ? 'Pause' : 'Resume' }}</button> }</div>

        <div class="section-title" style="margin-top: 0">Track record, by task</div>
        @if (!a.scorecard?.tasks?.length) { <div class="card empty"><h3>No work yet.</h3><p>The record starts with this agent's first step in a run.</p></div> }
        <div class="tasks" data-testid="scorecard">
          @for (t of a.scorecard?.tasks; track t.task) {
            <div class="card pad task" [class.auto]="t.level === 'auto'" data-testid="task-record">
              <div class="row"><strong class="mono">{{ t.task }}</strong>
                @if (t.level === 'auto') { <span class="chip violet"><lucide-icon name="gauge" [size]="12" /> passes its gate on record</span> } @else { <span class="chip amber"><lucide-icon name="hand" [size]="12" /> a person decides</span> }
                <span class="grow"></span><span class="muted small">{{ t.steps }} step{{ t.steps === 1 ? '' : 's' }} · {{ money(t.cost_usd) }}{{ t.failed ? ' · ' + t.failed + ' failed' : '' }}</span></div>
              <div class="body">
                <div class="rate"><span class="big">{{ pc(t.first_pass_rate) }}</span><span class="muted small">approved with<br />no edits</span></div>
                <div class="grow">
                  <div class="bars"><span class="b ok" [style.flex]="t.approved_unchanged"></span><span class="b edit" [style.flex]="t.approved_edited"></span><span class="b sent" [style.flex]="t.sent_back"></span><span class="b no" [style.flex]="t.rejected"></span></div>
                  <div class="legend small"><span><i class="ok"></i>{{ t.approved_unchanged }} approved</span><span><i class="edit"></i>{{ t.approved_edited }} edited</span><span><i class="sent"></i>{{ t.sent_back }} sent back</span><span><i class="no"></i>{{ t.rejected }} rejected</span>@if (t.auto_passed) { <span><i class="au"></i>{{ t.auto_passed }} passed on record</span> }</div>
                </div>
              </div>
              <div class="earn">
                <div class="grow">
                  <div class="streak">@for (i of dots(a.scorecard!.streak_required); track i) { <span class="pip" [class.on]="i < t.streak"></span> }<span class="small muted" style="margin-left: 8px">{{ min(t.streak, a.scorecard!.streak_required) }} of {{ a.scorecard!.streak_required }} in a row with no edits</span></div>
                  <p class="small" style="margin-top: 6px" data-testid="earn-line">{{ earnLine(t, a) }}</p>
                </div>
                @if (auth.atLeast('admin')) {
                  @if (t.level === 'auto') { <button type="button" class="btn sm" (click)="setLevel(t, 'propose')" data-testid="withdraw">Withdraw</button> }
                  @else { <button type="button" class="btn sm primary" [disabled]="!t.eligible || a.scorecard?.autonomy_allowed === false" (click)="setLevel(t, 'auto')" data-testid="grant">Grant autonomy</button> }
                }
              </div>
            </div>
          }
        </div>

        <div class="section-title">Terms</div>
        <form class="card pad terms" (ngSubmit)="save()">
          <div class="field"><label class="label" for="g-name">Name</label><input id="g-name" class="input" name="name" [(ngModel)]="f.name" [disabled]="!can" /></div>
          <div class="field"><label class="label" for="g-sup">Supervisor</label><select id="g-sup" class="input" name="sup" [(ngModel)]="f.supervisor_id" [disabled]="!can"><option [ngValue]="null">No one yet</option>@for (p of people(); track p.user_id) { <option [ngValue]="p.user_id">{{ p.name }} ({{ p.role }})</option> }</select></div>
          <div class="field wide"><label class="label" for="g-desc">What it is for</label><input id="g-desc" class="input" name="desc" [(ngModel)]="f.description" [disabled]="!can" /></div>
          @if (a.kind === 'prompt') { <div class="field wide"><label class="label" for="g-conn">Model connection</label><select id="g-conn" class="input" name="conn" [(ngModel)]="f.connection_id" [disabled]="!can"><option [ngValue]="null">None</option>@for (c of conns(); track c.id) { <option [ngValue]="c.id">{{ c.name }} · {{ c.provider }}{{ c.model ? ' · ' + c.model : '' }}</option> }</select></div> }
          <div class="field wide"><label class="label" for="g-ins">{{ a.kind === 'external' ? 'Adapter' : 'Standing instructions' }}</label><textarea id="g-ins" class="input" [class.mono]="a.kind === 'external'" rows="5" name="ins" [(ngModel)]="f.instructions" [disabled]="!can"></textarea>
            @if (a.kind === 'external') { <span class="hint">“adapter: github” with a line “workflow: coding-agent.yml” runs the coding agent as an Actions workflow in the repository and takes the pull request it opens. “adapter: callback” hands the job out and waits for a report to the step's callback address. “adapter: simulated” generates a labeled change set.</span> }</div>
          <div class="field wide"><label class="label" for="g-sc">May touch (one scope per line)</label><textarea id="g-sc" class="input mono" rows="3" name="scopes" [(ngModel)]="f.scopes" [disabled]="!can"></textarea><span class="hint">Shown on every approval of this agent's work. For GitHub, a scope such as repo:owner/name (or repo:owner/*) is enforced: without it, nothing is sent.</span></div>
          <div class="field"><label class="label" for="g-br">Budget per run (USD)</label><input id="g-br" class="input" type="number" step="0.1" min="0" name="br" [(ngModel)]="f.budget_usd_per_run" [disabled]="!can" /></div>
          <div class="field"><label class="label" for="g-bd">Budget per day (USD)</label><input id="g-bd" class="input" type="number" step="1" min="0" name="bd" [(ngModel)]="f.budget_usd_per_day" [disabled]="!can" /></div>
          @if (can) { <div class="row wide" style="justify-content: flex-end"><button type="submit" class="btn primary" data-testid="agent-save"><lucide-icon name="save" [size]="14" /> Save terms</button></div> }
        </form>
      </div>
    } @else { <div class="page"><div class="empty">Loading…</div></div> }`,
  styles: [`
    .back { display: inline-flex; align-items: center; gap: 6px; color: var(--ink-3); font-size: 13px; margin-bottom: 14px; }
    .tasks { display: flex; flex-direction: column; gap: 14px; } .task.auto { border-left: 4px solid var(--violet); } .body { display: flex; align-items: center; gap: 24px; margin: 16px 0; }
    .rate { display: flex; align-items: center; gap: 10px; } .big { font-family: var(--serif); font-size: 36px; font-weight: 600; line-height: 1; min-width: 70px; }
    .bars { display: flex; gap: 2px; height: 10px; border-radius: 0; overflow: hidden; background: var(--sunk); } .b.ok, i.ok { background: var(--green); } .b.edit, i.edit { background: var(--blue); } .b.sent, i.sent { background: var(--amber); } .b.no, i.no { background: var(--red); } i.au { background: var(--violet); }
    .legend span { white-space: nowrap; } .legend { display: flex; flex-wrap: wrap; gap: 14px; margin-top: 8px; color: var(--ink-2); } .legend i { display: inline-block; width: 8px; height: 8px; border-radius: 0; margin-right: 6px; }
    .earn { display: flex; align-items: center; gap: 16px; padding-top: 14px; border-top: 1px solid var(--line); } .streak { display: flex; align-items: center; gap: 4px; } .pip { width: 14px; height: 6px; border-radius: 0; background: var(--sunk); border: 1px solid var(--line-2); } .pip.on { background: var(--green); border-color: var(--green); }
    .terms { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; } .wide { grid-column: 1 / -1; }
  `],
})
export class AgentPage {
  readonly id = input.required<string>();
  readonly auth = inject(Auth); private readonly api = inject(Api); private readonly toasts = inject(Toasts);
  readonly agent = signal<Agent | null>(null); readonly conns = signal<Connection[]>([]); readonly people = signal<Member[]>([]);
  f = { name: '', description: '', instructions: '', scopes: '', connection_id: null as string | null, supervisor_id: null as string | null, budget_usd_per_run: 1, budget_usd_per_day: 20 };
  get can() { return this.auth.atLeast('lead'); }
  constructor() { effect(() => { void this.load(this.id()); }); }
  private take(a: Agent) { this.agent.set(a); this.f = { name: a.name, description: a.description, instructions: a.instructions, scopes: a.scopes.join('\n'), connection_id: a.connection_id, supervisor_id: a.supervisor_id, budget_usd_per_run: a.budget_usd_per_run, budget_usd_per_day: a.budget_usd_per_day }; }
  async load(id: string) {
    try { const [a, c, p] = await Promise.all([this.api.get<Agent>(`/api/agents/${id}`), this.api.get<{ connections: Connection[] }>('/api/connections'), this.api.get<{ members: Member[] }>(`/api/workspaces/${this.auth.wsId()}/members`)]); this.take(a); this.conns.set(c.connections); this.people.set(p.members); }
    catch (e) { this.toasts.bad(Api.say(e, 'That agent could not be loaded.')); }
  }
  private body(a: Agent, status?: string) { return { name: this.f.name, kind: a.kind, description: this.f.description, instructions: this.f.instructions, scopes: this.f.scopes.split('\n').map((s) => s.trim()).filter(Boolean), connection_id: this.f.connection_id, supervisor_id: this.f.supervisor_id, budget_usd_per_run: Number(this.f.budget_usd_per_run), budget_usd_per_day: Number(this.f.budget_usd_per_day), status }; }
  async save() { const a = this.agent(); if (!a) return; try { this.take(await this.api.put<Agent>(`/api/agents/${a.id}`, this.body(a))); this.toasts.ok('Terms saved, and written to the record.'); } catch (e) { this.toasts.bad(Api.say(e, 'The terms could not be saved.')); } }
  async toggle(a: Agent) { try { this.take(await this.api.put<Agent>(`/api/agents/${a.id}`, this.body(a, a.status === 'active' ? 'paused' : 'active'))); } catch (e) { this.toasts.bad(Api.say(e, 'The agent could not be changed.')); } }
  async setLevel(t: TaskRecord, level: 'auto' | 'propose') {
    const a = this.agent(); if (!a) return;
    try { this.take(await this.api.put<Agent>(`/api/agents/${a.id}/autonomy`, { task: t.task, level })); this.toasts.ok(level === 'auto' ? `Granted. Gates set to “by track record” now pass for ${a.name} on ${t.task}.` : 'Withdrawn. A person decides again.'); }
    catch (e) { this.toasts.bad(Api.say(e, 'That was refused.')); }
  }
  earnLine(t: TaskRecord, a: Agent) {
    if (a.scorecard?.autonomy_allowed === false) return 'This workspace does not allow autonomy: a person decides every gate. An owner sets this under Workspace settings.';
    if (t.level === 'auto') return `Granted ${when(t.policy?.set_at)} on a record of ${t.policy?.basis?.['approved_unchanged'] ?? 0} unchanged approvals out of ${t.policy?.basis?.['decided'] ?? 0}. Any admin can withdraw it at once.`;
    if (t.eligible) return `Earned. An admin may now let ${a.name} pass “by track record” gates on this task without a person.`;
    return `${t.needs} more approval${t.needs === 1 ? '' : 's'} in a row with no edits before autonomy can be granted. An edit, a send-back or a rejection starts the count again.`;
  }
  dots(n: number) { return Array.from({ length: n }, (_, i) => i); } min(a: number, b: number) { return Math.min(a, b); }
  pc(n: number | null) { return pct(n); } money(n: number) { return usd(n); } chip(s: string) { return STATUS_CHIP[s] ?? ''; }
}
