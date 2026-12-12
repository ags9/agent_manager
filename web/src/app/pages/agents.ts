import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { LucideAngularModule } from 'lucide-angular';
import { Api } from '../core/api';
import { Auth } from '../core/auth';
import { STATUS_CHIP, pct, usd } from '../core/format';
import { Toasts } from '../core/toast';
import { Agent } from '../core/types';

/** The agents of this instance: what each may touch, what it may spend, and how its work has fared with the people who judge it. */
@Component({
  selector: 'st-agents', imports: [FormsModule, RouterLink, LucideAngularModule], changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="page" data-testid="page-agents">
      <div class="page-head"><div class="grow"><div class="eyebrow">Agents</div><h1>Who does the work.</h1><p class="lead">An agent is hired like a person: a job, a scope, a budget, a supervisor. Its track record is kept per task, from the decisions people make on what it produces.</p></div>
        @if (auth.atLeast('lead')) { <button type="button" class="btn primary" (click)="adding.set(!adding())" data-testid="agent-new"><lucide-icon name="plus" [size]="15" /> New agent</button> }</div>
      @if (adding()) {
        <form class="card pad new" (ngSubmit)="add()">
          <div class="field"><label class="label" for="an">Name</label><input id="an" class="input" name="name" [(ngModel)]="name" required /></div>
          <div class="field"><label class="label" for="ak">Kind</label><select id="ak" class="input" name="kind" [(ngModel)]="kind"><option value="prompt">Run by the platform (a prompt and a model)</option><option value="external">An outside coding agent</option></select></div>
          <div class="field" style="grid-column: 1 / -1"><label class="label" for="ad">What it is for</label><input id="ad" class="input" name="description" [(ngModel)]="description" /></div>
          <div class="row" style="grid-column: 1 / -1; justify-content: flex-end"><button type="button" class="btn quiet" (click)="adding.set(false)">Cancel</button><button type="submit" class="btn primary" [disabled]="!name.trim()">Create and set up</button></div>
        </form>
      }
      @if (!rows()) { <div class="empty">Loading…</div> }
      @else if (!rows()!.length) { <div class="card empty"><h3>No agents yet.</h3><p>Creating a workflow from a template brings its agents with it.</p></div> }
      @else {
        <div class="grid" data-testid="agents-grid">
          @for (a of rows(); track a.id) {
            <a class="card pad agent" [routerLink]="'/agents/' + a.id" data-testid="agent-card">
              <div class="row"><span class="av"><lucide-icon [name]="a.kind === 'external' ? 'git-pull-request' : 'bot'" [size]="17" /></span><div class="grow"><div class="t">{{ a.name }}</div><div class="muted small">{{ a.kind === 'external' ? 'Outside coding agent' : a.connection || 'No model connection' }}</div></div><span class="chip" [class]="'chip ' + chip(a.status)">{{ a.status }}</span></div>
              <p class="small d">{{ a.description }}</p>
              <div class="stats"><div><span class="n">{{ rate(a) }}</span><span class="muted small">first-pass approval</span></div><div><span class="n">{{ a.summary.decided }}</span><span class="muted small">decisions</span></div><div><span class="n">{{ money(a.summary.cost_usd) }}</span><span class="muted small">spent</span></div></div>
              <div class="scopes">@for (s of a.scopes; track s) { <span class="chip mono">{{ s }}</span> } @if (a.summary.autonomous_tasks) { <span class="chip violet"><lucide-icon name="gauge" [size]="12" /> autonomy on {{ a.summary.autonomous_tasks }} task{{ a.summary.autonomous_tasks === 1 ? '' : 's' }}</span> }</div>
            </a>
          }
        </div>
      }
    </div>`,
  styles: [`
    .new { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 20px; } .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(330px, 1fr)); gap: 16px; }
    .agent { display: flex; flex-direction: column; gap: 14px; color: var(--ink); } .agent:hover { text-decoration: none; border-color: var(--line-2); } .av { width: 36px; height: 36px; border-radius: 0; background: var(--violet-soft); color: var(--violet); display: inline-flex; align-items: center; justify-content: center; } .t { font-weight: 600; font-size: 15px; } .d { color: var(--ink-2); min-height: 38px; }
    .stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; padding: 12px 0; border-top: 1px solid var(--line); border-bottom: 1px solid var(--line); } .stats div { display: flex; flex-direction: column; } .n { font-family: var(--serif); font-size: 22px; font-weight: 600; } .scopes { display: flex; flex-wrap: wrap; gap: 6px; }
  `],
})
export class Agents {
  readonly auth = inject(Auth); private readonly api = inject(Api); private readonly toasts = inject(Toasts); private readonly router = inject(Router);
  readonly rows = signal<Agent[] | null>(null); readonly adding = signal(false);
  name = ''; kind = 'prompt'; description = '';
  constructor() { void this.load(); }
  async load() { try { this.rows.set((await this.api.get<{ agents: Agent[] }>('/api/agents')).agents); } catch (e) { this.rows.set([]); this.toasts.bad(Api.say(e, 'Agents could not be loaded.')); } }
  async add() { try { const a = await this.api.post<Agent>('/api/agents', { name: this.name, kind: this.kind, description: this.description, instructions: this.kind === 'external' ? 'adapter: simulated' : '' }); void this.router.navigateByUrl(`/agents/${a.id}`); } catch (e) { this.toasts.bad(Api.say(e, 'The agent could not be created.')); } }
  rate(a: Agent) { return pct(a.summary.decided ? a.summary.approved_unchanged / a.summary.decided : null); } money(n: number) { return usd(n); } chip(s: string) { return STATUS_CHIP[s] ?? ''; }
}
