import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Api } from '../core/api';
import { runWord, STATUS_CHIP, usd, when, word } from '../core/format';
import { Toasts } from '../core/toast';
import { Run } from '../core/types';

const FILTERS = ['all', 'running', 'waiting', 'succeeded', 'failed', 'cancelled'];

/** Every run, newest first, with what each one is waiting on. */
@Component({
  selector: 'st-runs', imports: [RouterLink], changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="page" data-testid="page-runs">
      <div class="page-head"><div class="grow"><div class="eyebrow">Runs</div><h1>Work in motion.</h1><p class="lead">A run is one pass of a workflow, on the version it was started with. Open one to see each step, what it cost and who decided what.</p></div></div>
      <div class="filters">@for (f of filters; track f) { <button type="button" class="btn sm" [class.on]="status() === f" (click)="set(f)">{{ f }}</button> }</div>
      @if (!rows()) { <div class="empty">Loading…</div> }
      @else if (!rows()!.length) { <div class="card empty"><h3>No runs here.</h3><p>Start one from a workflow.</p></div> }
      @else {
        <div class="card"><table class="table" data-testid="runs-table"><thead><tr><th>Run</th><th>Status</th><th>Waiting on</th><th class="num">Cost</th><th>Started</th></tr></thead><tbody>
          @for (r of rows(); track r.id) {
            <tr class="click" [routerLink]="'/runs/' + r.id" data-testid="run-row"><td><div class="t">{{ r.title }}</div><div class="muted small">{{ r.workflow }} v{{ r.workflow_version }} · {{ r.started_by || (r.trigger === 'webhook' ? 'an alert' : r.trigger === 'schedule' ? 'the schedule' : 'the platform') }}</div></td>
              <td><span class="chip" [class]="'chip ' + chip(r.status)">{{ rw(r) }}</span></td>
              <td class="small">@for (x of r.waiting_on; track $index) { <span>{{ x.label }}{{ x.event ? ' (' + x.event + ')' : '' }}</span> } @empty { <span class="muted">—</span> }</td>
              <td class="num">{{ money(r.cost_usd) }}</td><td class="muted small">{{ ago(r.created_at) }}</td></tr>
          }
        </tbody></table></div>
      }
    </div>`,
  styles: [`.filters { display: flex; gap: 6px; margin-bottom: 16px; } .filters .btn { text-transform: capitalize; } .filters .btn.on { background: var(--ink); border-color: var(--ink); color: var(--paper); } .t { font-weight: 600; }`],
})
export class Runs {
  private readonly api = inject(Api); private readonly toasts = inject(Toasts);
  readonly filters = FILTERS; readonly status = signal('all'); readonly rows = signal<Run[] | null>(null);
  constructor() { void this.load(); }
  set(f: string) { this.status.set(f); void this.load(); }
  async load() { try { this.rows.set((await this.api.get<{ runs: Run[] }>('/api/runs', { status: this.status() === 'all' ? null : this.status(), limit: 100 })).runs); } catch (e) { this.rows.set([]); this.toasts.bad(Api.say(e, 'Runs could not be loaded.')); } }
  rw(r: Run) { return runWord(r); }
  ago(s: string) { return when(s); } chip(s: string) { return STATUS_CHIP[s] ?? ''; } w(s: string) { return word(s); } money(n: number) { return usd(n); }
}
