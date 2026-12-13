import { ChangeDetectionStrategy, Component, computed, effect, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { LucideAngularModule } from 'lucide-angular';
import { Api } from '../core/api';
import { pct, usd, when } from '../core/format';
import { Pulse } from '../core/pulse';
import { Toasts } from '../core/toast';
import { Approval } from '../core/types';
import { look, tone } from '../ui/icons';
import { OutputView } from '../ui/output';

/** One decision, with its evidence. The page answers four questions before it offers a button: what was the agent asked, what did it produce,
    what may it touch, and what happens if this is wrong. The approver may edit written work before approving it. */
@Component({
  selector: 'st-approval',
  imports: [FormsModule, RouterLink, LucideAngularModule, OutputView],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (ap(); as a) {
      <div class="page wide" data-testid="page-approval">
        <a class="back" routerLink="/inbox"><lucide-icon name="arrow-left" [size]="14" /> Inbox</a>
        <div class="page-head"><div class="grow"><div class="eyebrow">Approval · {{ a.workflow }}</div><h1>{{ a.title }}</h1>@if (a.question) { <p class="lead">{{ a.question }}</p> }
          <div class="row meta"><a [routerLink]="'/runs/' + a.run_id">Run: {{ a.run_title }}</a><span class="muted">· started by {{ a.started_by || 'the platform (an alert or a schedule)' }}</span><span class="muted">· asked {{ ago(a.created_at) }}</span>
            @if (a.overdue) { <span class="chip red">overdue</span> } @if (a.evidence?.four_eyes) { <span class="chip">four eyes</span> }</div></div></div>

        @if (a.status !== 'pending') {
          <div class="card pad verdict" [class]="'card pad verdict ' + a.status" data-testid="verdict">
            <lucide-icon [name]="a.status === 'approved' ? 'circle-check' : a.status === 'auto' ? 'gauge' : a.status === 'changes' ? 'rotate-ccw' : 'circle-x'" [size]="20" />
            <div class="grow"><strong>{{ a.status === 'approved' ? 'Approved' + (a.edited ? ' with edits' : '') : a.status === 'auto' ? 'Passed on the agent\\'s record' : a.status === 'changes' ? 'Sent back' : 'Rejected' }}</strong>
              <span class="muted"> {{ a.decided_by ? 'by ' + a.decided_by : '' }} · {{ ago(a.decided_at || a.created_at) }}</span>@if (a.note) { <p style="margin-top: 4px">{{ a.note }}</p> }</div>
          </div>
        }

        <div class="cols">
          <div class="main">
            @if (a.evidence; as ev) {
              <section class="card">
                <header class="chead"><span class="kicon" [style.color]="toneOf('agent.task')"><lucide-icon name="bot" [size]="16" /></span>
                  <div class="grow"><div class="eyebrow" style="margin: 0">The work</div><strong>{{ ev.subject.label }}</strong><span class="muted">&nbsp; {{ ev.subject.agent ? 'by ' + ev.subject.agent : '' }}{{ ev.subject.attempt && ev.subject.attempt > 1 ? ' · attempt ' + ev.subject.attempt : '' }}</span></div>
                  @if (canEdit() && !editing()) { <button type="button" class="btn sm" (click)="startEdit()" data-testid="edit-work"><lucide-icon name="pencil" [size]="13" /> Edit before approving</button> }
                  @if (editing()) { <button type="button" class="btn sm quiet" (click)="editing.set(false)">Discard edit</button> }
                </header>
                <div class="cbody">
                  @if (editing()) { <textarea class="input mono" rows="18" [(ngModel)]="edited" data-testid="edit-text"></textarea><p class="hint" style="margin-top: 6px">Your version is what continues downstream. The agent's original stays on its step and in the record, and this counts as an edit in its track record.</p> }
                  @else { <st-output [out]="ev.subject.output" /> }
                </div>
                <button type="button" class="disclose" (click)="showAsked.set(!showAsked())"><lucide-icon [name]="showAsked() ? 'chevron-down' : 'chevron-right'" [size]="14" /> What the agent was asked</button>
                @if (showAsked()) { <div class="asked" data-testid="asked"><pre>{{ asked() }}</pre></div> }
              </section>
              @for (c of ev.context; track c.node_id) {
                <section class="card">
                  <header class="chead"><span class="kicon" [style.color]="toneOf(c.kind)"><lucide-icon [name]="iconOf(c.kind)" [size]="16" /></span><div class="grow"><div class="eyebrow" style="margin: 0">Also consider</div><strong>{{ c.label }}</strong></div></header>
                  <div class="cbody"><st-output [out]="c.output" [clamp]="!open()[c.node_id]" />@if (isLong(c.output)) { <button type="button" class="btn quiet sm" style="margin-top: 6px" (click)="toggle(c.node_id)">{{ open()[c.node_id] ? 'Show less' : 'Show all' }}</button> }</div>
                </section>
              }
            }
          </div>
          <aside class="side">
            @if (a.evidence; as ev) {
              <section class="card pad">
                <div class="eyebrow">May touch</div>
                @if (!ev.scopes.length) { <p class="muted small">Nothing declared.</p> }
                <div class="scopes">@for (s of ev.scopes; track s) { <span class="chip mono">{{ s }}</span> }</div>
                <div class="eyebrow" style="margin-top: 18px">If this is wrong</div>
                <p class="small" data-testid="if-wrong">{{ ev.if_wrong || 'Not stated on this gate.' }}</p>
                <div class="eyebrow" style="margin-top: 18px">Cost so far</div><p class="mono">{{ money(ev.cost_usd) }}</p>
              </section>
              @if (a.track_record; as t) {
                <section class="card pad" data-testid="track-record">
                  <div class="eyebrow">{{ a.agent }} on {{ t.task }}</div>
                  <div class="rate"><span class="big">{{ pc(t.first_pass_rate) }}</span><span class="muted small">approved with no edits<br />({{ t.approved_unchanged }} of {{ t.decided }} decisions)</span></div>
                  <div class="bars"><span class="b ok" [style.flex]="t.approved_unchanged" title="approved unchanged"></span><span class="b edit" [style.flex]="t.approved_edited" title="approved with edits"></span><span class="b sent" [style.flex]="t.sent_back" title="sent back"></span><span class="b no" [style.flex]="t.rejected" title="rejected"></span></div>
                  <p class="muted small" style="margin-top: 8px">{{ t.approved_edited }} edited · {{ t.sent_back }} sent back · {{ t.rejected }} rejected · {{ t.streak }} in a row unchanged</p>
                  @if (a.agent_id) { <a class="small" [routerLink]="'/agents/' + a.agent_id">Full record</a> }
                </section>
              }
            }
            @if (a.status === 'pending') {
              <section class="card pad decide" data-testid="decide">
                <div class="eyebrow">Your decision</div>
                @if (a.can_decide) {
                  <textarea class="input" rows="3" [(ngModel)]="note" placeholder="A note. Required to send back or reject; it goes to the agent and onto the record." data-testid="decision-note"></textarea>
                  <button type="button" class="btn primary" [disabled]="busy()" (click)="decide('approve')" data-testid="approve"><lucide-icon name="check" [size]="15" /> {{ editing() ? 'Approve my edited version' : 'Approve' }}</button>
                  <div class="row"><button type="button" class="btn grow" [disabled]="busy() || editing()" (click)="decide('changes')" data-testid="send-back"><lucide-icon name="rotate-ccw" [size]="14" /> Send back</button><button type="button" class="btn danger grow" [disabled]="busy() || editing()" (click)="decide('reject')" data-testid="reject"><lucide-icon name="x" [size]="14" /> Reject</button></div>
                } @else { <p class="small" data-testid="cannot-decide"><lucide-icon name="ban" [size]="13" /> {{ a.cannot_decide_reason }}</p> }
              </section>
            }
          </aside>
        </div>
      </div>
    } @else { <div class="page"><div class="empty">Loading…</div></div> }`,
  styles: [`
    .back { display: inline-flex; align-items: center; gap: 6px; color: var(--ink-3); font-size: 13px; margin-bottom: 14px; } .meta { margin-top: 12px; font-size: 13px; flex-wrap: wrap; }
    .verdict { display: flex; gap: 12px; align-items: flex-start; margin-bottom: 20px; border-left: 4px solid var(--line-2); } .verdict.approved { border-left-color: var(--green); } .verdict.approved lucide-icon { color: var(--green); } .verdict.auto { border-left-color: var(--violet); } .verdict.auto lucide-icon { color: var(--violet); } .verdict.changes { border-left-color: var(--amber); } .verdict.changes lucide-icon { color: var(--amber); } .verdict.rejected { border-left-color: var(--red); } .verdict.rejected lucide-icon { color: var(--red); }
    .cols { display: grid; grid-template-columns: minmax(0, 1fr) 340px; gap: 20px; align-items: start; } .main, .side { display: flex; flex-direction: column; gap: 16px; } .side { position: sticky; top: 20px; }
    .chead { display: flex; align-items: center; gap: 12px; padding: 14px 18px; border-bottom: 1px solid var(--line); } .kicon { width: 32px; height: 32px; border-radius: 0; background: var(--sunk); display: inline-flex; align-items: center; justify-content: center; } .cbody { padding: 18px; }
    .disclose { display: flex; align-items: center; gap: 6px; width: 100%; padding: 10px 18px; border: none; border-top: 1px solid var(--line); background: none; color: var(--ink-2); font: 500 13px var(--sans); cursor: pointer; text-align: left; } .asked { padding: 0 18px 16px; } .asked pre { background: var(--sunk); border-radius: 0; padding: 12px; font-size: 12px; max-height: 300px; overflow: auto; }
    .scopes { display: flex; flex-wrap: wrap; gap: 6px; } .rate { display: flex; align-items: center; gap: 12px; } .big { font-family: var(--serif); font-size: 34px; font-weight: 600; line-height: 1; }
    .bars { display: flex; gap: 2px; height: 8px; margin-top: 12px; border-radius: 0; overflow: hidden; background: var(--sunk); } .b.ok { background: var(--green); } .b.edit { background: var(--blue); } .b.sent { background: var(--amber); } .b.no { background: var(--red); }
    .decide { display: flex; flex-direction: column; gap: 10px; border-top: 4px solid var(--amber); } .decide .eyebrow { margin: 0; }
  `],
})
export class ApprovalPage {
  readonly id = input.required<string>();
  private readonly api = inject(Api); private readonly router = inject(Router); private readonly toasts = inject(Toasts); private readonly pulse = inject(Pulse);
  readonly ap = signal<Approval | null>(null); readonly busy = signal(false); readonly editing = signal(false); readonly showAsked = signal(false); readonly open = signal<Record<string, boolean>>({});
  note = ''; edited = '';
  readonly canEdit = computed(() => { const a = this.ap(); return !!a && a.status === 'pending' && !!a.can_decide && typeof a.evidence?.subject.output?.text === 'string' && !('diff' in (a.evidence?.subject.output ?? {})); });
  readonly asked = computed(() => { const i = this.ap()?.evidence?.subject.input ?? {}; return String(i['prompt'] ?? i['instruction'] ?? JSON.stringify(i, null, 2)); });
  constructor() { effect(() => { void this.load(this.id()); }); }
  async load(id: string) { try { this.ap.set(await this.api.get<Approval>(`/api/approvals/${id}`)); } catch (e) { this.toasts.bad(Api.say(e, 'That approval could not be loaded.')); void this.router.navigateByUrl('/inbox'); } }
  startEdit() { this.edited = String(this.ap()?.evidence?.subject.output?.text ?? ''); this.editing.set(true); }
  toggle(id: string) { this.open.update((o) => ({ ...o, [id]: !o[id] })); }
  isLong(o: Record<string, unknown>) { return String(o['text'] ?? '').length > 600 && !('diff' in o); }
  async decide(decision: 'approve' | 'changes' | 'reject') {
    const a = this.ap(); if (!a) return;
    this.busy.set(true);
    try {
      await this.api.post(`/api/approvals/${a.id}/decide`, { decision, note: this.note || null, edited_text: decision === 'approve' && this.editing() ? this.edited : null });
      this.toasts.ok(decision === 'approve' ? 'Approved — the run carries on.' : decision === 'changes' ? 'Sent back to the agent with your note.' : 'Rejected.');
      void this.pulse.refresh();
      const next = (await this.api.get<{ approvals: Approval[] }>('/api/approvals')).approvals.find((x) => x.can_decide);
      if (next && next.run_id === a.run_id) void this.router.navigateByUrl(`/inbox/${next.id}`); else { this.editing.set(false); await this.load(a.id); }
    } catch (e) { this.toasts.bad(Api.say(e, 'The decision was refused.')); }
    finally { this.busy.set(false); }
  }
  ago(s: string) { return when(s); } money(n: number) { return usd(n); } pc(n: number | null) { return pct(n); } iconOf(k: string) { return look(k).icon; } toneOf(k: string) { return tone(look(k).tone); }
}
