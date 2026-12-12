import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { LucideAngularModule } from 'lucide-angular';
import { Api } from '../core/api';
import { Auth } from '../core/auth';
import { STATUS_CHIP, when, word } from '../core/format';
import { Toasts } from '../core/toast';
import { Approval } from '../core/types';

/** The inbox: every gate waiting for a person, yours first; and what was decided, by whom. */
@Component({
  selector: 'st-inbox',
  imports: [LucideAngularModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="page" data-testid="page-inbox">
      <div class="page-head"><div class="grow"><div class="eyebrow">Inbox</div><h1>Decisions.</h1><p class="lead">Agents prepare; a person decides. Waiting decisions are shown from every workspace you belong to; opening one from another workspace takes you there.</p></div>
        <div class="tabs"><button type="button" [class.on]="scope() === 'waiting'" (click)="set('waiting')" data-testid="inbox-waiting">Waiting</button><button type="button" [class.on]="scope() === 'decided'" (click)="set('decided')" data-testid="inbox-decided">Decided</button></div></div>
      @if (!rows()) { <div class="empty">Loading…</div> }
      @else if (!rows()!.length) { <div class="card empty"><h3>{{ scope() === 'waiting' ? 'Nothing is waiting.' : 'Nothing has been decided yet.' }}</h3><p>{{ scope() === 'waiting' ? 'When a run reaches a gate, it appears here.' : '' }}</p></div> }
      @else {
        <div class="list" data-testid="inbox-list">
          @for (a of rows(); track a.id) {
            <a class="card item" [href]="'/inbox/' + a.id" (click)="open($event, a)" [class.mine]="a.can_decide" data-testid="inbox-item">
              <span class="who" [class.agent]="!!a.agent"><lucide-icon [name]="a.agent ? 'bot' : 'hand'" [size]="16" /></span>
              <div class="grow"><div class="t truncate">{{ a.title }}</div><div class="muted small truncate">{{ a.agent ? a.agent + ' · ' + a.task : 'No agent' }} · {{ a.workflow }}</div></div>
              @if (a.workspace && a.workspace_id !== auth.wsId()) { <span class="chip blue" data-testid="inbox-elsewhere"><lucide-icon name="folder-open" [size]="11" /> {{ a.workspace }}</span> }
              @if (a.status === 'pending') { @if (a.overdue) { <span class="chip red">overdue</span> } @if (a.can_decide) { <span class="chip amber">yours to decide</span> } @else { <span class="chip">needs {{ a.required_role }}</span> } }
              @else { <span class="chip" [class]="'chip ' + chip(a.status)">{{ w(a.status) }}{{ a.edited ? ' · edited' : '' }}</span><span class="muted small">{{ a.decided_by || 'on record' }}</span> }
              <span class="muted small ago">{{ ago(a.status === 'pending' ? a.created_at : a.decided_at || a.created_at) }}</span>
              <lucide-icon name="chevron-right" [size]="16" class="muted" />
            </a>
          }
        </div>
      }
    </div>`,
  styles: [`
    .tabs { display: inline-flex; background: var(--sunk); border-radius: 0; padding: 3px; } .tabs button { height: 30px; padding: 0 14px; border: none; background: none; border-radius: 0; color: var(--ink-2); font: 500 13px var(--sans); cursor: pointer; } .tabs button.on { background: var(--surface); color: var(--ink); box-shadow: var(--shadow); }
    .list { display: flex; flex-direction: column; gap: 10px; } .item { display: flex; align-items: center; gap: 14px; padding: 14px 16px; color: var(--ink); } .item:hover { text-decoration: none; border-color: var(--line-2); } .item.mine { border-left: 4px solid var(--amber); }
    .who { width: 34px; height: 34px; border-radius: 0; background: var(--amber-soft); color: var(--amber); display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; } .who.agent { background: var(--violet-soft); color: var(--violet); } .t { font-weight: 600; font-size: 14.5px; } .ago { width: 92px; text-align: right; }
  `],
})
export class Inbox {
  readonly auth = inject(Auth); private readonly api = inject(Api); private readonly toasts = inject(Toasts); private readonly router = inject(Router);
  readonly scope = signal<'waiting' | 'decided'>('waiting'); readonly rows = signal<Approval[] | null>(null);
  constructor() { void this.load(); }
  set(s: 'waiting' | 'decided') { this.scope.set(s); void this.load(); }
  async load() {
    this.rows.set(null);
    try {
      // waiting: every workspace the person is in, theirs to decide first; decided: this workspace's history
      if (this.scope() === 'waiting') this.rows.set((await this.api.get<{ approvals: Approval[] }>('/api/inbox')).approvals);
      else this.rows.set((await this.api.get<{ approvals: Approval[] }>('/api/approvals', { scope: 'decided' })).approvals);
    } catch (e) { this.rows.set([]); this.toasts.bad(Api.say(e, 'The inbox could not be loaded.')); }
  }
  open(ev: Event, a: Approval) { ev.preventDefault(); if (a.workspace_id && a.workspace_id !== this.auth.wsId()) this.auth.choose(a.workspace_id, `/inbox/${a.id}`); else void this.router.navigateByUrl(`/inbox/${a.id}`); }
  ago(s: string) { return when(s); } chip(s: string) { return STATUS_CHIP[s] ?? ''; } w(s: string) { return word(s); }
}
