import { ChangeDetectionStrategy, Component, DestroyRef, computed, effect, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { LucideAngularModule } from 'lucide-angular';
import { Api } from '../core/api';
import { STATUS_CHIP, clock, runWord, usd, when, word } from '../core/format';
import { Toasts } from '../core/toast';
import { Approval, Run, Step } from '../core/types';
import { look, tone, toneSoft } from '../ui/icons';
import { OutputView } from '../ui/output';

/** One run, replayable: every step in the order it happened, what went in, what came out, what it cost, and the record beside it. */
@Component({
  selector: 'st-run', imports: [FormsModule, RouterLink, LucideAngularModule, OutputView], changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (run(); as r) {
      <div class="page wide" data-testid="page-run">
        <a class="back" routerLink="/runs"><lucide-icon name="arrow-left" [size]="14" /> Runs</a>
        <div class="page-head"><div class="grow"><div class="eyebrow">Run · <a [routerLink]="'/workflows/' + r.workflow_id">{{ r.workflow }}</a> v{{ r.workflow_version }}</div><h1>{{ r.title }}</h1>
          <div class="row meta"><span class="chip" [class]="'chip ' + chip(r.status)" data-testid="run-status">{{ rw(r) }}</span><span class="muted">{{ r.started_by ? 'started by ' + r.started_by : r.trigger === 'webhook' ? 'started by an incoming alert' : r.trigger === 'schedule' ? 'started on schedule' : 'started by the platform' }} · {{ ago(r.created_at) }}</span>@if (r.repeats) { <span class="chip amber" data-testid="run-repeats">the same alert arrived {{ r.repeats }} more time{{ r.repeats === 1 ? '' : 's' }}</span> }<span class="muted">· cost <span class="mono">{{ money(r.cost_usd) }}</span></span></div>
          @if (r.error) { <p class="err">{{ r.error }}</p> }</div>
          @if (live()) { <button type="button" class="btn danger" (click)="cancel()" data-testid="run-cancel"><lucide-icon name="x" [size]="14" /> Cancel run</button> }
        </div>
        @for (a of pending(); track a.id) {
          <a class="card pad gate" [routerLink]="'/inbox/' + a.id" data-testid="run-gate"><lucide-icon name="hand" [size]="18" /><div class="grow"><strong>Waiting on a person: {{ a.title }}</strong><div class="muted small">Needs the {{ a.required_role }} role{{ a.overdue ? ' · overdue' : '' }}</div></div><span class="btn warn sm">Open the decision</span></a>
        }
        @for (s of onGitHub(); track s.id) {
          <div class="card pad gate hub" data-testid="run-github"><lucide-icon name="loader-circle" [size]="18" class="spin" /><div class="grow"><strong>Waiting on GitHub: {{ s.label }}</strong><div class="muted small">{{ s.kind === 'agent.external' ? 'The workflow of the coding agent is running. Its pull request is taken when the workflow ends.' : s.kind === 'github.checks' ? 'The checks on the pull request have not all finished.' : 'The workflow has not finished.' }} Looked at again every few seconds.</div></div></div>
        }
        @for (s of waitEvents(); track s.id) {
          <div class="card pad gate"><lucide-icon name="hourglass" [size]="18" /><div class="grow"><strong>Waiting for the event “{{ s.wait_event }}”</strong><div class="muted small">A connected system sends it; a person may send it by hand.</div></div><button type="button" class="btn sm" (click)="send(s.wait_event!)">Send it now</button></div>
        }
        <div class="cols">
          <div>
            <div class="section-title" style="margin-top: 0">Steps</div>
            <div class="steps" data-testid="run-steps">
              @for (s of r.steps; track s.id) {
                <div class="card step" [class.open]="open() === s.id">
                  <button type="button" class="shead" (click)="open.set(open() === s.id ? null : s.id)">
                    <span class="kicon" [style.color]="toneOf(s.kind)" [style.background]="softOf(s.kind)"><lucide-icon [name]="iconOf(s.kind)" [size]="15" /></span>
                    <span class="grow"><strong>{{ s.label }}</strong>@if (s.attempt > 1) { <span class="muted small"> · attempt {{ s.attempt }}</span> }<span class="muted small sub">{{ s.agent ? s.agent + ' · ' : '' }}{{ at(s.started_at) }}{{ s.handle ? ' → ' + s.handle : '' }}</span></span>
                    @if (s.cost_usd) { <span class="mono muted">{{ money(s.cost_usd) }}</span> }
                    <span class="chip" [class]="'chip ' + (onHub(s) ? 'blue' : chip(stepStatus(s)))">{{ sw(s) }}</span>
                    <lucide-icon [name]="open() === s.id ? 'chevron-down' : 'chevron-right'" [size]="15" class="muted" />
                  </button>
                  @if (open() === s.id) {
                    <div class="sbody">
                      @if (s.error) { <p class="err">{{ s.error }}</p> }
                      @if (hasOut(s)) { <div class="eyebrow">Output</div><st-output [out]="s.output" /> }
                      <div class="eyebrow" style="margin-top: 14px">Input</div><pre class="io">{{ json(s.input) }}</pre>
                      @if (s.tokens_in || s.tokens_out) { <p class="muted small" style="margin-top: 8px">{{ s.tokens_in }} tokens in · {{ s.tokens_out }} out</p> }
                    </div>
                  }
                </div>
              }
            </div>
            <div class="section-title">Inputs</div>
            <div class="card pad"><pre class="io plain">{{ json(r.inputs) }}</pre></div>
          </div>
          <aside>
            <div class="section-title" style="margin-top: 0">Record</div>
            <div class="card trail" data-testid="run-record">
              @for (e of r.events; track e.id) {
                <div class="ev"><span class="dot" [class]="'dot ' + e.actor_kind"></span><div class="grow"><div>{{ e.summary }}</div><div class="muted small">{{ e.actor }} · {{ at(e.at) }}</div></div></div>
              }
            </div>
          </aside>
        </div>
      </div>
    } @else { <div class="page"><div class="empty">Loading…</div></div> }`,
  styles: [`
    .back { display: inline-flex; align-items: center; gap: 6px; color: var(--ink-3); font-size: 13px; margin-bottom: 14px; } .meta { margin-top: 12px; font-size: 13px; flex-wrap: wrap; } .err { color: var(--red); margin-top: 8px; }
    .gate { display: flex; align-items: center; gap: 14px; margin-bottom: 14px; border-left: 4px solid var(--amber); color: var(--ink); } .gate:hover { text-decoration: none; } .gate > lucide-icon { color: var(--amber); } .gate.hub { border-left-color: var(--blue); } .gate.hub > lucide-icon { color: var(--blue); }
    .cols { display: grid; grid-template-columns: minmax(0, 1fr) 380px; gap: 24px; align-items: start; margin-top: 8px; }
    .steps { display: flex; flex-direction: column; gap: 8px; } .shead { display: flex; align-items: center; gap: 12px; width: 100%; padding: 12px 14px; border: none; background: none; color: var(--ink); font: 14px var(--sans); text-align: left; cursor: pointer; }
    .kicon { width: 30px; height: 30px; border-radius: 0; display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; } .sub { display: block; }
    .sbody { padding: 4px 16px 16px 56px; } .io { background: var(--sunk); border-radius: 0; padding: 10px 12px; font-size: 12px; max-height: 260px; overflow: auto; } .io.plain { background: none; padding: 0; }
    .trail { padding: 6px 0; max-height: 78vh; overflow: auto; } .ev { display: flex; gap: 10px; padding: 9px 16px; font-size: 13px; } .dot { width: 8px; height: 8px; border-radius: 50%; margin-top: 6px; flex-shrink: 0; background: var(--ink-3); } .dot.person { background: var(--amber); } .dot.agent { background: var(--violet); } .dot.system { background: var(--blue); }
  `],
})
export class RunPage {
  readonly id = input.required<string>();
  private readonly api = inject(Api); private readonly toasts = inject(Toasts);
  readonly run = signal<Run | null>(null); readonly open = signal<string | null>(null);
  readonly live = computed(() => ['running', 'waiting'].includes(this.run()?.status ?? ''));
  readonly pending = computed<Approval[]>(() => (this.run()?.approvals ?? []).filter((a) => a.status === 'pending'));
  readonly onGitHub = computed<Step[]>(() => (this.run()?.steps ?? []).filter((s) => s.status === 'waiting' && (s.wait_event ?? '').startsWith('poll:')));
  readonly waitEvents = computed<Step[]>(() => (this.run()?.steps ?? []).filter((s) => s.status === 'waiting' && s.kind === 'control.wait'));
  constructor() {
    effect(() => { void this.load(this.id()); });
    const t = setInterval(() => { if (this.live()) void this.load(this.id()); }, 2500);
    inject(DestroyRef).onDestroy(() => clearInterval(t));
  }
  async load(id: string) { try { this.run.set(await this.api.get<Run>(`/api/runs/${id}`)); } catch (e) { this.toasts.bad(Api.say(e, 'That run could not be loaded.')); } }
  async cancel() { try { await this.api.post(`/api/runs/${this.id()}/cancel`); this.toasts.ok('The run was cancelled.'); await this.load(this.id()); } catch (e) { this.toasts.bad(Api.say(e, 'The run could not be cancelled.')); } }
  async send(name: string) { try { await this.api.post(`/api/runs/${this.id()}/events`, { name }); await this.load(this.id()); } catch (e) { this.toasts.bad(Api.say(e, 'The event was refused.')); } }
  onHub(s: Step) { return s.status === 'waiting' && (s.wait_event ?? '').startsWith('poll:'); }
  rw(r: Run) { return runWord(r); }
  sw(s: Step) { const st = this.stepStatus(s); return st === 'waiting' && (s.wait_event ?? '').startsWith('poll:') ? 'waiting on GitHub' : st === 'waiting' && s.kind === 'control.wait' ? 'waiting for an event' : word(st); }
  stepStatus(s: Step) { if (s.status === 'succeeded' && s.handle === 'failed') return 'failed';   // a check that ran and found a failure
    return s.kind === 'human.approval' && s.status === 'succeeded' && s.handle ? (s.handle === 'approved' ? (s.output['auto'] ? 'auto' : 'approved') : s.handle) : s.status; }
  hasOut(s: Step) { return Object.keys(s.output ?? {}).filter((k) => k !== 'poll').length > 0; }
  json(o: unknown) { return JSON.stringify(o ?? {}, null, 2); }
  ago(s: string) { return when(s); } at(s: string) { return clock(s); } chip(s: string) { return STATUS_CHIP[s] ?? ''; } w(s: string) { return word(s); } money(n: number) { return usd(n); }
  iconOf(k: string) { return look(k).icon; } toneOf(k: string) { return tone(look(k).tone); } softOf(k: string) { return toneSoft(look(k).tone); }
}
