import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { LucideAngularModule } from 'lucide-angular';
import { Api } from '../core/api';
import { Auth } from '../core/auth';
import { runWord, STATUS_CHIP, pct, usd, when, word } from '../core/format';
import { Toasts } from '../core/toast';
import { Overview, Run, Workflow } from '../core/types';

/** The first page: what is waiting for you, what is in flight, and how the agents are doing. */
@Component({
  selector: 'st-home',
  imports: [RouterLink, LucideAngularModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="page" data-testid="page-home">
      <div class="page-head"><div class="grow"><div class="eyebrow">{{ auth.workspace()?.name }}</div><h1>Good to see you, {{ first() }}.</h1></div></div>
      @if (ov(); as o) {
        <a class="card pad wait" routerLink="/inbox" [class.none]="!o.waiting_for_me" data-testid="home-waiting">
          <lucide-icon [name]="o.waiting_for_me ? 'hand' : 'circle-check'" [size]="22" />
          <div class="grow"><h2>{{ o.waiting_for_me ? o.waiting_for_me + (o.waiting_for_me === 1 ? ' decision is' : ' decisions are') + ' waiting for you' : 'Nothing is waiting for you' }}</h2>
            <p class="muted">{{ o.waiting_total > o.waiting_for_me ? (o.waiting_total - o.waiting_for_me) + ' more waiting on other people. ' : '' }}{{ o.runs['waiting'] }} run{{ o.runs['waiting'] === 1 ? '' : 's' }} paused at a gate · {{ o.runs['running'] }} running</p></div>
          <lucide-icon name="chevron-right" [size]="18" />
        </a>
        <div class="tiles">
          <div class="card pad tile"><span class="eyebrow">First-pass approval</span><span class="big">{{ pc(o.first_pass_rate) }}</span><span class="muted small">of {{ o.decisions }} decisions on agent work, approved with no edits</span></div>
          <div class="card pad tile"><span class="eyebrow">Passed on record</span><span class="big">{{ o.auto_passed }}</span><span class="muted small">gates passed under earned autonomy</span></div>
          <div class="card pad tile"><span class="eyebrow">Runs completed</span><span class="big">{{ o.runs['succeeded'] }}</span><span class="muted small">{{ o.runs['failed'] }} failed · {{ o.runs['cancelled'] }} cancelled</span></div>
          <div class="card pad tile" data-testid="home-spend"><span class="eyebrow">Spend this month</span><span class="big">{{ money(o.spend_month_usd) }}</span>
            @if (o.monthly_budget_usd !== null) { <span class="meter"><span [style.width.%]="used(o)" [class.over]="used(o) >= 100"></span></span><span class="muted small">of a {{ money(o.monthly_budget_usd) }} budget · {{ money(o.spend_usd) }} in all</span> }
            @else { <span class="muted small">no cap set · {{ money(o.spend_usd) }} in all, across {{ o.agents }} agent{{ o.agents === 1 ? '' : 's' }}</span> }</div>
        </div>
        @if (!o.workflows && auth.atLeast('lead')) {
          <div class="card pad start" data-testid="home-first">
            <h2>Start with a workflow</h2>
            <p class="lead">“Ticket to tested change” carries a ticket to an approved specification, a coding agent's pull request, a reviewed change and a deployment to test — with a person deciding twice. It arrives with its three agents on the stub model, so it runs at once.</p>
            <button type="button" class="btn primary" style="margin-top: 16px" [disabled]="busy()" (click)="useTemplate()" data-testid="home-use-template"><lucide-icon name="plus" [size]="15" /> Create it</button>
            <a class="btn quiet" style="margin: 16px 0 0 8px" routerLink="/workflows" data-testid="home-templates">See all templates</a>
          </div>
        }
      }
      @if (runs().length) {
        <div class="section-title">Recent runs</div>
        <div class="card"><table class="table"><tbody>
          @for (r of runs(); track r.id) { <tr class="click" [routerLink]="'/runs/' + r.id"><td><div class="t">{{ r.title }}</div><div class="muted small">{{ r.workflow }} · started by {{ r.started_by || (r.trigger === 'webhook' ? 'an alert' : r.trigger === 'schedule' ? 'the schedule' : 'the platform') }}</div></td><td><span class="chip" [class]="'chip ' + chip(r.status)">{{ rw(r) }}</span></td><td class="muted small">{{ r.waiting_on.length ? r.waiting_on[0].label : '' }}</td><td class="num">{{ money(r.cost_usd) }}</td><td class="muted small" style="text-align: right">{{ ago(r.created_at) }}</td></tr> }
        </tbody></table></div>
      }
    </div>`,
  styles: [`
    .wait { display: flex; align-items: center; gap: 16px; color: var(--ink); border-left: 4px solid var(--amber); margin-bottom: 16px; } .wait:hover { text-decoration: none; background: var(--surface-2); } .wait lucide-icon:first-child { color: var(--amber); } .wait.none { border-left-color: var(--green); } .wait.none lucide-icon:first-child { color: var(--green); }
    .tiles { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; } .tile { display: flex; flex-direction: column; gap: 2px; } .big { font-family: var(--serif); font-size: 32px; font-weight: 600; line-height: 1.2; } .eyebrow { margin: 0; }
    .meter { display: block; height: 4px; background: var(--bg-subtle); margin: 6px 0 4px; } .meter span { display: block; height: 100%; max-width: 100%; background: var(--accent); } .meter span.over { background: var(--status-error); }
    .start { margin-top: 16px; } .t { font-weight: 600; }
  `],
})
export class Home {
  readonly auth = inject(Auth); private readonly api = inject(Api); private readonly router = inject(Router); private readonly toasts = inject(Toasts);
  readonly ov = signal<Overview | null>(null); readonly runs = signal<Run[]>([]); readonly busy = signal(false);
  constructor() { void this.load(); }
  first() { return (this.auth.user()?.name || '').split(' ')[0]; }
  async load() { try { const [o, r] = await Promise.all([this.api.get<Overview>('/api/overview'), this.api.get<{ runs: Run[] }>('/api/runs', { limit: 8 })]); this.ov.set(o); this.runs.set(r.runs); } catch (e) { this.toasts.bad(Api.say(e, 'The overview could not be loaded.')); } }
  async useTemplate() { this.busy.set(true); try { const w = await this.api.post<Workflow>('/api/workflows', { name: 'Ticket to tested change', template: 'ticket_to_tested_change' }); void this.router.navigateByUrl(`/workflows/${w.id}`); } catch (e) { this.toasts.bad(Api.say(e, 'The workflow could not be created.')); } finally { this.busy.set(false); } }
  used(o: Overview) { return o.monthly_budget_usd ? Math.min(100, (o.spend_month_usd / o.monthly_budget_usd) * 100) : o.monthly_budget_usd === 0 ? 100 : 0; }
  rw(r: Run) { return runWord(r); }
  pc(n: number | null) { return pct(n); } money(n: number) { return usd(n); } ago(s: string) { return when(s); } chip(s: string) { return STATUS_CHIP[s] ?? ''; } w(s: string) { return word(s); }
}
