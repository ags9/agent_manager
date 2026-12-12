import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Api } from '../core/api';
import { when } from '../core/format';
import { Toasts } from '../core/toast';
import { Ev } from '../core/types';

const WHO = [['', 'Everyone'], ['person', 'People'], ['agent', 'Agents'], ['system', 'The platform']];
const WHAT = [['', 'Everything'], ['approval', 'Approvals'], ['autonomy', 'Autonomy'], ['run', 'Runs'], ['agent', 'Agent work'], ['system', 'System actions'], ['workflow', 'Workflows'], ['step.failed', 'Failures']];

/** The record: append-only, one line per thing that happened, with who or what did it. */
@Component({
  selector: 'st-record', imports: [RouterLink], changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="page" data-testid="page-record">
      <div class="page-head"><div class="grow"><div class="eyebrow">Record</div><h1>What happened, and who did it.</h1><p class="lead">Nothing here can be edited or removed. People, agents and the platform itself each sign their own lines.</p></div></div>
      <div class="filters"><div class="seg">@for (x of who; track x[0]) { <button type="button" [class.on]="actor() === x[0]" (click)="actor.set(x[0]); load()">{{ x[1] }}</button> }</div>
        <div class="seg">@for (x of what; track x[0]) { <button type="button" [class.on]="kind() === x[0]" (click)="kind.set(x[0]); load()">{{ x[1] }}</button> }</div></div>
      @if (!rows()) { <div class="empty">Loading…</div> } @else if (!rows()!.length) { <div class="card empty"><h3>Nothing on the record matches.</h3></div> }
      @else {
        <div class="card"><table class="table" data-testid="record-table"><thead><tr><th style="width: 150px">When</th><th style="width: 180px">Who</th><th>What</th><th style="width: 170px">Kind</th></tr></thead><tbody>
          @for (e of rows(); track e.id) { <tr><td class="muted small">{{ ago(e.at) }}</td><td><span class="dot" [class]="'dot ' + e.actor_kind"></span>{{ e.actor }}</td><td>{{ e.summary }} @if (e.run_id) { <a class="small" [routerLink]="'/runs/' + e.run_id">run</a> }</td><td><span class="chip mono">{{ e.kind }}</span></td></tr> }
        </tbody></table></div>
      }
    </div>`,
  styles: [`
    .filters { display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 16px; } .seg { display: inline-flex; background: var(--sunk); border-radius: 0; padding: 3px; } .seg button { height: 28px; padding: 0 11px; border: none; background: none; border-radius: 0; color: var(--ink-2); font: 500 12.5px var(--sans); cursor: pointer; } .seg button.on { background: var(--surface); color: var(--ink); box-shadow: var(--shadow); }
    .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 8px; background: var(--ink-3); } .dot.person { background: var(--amber); } .dot.agent { background: var(--violet); } .dot.system { background: var(--blue); }
  `],
})
export class RecordPage {
  private readonly api = inject(Api); private readonly toasts = inject(Toasts);
  readonly who = WHO; readonly what = WHAT; readonly actor = signal(''); readonly kind = signal(''); readonly rows = signal<Ev[] | null>(null);
  constructor() { void this.load(); }
  async load() { try { this.rows.set((await this.api.get<{ events: Ev[] }>('/api/record', { actor_kind: this.actor(), kind: this.kind(), limit: 300 })).events); } catch (e) { this.rows.set([]); this.toasts.bad(Api.say(e, 'The record could not be loaded.')); } }
  ago(s: string) { return when(s); }
}
