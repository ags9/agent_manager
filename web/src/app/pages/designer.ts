import { ChangeDetectionStrategy, Component, ElementRef, computed, effect, inject, input, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { LucideAngularModule } from 'lucide-angular';
import { Api } from '../core/api';
import { Auth } from '../core/auth';
import { Toasts } from '../core/toast';
import { Agent, Field, Kind, Registry, Run, WfEdge, WfNode, Workflow } from '../core/types';
import { look, tone, toneSoft } from '../ui/icons';

// One geometry, used by the node boxes and by the wires, so a wire always meets its port.
const W = 236, HEAD = 50, ROW = 24, FOOT = 8;
interface StartInput { name: string; label: string; type: string; required?: boolean }
interface Wire { id: string; d: string; head: string; cls: string; label: string; lx: number; ly: number }
const WARN = ['changes', 'else'], BAD = ['rejected', 'failed'];

/** The designer. The palette and the panel are drawn from the registry the engine itself runs on, so the canvas cannot offer a step the engine does not know. */
@Component({
  selector: 'st-designer', imports: [FormsModule, RouterLink, LucideAngularModule], changeDetection: ChangeDetectionStrategy.OnPush,
  host: { '(document:keydown)': 'key($event)' },
  template: `
    @if (wf(); as w) {
      <div class="designer" data-testid="page-designer">
        <header class="bar">
          <a class="btn quiet sm" routerLink="/workflows" title="Workflows"><lucide-icon name="arrow-left" [size]="15" /></a>
          <input class="name" [ngModel]="name()" (ngModelChange)="name.set($event); dirty.set(true)" [disabled]="!can" aria-label="Workflow name" data-testid="wf-name" />
          <span class="chip" [class.green]="w.status === 'ready' && !dirty()" data-testid="wf-status">{{ dirty() ? 'unsaved changes' : w.status }}</span>
          <span class="muted small">v{{ w.version }}</span>
          @if (w.trigger === 'schedule' && w.status === 'ready' && !dirty()) { <span class="chip blue" data-testid="wf-trigger"><lucide-icon name="clock" [size]="11" /> runs itself every {{ w.every_minutes }} min</span> }
          @if (w.trigger === 'webhook' && w.status === 'ready' && !dirty()) { <span class="chip blue" data-testid="wf-trigger"><lucide-icon name="webhook" [size]="11" /> starts on an alert</span> }
          <span class="grow"></span>
          @if (w.issues.length && !dirty()) { <button type="button" class="btn sm issuesbtn" (click)="pick(null)" data-testid="wf-issues"><lucide-icon name="triangle-alert" [size]="13" /> {{ w.issues.length }} to settle</button> }
          @if (can) { <button type="button" class="btn" [disabled]="!dirty() || saving()" (click)="save()" data-testid="wf-save"><lucide-icon name="save" [size]="14" /> Save</button> }
          <button type="button" class="btn primary" [disabled]="dirty() || w.status !== 'ready' || !!auth.workspace()?.archived" [title]="auth.workspace()?.archived ? 'This workspace is archived' : dirty() ? 'Save first' : w.status !== 'ready' ? 'Settle the issues first' : ''" (click)="openStart()" data-testid="wf-run"><lucide-icon name="play" [size]="14" /> {{ w.trigger && w.trigger !== 'manual' ? 'Try a run by hand' : 'Start a run' }}</button>
        </header>
        <div class="work">
          @if (can) {
            <aside class="palette" data-testid="palette">
              @for (c of reg()?.categories; track c.id) {
                <div class="eyebrow" [style.color]="catTone(c.id)">{{ c.label }}</div>
                @for (k of kindsIn(c.id); track k.key) {
                  <button type="button" class="pal" (click)="add(k.key)" [title]="k.kind.description" [attr.data-testid]="'pal-' + k.key">
                    <span class="kicon" [style.color]="toneOf(k.key)"><lucide-icon [name]="iconOf(k.key)" [size]="15" /></span>{{ k.kind.label }}</button>
                }
              }
            </aside>
          }
          <div class="canvas" #canvas (pointerdown)="panStart($event)" (pointermove)="move($event)" (pointerup)="up($event)" (pointerleave)="up($event)" (wheel)="wheel($event)" data-testid="canvas">
            <div class="world" [style.transform]="'translate(' + pan().x + 'px,' + pan().y + 'px) scale(' + zoom() + ')'">
              <svg class="wires" width="1" height="1" data-testid="wires">
                @for (e of wires(); track e.id) {
                  <g [class]="'wire ' + e.cls" [class.sel]="selEdge() === e.id" (pointerdown)="pickEdge($event, e.id)" data-testid="wire">
                    <path class="hit" [attr.d]="e.d" /><path class="line" [attr.d]="e.d" /><polygon class="head" [attr.points]="e.head" />
                    @if (e.label) { <text [attr.x]="e.lx" [attr.y]="e.ly">{{ e.label }}</text> }
                  </g>
                }
                @if (link(); as l) { <path class="ghost" [attr.d]="l" /> }
              </svg>
              @for (n of nodes(); track n.id) {
                <div class="node" [class.sel]="sel() === n.id" [class.bad]="issueNodes().has(n.id)" [style.--tone]="toneOf(n.kind)" [style.left.px]="n.position.x" [style.top.px]="n.position.y" [style.height.px]="height(n)" [attr.data-node]="n.id" (pointerdown)="dragStart($event, n)" data-testid="node">
                  <div class="nhead"><span class="kicon" [style.color]="toneOf(n.kind)"><lucide-icon [name]="iconOf(n.kind)" [size]="16" /></span>
                    <div class="grow"><div class="nlabel truncate">{{ n.label }}</div><div class="nsub truncate">{{ sub(n) }}</div></div></div>
                  @if (!kind(n)?.entry) { <span class="port in"></span> }
                  @for (h of handles(n); track h; let i = $index) {
                    <div class="hrow" [style.top.px]="rowTop(i)"><span class="hname" [class.warn]="isWarn(h)" [class.no]="isBad(h)">{{ handles(n).length > 1 ? h : '' }}</span>
                      <span class="port out" [class.warn]="isWarn(h)" [class.no]="isBad(h)" (pointerdown)="linkStart($event, n, h)" [attr.data-testid]="'port-' + n.id + '-' + h" title="Drag to another step"></span></div>
                  }
                </div>
              }
            </div>
            <div class="zoom"><button type="button" (click)="zoomBy(1.2)" title="Zoom in"><lucide-icon name="zoom-in" [size]="15" /></button><button type="button" (click)="zoomBy(1 / 1.2)" title="Zoom out"><lucide-icon name="zoom-out" [size]="15" /></button><button type="button" (click)="fit()" title="Fit" data-testid="fit"><lucide-icon name="maximize" [size]="15" /></button></div>
            @if (!nodes().length) { <div class="hint0">Pick a step on the left to begin. Every workflow needs a Start.</div> }
          </div>
          <aside class="panel" data-testid="panel">
            @if (node(); as n) {
              <div class="phead"><span class="kicon" [style.color]="toneOf(n.kind)" [style.background]="softOf(n.kind)"><lucide-icon [name]="iconOf(n.kind)" [size]="15" /></span><div class="grow"><strong>{{ kind(n)?.label }}</strong><div class="muted small">{{ kind(n)?.description }}</div></div></div>
              <div class="pbody">
                <div class="field"><label class="label" for="f-label">Label</label><input id="f-label" class="input" [ngModel]="n.label" (ngModelChange)="patch(n.id, 'label', $event)" [disabled]="!can" data-testid="f-label" /></div>
                <div class="ref small">Later steps refer to this one as <code>{{ refOf(n) }}</code></div>
                @if (n.kind === 'trigger.webhook') {
                  <div class="hook" data-testid="hook">
                    <span class="label">This workflow's address</span>
                    @if (w.hook && !dirty()) {
                      <code class="addr" data-testid="hook-address">{{ origin + w.hook }}</code>
                      <button type="button" class="btn sm" style="align-self: flex-start" (click)="copy(origin + w.hook)"><lucide-icon name="copy" [size]="12" /> Copy</button>
                      <span class="hint">Another system starts a run by sending a POST with a JSON body here. The token in the address is the key: treat the address as a secret.</span>
                    } @else { <span class="hint">{{ can ? 'Save the workflow to get its address.' : 'Shown to leads, admins and owners.' }}</span> }
                  </div>
                }
                @for (f of kind(n)?.fields; track f.key) {
                  <div class="field">
                    @if (f.type !== 'toggle' && f.type !== 'nodes' && f.type !== 'inputs') { <label class="label" [for]="'f-' + f.key">{{ f.label }}{{ f.required ? ' *' : '' }}</label> } @else if (f.type !== 'toggle') { <span class="label">{{ f.label }}</span> }
                    @switch (f.type) {
                      @case ('textarea') { <textarea class="input" rows="5" [id]="'f-' + f.key" [ngModel]="str(n, f)" (ngModelChange)="cfg(n.id, f.key, $event)" [disabled]="!can"></textarea> }
                      @case ('number') { <input class="input" type="number" [id]="'f-' + f.key" [ngModel]="n.config[f.key]" (ngModelChange)="cfg(n.id, f.key, $event)" [disabled]="!can" /> }
                      @case ('select') { <select class="input" [id]="'f-' + f.key" [ngModel]="str(n, f)" (ngModelChange)="cfg(n.id, f.key, $event)" [disabled]="!can">@for (o of f.options; track o) { <option [value]="o">{{ o }}</option> }</select> }
                      @case ('toggle') { <label class="check"><input type="checkbox" [ngModel]="!!n.config[f.key]" (ngModelChange)="cfg(n.id, f.key, $event)" [disabled]="!can" /> {{ f.label }}</label> }
                      @case ('agent') { <select class="input" [id]="'f-' + f.key" [ngModel]="str(n, f)" (ngModelChange)="cfg(n.id, f.key, $event)" [disabled]="!can" [attr.data-testid]="'f-' + f.key"><option value="">Pick an agent</option>@for (a of agentsOf(f); track a.id) { <option [value]="a.id">{{ a.name }}</option> }</select> }
                      @case ('node') { <select class="input" [id]="'f-' + f.key" [ngModel]="str(n, f)" (ngModelChange)="cfg(n.id, f.key, $event)" [disabled]="!can"><option value="">Pick a step</option>@for (o of others(n); track o.id) { <option [value]="o.id">{{ o.label }}</option> }</select> }
                      @case ('nodes') { <div class="checks">@for (o of others(n); track o.id) { <label class="check"><input type="checkbox" [checked]="list(n, f).includes(o.id)" (change)="toggleIn(n, f, o.id)" [disabled]="!can" /> {{ o.label }}</label> }</div> }
                      @case ('inputs') {
                        <div class="ins">
                          @for (x of inputsOf(n); track $index; let i = $index) {
                            <div class="in"><input class="input mono" [ngModel]="x.name" (ngModelChange)="setInput(n, i, 'name', $event)" placeholder="name" [attr.aria-label]="'Input ' + (i + 1) + ' name'" [disabled]="!can" /><input class="input" [ngModel]="x.label" (ngModelChange)="setInput(n, i, 'label', $event)" placeholder="Label" [attr.aria-label]="'Input ' + (i + 1) + ' label'" [disabled]="!can" />
                              <select class="input" [ngModel]="x.type" (ngModelChange)="setInput(n, i, 'type', $event)" [attr.aria-label]="'Input ' + (i + 1) + ' type'" [disabled]="!can"><option value="text">one line</option><option value="textarea">long text</option></select>
                              <label class="check" title="Required"><input type="checkbox" [ngModel]="!!x.required" (ngModelChange)="setInput(n, i, 'required', $event)" [disabled]="!can" /> req.</label>
                              @if (can) { <button type="button" class="btn quiet sm" (click)="dropInput(n, i)" title="Remove"><lucide-icon name="x" [size]="13" /></button> }</div>
                          }
                          @if (can) { <button type="button" class="btn sm" (click)="addInput(n)"><lucide-icon name="plus" [size]="13" /> Add an input</button> }
                        </div>
                      }
                      @default { <input class="input" [id]="'f-' + f.key" [ngModel]="str(n, f)" (ngModelChange)="cfg(n.id, f.key, $event)" [disabled]="!can" [attr.data-testid]="'f-' + f.key" /> }
                    }
                    @if (f.help) { <span class="hint">{{ f.help }}</span> }
                  </div>
                }
                @if (can) { <button type="button" class="btn danger sm" style="align-self: flex-start" (click)="remove(n.id)" data-testid="node-remove"><lucide-icon name="trash-2" [size]="13" /> Remove step</button> }
              </div>
            } @else {
              <div class="pbody">
                <div class="field"><label class="label" for="w-desc">What this workflow is for</label><textarea id="w-desc" class="input" rows="4" [ngModel]="desc()" (ngModelChange)="desc.set($event); dirty.set(true)" [disabled]="!can"></textarea></div>
                <div class="eyebrow" style="margin-top: 8px">{{ w.issues.length ? 'To settle before it can run' : 'Ready' }}</div>
                @if (dirty()) { <p class="muted small">Save to check the workflow.</p> }
                @else if (!w.issues.length) { <p class="small"><lucide-icon name="circle-check" [size]="13" style="color: var(--green)" /> Nothing to settle. This workflow can be started.</p> }
                @else { <div class="issues" data-testid="issues">@for (i of w.issues; track $index) { <button type="button" class="issue" (click)="pick(i.node)"><lucide-icon name="triangle-alert" [size]="13" /> <span>{{ i.message }}</span></button> } </div> }
                <div class="eyebrow" style="margin-top: 16px">On the canvas</div>
                <p class="muted small">Drag from a port on a step's right edge to another step to connect them. Select a step or a wire and press Delete to remove it. Drag the background to move; scroll to zoom.</p>
              </div>
            }
          </aside>
        </div>
      </div>
      @if (starting()) {
        <div class="veil" (click)="starting.set(false)" (keydown.escape)="starting.set(false)" tabindex="-1" role="presentation">
          <form class="card pad dialog" (click)="$event.stopPropagation()" (keydown)="$event.stopPropagation()" (ngSubmit)="start()" role="dialog" aria-modal="true" data-testid="start-dialog">
            <h2>Start a run</h2><p class="muted small" style="margin-bottom: 6px">{{ name() }} · version {{ w.version }}</p>
            @for (x of startInputs(); track x.name) {
              <div class="field"><label class="label" [for]="'in-' + x.name">{{ x.label || x.name }}{{ x.required ? ' *' : '' }}</label>
                @if (x.type === 'textarea') { <textarea class="input" rows="5" [id]="'in-' + x.name" [name]="x.name" [ngModel]="given()[x.name]" (ngModelChange)="give(x.name, $event)" [attr.data-testid]="'in-' + x.name"></textarea> }
                @else { <input class="input" [id]="'in-' + x.name" [name]="x.name" [ngModel]="given()[x.name]" (ngModelChange)="give(x.name, $event)" [attr.data-testid]="'in-' + x.name" /> }</div>
            }
            <div class="row" style="justify-content: flex-end; margin-top: 6px"><button type="button" class="btn quiet" (click)="starting.set(false)">Cancel</button><button type="submit" class="btn primary" [disabled]="saving()" data-testid="start-go"><lucide-icon name="play" [size]="14" /> Start</button></div>
          </form>
        </div>
      }
    } @else { <div class="page"><div class="empty">Loading…</div></div> }`,
  styles: [`
    .designer { display: flex; flex-direction: column; height: 100vh; } .bar { display: flex; align-items: center; gap: 10px; height: 56px; padding: 0 16px; border-bottom: 1px solid var(--border-default); background: var(--bg-surface); }
    .name { border: 1px solid transparent; background: none; font: 700 22px var(--font-display); letter-spacing: -0.02em; color: var(--ink); padding: 4px 8px; border-radius: 0; width: 480px; outline: none; } .name:hover:not(:disabled), .name:focus { border-color: var(--line-2); background: var(--surface); }
    .issuesbtn { color: var(--amber); border-color: color-mix(in srgb, var(--amber) 40%, var(--line)); }
    .work { flex: 1; min-height: 0; display: flex; } .palette { width: 216px; flex-shrink: 0; overflow-y: auto; padding: 14px 12px; border-right: 1px solid var(--border-default); background: var(--bg-surface); } .palette .eyebrow { margin: 12px 4px 6px; } .palette .eyebrow:first-child { margin-top: 0; }
    .pal { display: flex; align-items: center; gap: 9px; width: 100%; padding: 4px 6px; border: 1px solid transparent; background: none; color: var(--text-secondary); font: 400 13px var(--sans); cursor: pointer; text-align: left; } .pal:hover { background: var(--bg-card); border-color: var(--border-default); color: var(--text-primary); }
    .kicon { width: 24px; height: 24px; display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; }
    .canvas { flex: 1; min-width: 0; position: relative; overflow: hidden; cursor: grab; touch-action: none; background-color: var(--bg-root); background-image: radial-gradient(circle, var(--border-divider) 1px, transparent 1px); background-size: 22px 22px; }
    .world { position: absolute; left: 0; top: 0; transform-origin: 0 0; } .wires { position: absolute; left: 0; top: 0; overflow: visible; }
    .wire .line { fill: none; stroke: var(--text-dim); stroke-width: 1.8; } .wire .head { fill: var(--text-dim); } .wire .hit { fill: none; stroke: transparent; stroke-width: 14; cursor: pointer; pointer-events: stroke; }
     .wire.warn .line { stroke: var(--amber); stroke-dasharray: 5 4; } .wire.warn .head, .wire.warn text { fill: var(--amber); } .wire.no .line { stroke: var(--red); stroke-dasharray: 5 4; } .wire.no .head, .wire.no text { fill: var(--red); }
    .wire.sel .line { stroke: var(--accent); stroke-width: 2.5; stroke-dasharray: none; } .wire.sel .head { fill: var(--accent); } .ghost { fill: none; stroke: var(--accent); stroke-width: 2; stroke-dasharray: 4 4; }
    .node { position: absolute; width: ${W}px; background: var(--bg-card); border: 1px solid var(--border-default); border-left: 3px solid var(--tone, var(--border-hover)); cursor: default; user-select: none; } .node:hover { border-color: var(--border-hover); border-left-color: var(--tone, var(--border-hover)); } .node.sel { border-color: var(--accent); border-left-color: var(--tone, var(--accent)); box-shadow: var(--shadow-accent); z-index: 2; } .node.bad { border-top-color: var(--status-warning); border-right-color: var(--status-warning); border-bottom-color: var(--status-warning); }
    .nhead { display: flex; align-items: center; gap: 10px; height: ${HEAD}px; padding: 0 12px; cursor: move; } .nlabel { font-weight: 600; font-size: 13px; } .nsub { font-family: var(--font-mono); font-size: 9px; letter-spacing: 0.06em; text-transform: uppercase; color: var(--text-dim); }
    .hrow { position: absolute; right: 0; left: 0; height: ${ROW}px; display: flex; align-items: center; justify-content: flex-end; padding-right: 14px; } .hname { font-family: var(--font-mono); font-size: 9px; color: var(--text-dim); } .hname.warn { color: var(--amber); } .hname.no { color: var(--red); }
    .port { position: absolute; width: 12px; height: 12px; border-radius: 50%; background: var(--bg-card); border: 2px solid var(--border-hover); } .port.in { left: -7px; top: ${HEAD / 2 - 6}px; } .port.out { right: -7px; top: ${ROW / 2 - 6}px; cursor: crosshair; } .port.out:hover { background: var(--accent); border-color: var(--accent); } .port.warn { border-color: var(--amber); } .port.no { border-color: var(--red); }
    .zoom { position: absolute; left: 12px; bottom: 12px; display: flex; flex-direction: column; background: var(--bg-card); border: 1px solid var(--border-default); } .zoom button { width: 28px; height: 28px; border: none; background: none; color: var(--ink-2); cursor: pointer; display: inline-flex; align-items: center; justify-content: center; } .zoom button:hover { background: var(--sunk); }
    .hint0 { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; color: var(--ink-3); pointer-events: none; }
    .panel { width: 360px; flex-shrink: 0; overflow-y: auto; border-left: 1px solid var(--border-default); background: var(--bg-surface); } .phead { display: flex; gap: 12px; padding: 16px; border-bottom: 1px solid var(--line); } .pbody { display: flex; flex-direction: column; gap: 14px; padding: 16px; }
    .hook { display: flex; flex-direction: column; gap: 6px; padding: 10px; border: 1px solid var(--border-default); background: var(--bg-card); } .addr { display: block; padding: 8px; background: var(--input); font-size: 11px; word-break: break-all; user-select: all; }
    .ref { color: var(--ink-3); margin-top: -8px; } .ref code { background: var(--sunk); padding: 1px 5px; border-radius: 0; color: var(--ink-2); } .check { display: flex; align-items: center; gap: 8px; font-size: 13px; cursor: pointer; } .checks { display: flex; flex-direction: column; gap: 5px; max-height: 180px; overflow: auto; }
    .ins { display: flex; flex-direction: column; gap: 8px; } .in { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; padding: 8px; background: var(--bg-card); border: 1px solid var(--border-default); border-radius: 0; align-items: center; } .in .input { height: 30px; font-size: 12.5px; }
    .issues { display: flex; flex-direction: column; gap: 6px; } .issue { display: flex; gap: 8px; align-items: flex-start; padding: 8px 10px; border: 1px solid color-mix(in srgb, var(--amber) 35%, var(--line)); background: var(--amber-soft); color: var(--ink); border-radius: 0; font: 12.5px var(--sans); text-align: left; cursor: pointer; } .issue lucide-icon { color: var(--amber); margin-top: 2px; }
    .veil { position: fixed; inset: 0; background: var(--bg-overlay); display: flex; align-items: center; justify-content: center; z-index: 60; } .dialog { width: 520px; max-height: 86vh; overflow: auto; display: flex; flex-direction: column; gap: 14px; box-shadow: var(--shadow-lg); }
  `],
})
export class Designer {
  readonly id = input.required<string>();
  readonly auth = inject(Auth); private readonly api = inject(Api); private readonly toasts = inject(Toasts); private readonly router = inject(Router);
  private readonly canvas = viewChild<ElementRef<HTMLElement>>('canvas');
  readonly wf = signal<Workflow | null>(null); readonly reg = signal<Registry | null>(null); readonly agents = signal<Agent[]>([]);
  readonly nodes = signal<WfNode[]>([]); readonly edges = signal<WfEdge[]>([]); readonly name = signal(''); readonly desc = signal('');
  readonly sel = signal<string | null>(null); readonly selEdge = signal<string | null>(null); readonly dirty = signal(false); readonly saving = signal(false);
  readonly pan = signal({ x: 40, y: 40 }); readonly zoom = signal(1); readonly link = signal<string | null>(null);
  readonly starting = signal(false); readonly given = signal<Record<string, string>>({});
  private drag: { kind: 'pan' | 'node' | 'link'; id?: string; handle?: string; sx: number; sy: number; ox: number; oy: number; moved: boolean } | null = null;
  private fitted = false;
  get can() { return this.auth.atLeast('lead'); }
  readonly origin = location.origin;
  copy(text: string) { void navigator.clipboard?.writeText(text).then(() => this.toasts.ok('Copied.'), () => this.toasts.info('Select the address and copy it.')); }

  readonly node = computed(() => this.nodes().find((n) => n.id === this.sel()) ?? null);
  readonly issueNodes = computed(() => new Set(this.dirty() ? [] : (this.wf()?.issues ?? []).map((i) => i.node).filter((x): x is string => !!x)));
  readonly startInputs = computed<StartInput[]>(() => { const s = this.nodes().find((n) => this.kind(n)?.entry); return ((s?.config['inputs'] as StartInput[] | undefined) ?? []).filter((x) => x.name); });
  readonly wires = computed<Wire[]>(() => {
    const by = new Map(this.nodes().map((n) => [n.id, n]));
    const out: Wire[] = [];
    for (const e of this.edges()) {
      const s = by.get(e.source), t = by.get(e.target); if (!s || !t) continue;
      const hs = this.handles(s); const h = e.source_handle && hs.includes(e.source_handle) ? e.source_handle : hs[0];
      const hi = Math.max(0, hs.indexOf(h)); const [x1, y1] = this.outAt(s, hi); const x2 = t.position.x - 8, y2 = t.position.y + HEAD / 2;
      const rows = Math.abs(t.position.y - s.position.y) > 100, back = x2 < x1;
      // a wire to another row travels in the gaps between rows and columns; a wire back along its own row loops underneath
      const bend = rows ? (t.position.y > s.position.y ? t.position.y : s.position.y) - 36 - 9 * hi - 5 * (Math.abs(Math.round(s.position.x / 310)) % 4) : Math.max(s.position.y + this.height(s), t.position.y + this.height(t)) + 34 + 10 * hi;
      const d = rows || back ? this.route(x1, y1, x2, y2, bend, 26 + 9 * hi) : this.curve(x1, y1, x2, y2);
      out.push({ id: e.id, d, head: `${x2 - 1},${y2 - 5} ${x2 + 8},${y2} ${x2 - 1},${y2 + 5}`, cls: BAD.includes(h) ? 'no' : WARN.includes(h) ? 'warn' : '', label: '', lx: 0, ly: 0 });
    }
    return out;
  });

  constructor() {
    effect(() => { void this.load(this.id()); });
    effect(() => { if (this.canvas() && this.nodes().length && !this.fitted) { this.fitted = true; queueMicrotask(() => this.fit()); } });
  }
  async load(id: string) {
    try {
      const [w, r, a] = await Promise.all([this.api.get<Workflow>(`/api/workflows/${id}`), this.api.get<Registry>('/api/registry'), this.api.get<{ agents: Agent[] }>('/api/agents')]);
      this.reg.set(r); this.agents.set(a.agents); this.take(w);
    } catch (e) { this.toasts.bad(Api.say(e, 'That workflow could not be loaded.')); void this.router.navigateByUrl('/workflows'); }
  }
  private take(w: Workflow) { this.wf.set(w); this.name.set(w.name); this.desc.set(w.description); this.nodes.set(w.definition.nodes.map((n) => ({ ...n, position: { ...n.position }, config: { ...n.config } }))); this.edges.set(w.definition.edges.map((e) => ({ ...e }))); this.dirty.set(false); }

  // ---- what a step is
  kind(n: WfNode): Kind | undefined { return this.reg()?.kinds[n.kind]; }
  kindsIn(cat: string) { return Object.entries(this.reg()?.kinds ?? {}).filter(([, k]) => k.category === cat).map(([key, kind]) => ({ key, kind })); }
  handles(n: WfNode): string[] { return this.kind(n)?.handles ?? ['out']; }
  height(n: WfNode) { return HEAD + this.handles(n).length * ROW + FOOT; }
  catTone(c: string) { return ({ agent: 'var(--accent-agents)', human: 'var(--status-warning)', system: 'var(--status-info)', notify: 'var(--status-success)', control: 'var(--accent-reports)' } as Record<string, string>)[c] ?? 'var(--status-info)'; }
  rowTop(i: number) { return HEAD + i * ROW; }
  isWarn(h: string) { return WARN.includes(h); } isBad(h: string) { return BAD.includes(h); }
  sub(n: WfNode) {
    const c = n.config;
    if (n.kind.startsWith('agent.')) return this.agents().find((a) => a.id === c['agent_id'])?.name ?? 'No agent picked';
    if (n.kind === 'human.approval') return `${c['role'] ?? 'approver'} decides · ${c['gate'] === 'by_track_record' ? 'by track record' : 'every time'}`;
    if (n.kind === 'trigger.webhook') return 'when another system posts';
    if (n.kind === 'trigger.schedule') return `every ${c['every_minutes'] ?? 15} min`;
    if (n.kind === 'http.check') return String(c['url'] || 'No address yet');
    if (n.kind === 'workspace.digest') return `last ${c['hours'] ?? 12} hours`;
    if (n.kind.startsWith('github.')) return String(c['workflow'] ?? c['repository'] ?? 'GitHub');
    if (n.kind === 'system.action') return String(c['action'] ?? 'No action picked');
    if (n.kind === 'control.wait') return String(c['event'] ?? '');
    if (n.kind === 'notify') return `to ${c['to_role'] ?? 'starter'}`;
    return this.kind(n)?.label ?? '';
  }
  refOf(n: WfNode) { return n.kind.startsWith('trigger.') ? '{{inputs.name}}' : `{{steps.${n.id}.${n.kind === 'agent.external' ? 'pull_request.number' : n.kind === 'human.approval' ? 'note' : 'text'}}}`; }
  iconOf(k: string) { return look(k).icon; } toneOf(k: string) { return tone(look(k).tone); } softOf(k: string) { return toneSoft(look(k).tone); }
  others(n: WfNode) { return this.nodes().filter((o) => o.id !== n.id && !this.kind(o)?.entry); }
  agentsOf(f: Field) { return this.agents().filter((a) => !f.agent_kind || a.kind === f.agent_kind); }
  str(n: WfNode, f: Field) { return String(n.config[f.key] ?? f.default ?? ''); }
  list(n: WfNode, f: Field) { return (n.config[f.key] as string[] | undefined) ?? []; }
  inputsOf(n: WfNode) { return (n.config['inputs'] as StartInput[] | undefined) ?? []; }

  // ---- editing
  private touch() { this.dirty.set(true); }
  patch(id: string, key: 'label', value: string) { this.nodes.update((ns) => ns.map((n) => (n.id === id ? { ...n, [key]: value } : n))); this.touch(); }
  cfg(id: string, key: string, value: unknown) { this.nodes.update((ns) => ns.map((n) => (n.id === id ? { ...n, config: { ...n.config, [key]: value } } : n))); this.touch(); }
  toggleIn(n: WfNode, f: Field, id: string) { const cur = this.list(n, f); this.cfg(n.id, f.key, cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]); }
  addInput(n: WfNode) { this.cfg(n.id, 'inputs', [...this.inputsOf(n), { name: '', label: '', type: 'text', required: false }]); }
  setInput(n: WfNode, i: number, key: keyof StartInput, value: unknown) { this.cfg(n.id, 'inputs', this.inputsOf(n).map((x, j) => (j === i ? { ...x, [key]: value } : x))); }
  dropInput(n: WfNode, i: number) { this.cfg(n.id, 'inputs', this.inputsOf(n).filter((_, j) => j !== i)); }
  add(kindKey: string) {
    const k = this.reg()?.kinds[kindKey]; if (!k) return;
    const base = kindKey.startsWith('trigger.') ? 'start' : kindKey.split('.').pop()!; let id = base, i = 2; const taken = new Set(this.nodes().map((n) => n.id)); while (taken.has(id)) id = `${base}_${i++}`;
    const el = this.canvas()?.nativeElement; const cx = ((el?.clientWidth ?? 800) / 2 - this.pan().x) / this.zoom() - W / 2, cy = ((el?.clientHeight ?? 500) / 2 - this.pan().y) / this.zoom() - 40;
    const config: Record<string, unknown> = {}; for (const f of k.fields) if (f.default !== undefined) config[f.key] = f.default;
    const jitter = (this.nodes().length % 5) * 18;
    this.nodes.update((ns) => [...ns, { id, kind: kindKey, label: k.label, position: { x: Math.round(cx + jitter), y: Math.round(cy + jitter) }, config }]);
    this.sel.set(id); this.selEdge.set(null); this.touch();
  }
  remove(id: string) { this.nodes.update((ns) => ns.filter((n) => n.id !== id)); this.edges.update((es) => es.filter((e) => e.source !== id && e.target !== id)); this.sel.set(null); this.touch(); }
  pick(id: string | null) { this.sel.set(id); this.selEdge.set(null); }
  pickEdge(ev: PointerEvent, id: string) { ev.stopPropagation(); this.selEdge.set(id); this.sel.set(null); }
  key(ev: KeyboardEvent) {
    if (!this.can || this.starting() || (ev.key !== 'Delete' && ev.key !== 'Backspace')) return;
    const t = ev.target as HTMLElement | null; if (t && ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName)) return;
    const e = this.selEdge(); if (e) { this.edges.update((es) => es.filter((x) => x.id !== e)); this.selEdge.set(null); this.touch(); return; }
    const n = this.sel(); if (n) this.remove(n);
  }

  // ---- the canvas
  private outAt(n: WfNode, i: number): [number, number] { return [n.position.x + W + 1, n.position.y + HEAD + Math.max(0, i) * ROW + ROW / 2]; }
  private curve(x1: number, y1: number, x2: number, y2: number) { const dx = Math.max(40, Math.abs(x2 - x1) / 2); return `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`; }
  private route(x1: number, y1: number, x2: number, y2: number, bend: number, out: number) {
    const pts: [number, number][] = [[x1, y1], [x1 + out, y1], [x1 + out, bend], [x2 - 36, bend], [x2 - 36, y2], [x2, y2]];
    let d = `M${x1},${y1}`;
    for (let i = 1; i < pts.length - 1; i++) {
      const [px, py] = pts[i - 1], [cx, cy] = pts[i], [nx, ny] = pts[i + 1];
      const r = Math.min(14, Math.hypot(cx - px, cy - py) / 2, Math.hypot(nx - cx, ny - cy) / 2);
      const ax = cx - Math.sign(cx - px) * r, ay = cy - Math.sign(cy - py) * r, bx = cx + Math.sign(nx - cx) * r, by = cy + Math.sign(ny - cy) * r;
      d += ` L${ax},${ay} Q${cx},${cy} ${bx},${by}`;
    }
    return d + ` L${x2},${y2}`;
  }
  private world(ev: PointerEvent): [number, number] { const r = this.canvas()!.nativeElement.getBoundingClientRect(); return [(ev.clientX - r.left - this.pan().x) / this.zoom(), (ev.clientY - r.top - this.pan().y) / this.zoom()]; }
  panStart(ev: PointerEvent) { if (ev.button !== 0) return; this.drag = { kind: 'pan', sx: ev.clientX, sy: ev.clientY, ox: this.pan().x, oy: this.pan().y, moved: false }; }
  dragStart(ev: PointerEvent, n: WfNode) { ev.stopPropagation(); this.pick(n.id); if (!this.can || ev.button !== 0) return; this.drag = { kind: 'node', id: n.id, sx: ev.clientX, sy: ev.clientY, ox: n.position.x, oy: n.position.y, moved: false }; }
  linkStart(ev: PointerEvent, n: WfNode, h: string) { ev.stopPropagation(); ev.preventDefault(); if (!this.can) return; const [x, y] = this.outAt(n, this.handles(n).indexOf(h)); this.drag = { kind: 'link', id: n.id, handle: h, sx: ev.clientX, sy: ev.clientY, ox: x, oy: y, moved: false }; }
  move(ev: PointerEvent) {
    const d = this.drag; if (!d) return;
    const dx = ev.clientX - d.sx, dy = ev.clientY - d.sy; if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true;
    if (d.kind === 'pan') this.pan.set({ x: d.ox + dx, y: d.oy + dy });
    else if (d.kind === 'node' && d.moved) { const z = this.zoom(); this.nodes.update((ns) => ns.map((n) => (n.id === d.id ? { ...n, position: { x: Math.round(d.ox + dx / z), y: Math.round(d.oy + dy / z) } } : n))); this.dirty.set(true); }
    else if (d.kind === 'link') { const [x, y] = this.world(ev); this.link.set(this.curve(d.ox, d.oy, x, y)); }
  }
  up(ev: PointerEvent) {
    const d = this.drag; this.drag = null; if (!d) return;
    if (d.kind === 'pan' && !d.moved && ev.type === 'pointerup') this.pick(null);
    if (d.kind === 'link') {
      this.link.set(null);
      const target = (document.elementFromPoint(ev.clientX, ev.clientY) as HTMLElement | null)?.closest('[data-node]')?.getAttribute('data-node');
      if (target) this.connect(d.id!, d.handle!, target);
    }
  }
  connect(source: string, handle: string, target: string) {
    const t = this.nodes().find((n) => n.id === target); if (!t || source === target) return;
    if (this.kind(t)?.entry) { this.toasts.info('Nothing leads into Start; a run begins there.'); return; }
    if (this.edges().some((e) => e.source === source && e.target === target && (e.source_handle ?? null) === handle)) return;
    this.edges.update((es) => [...es, { id: `${source}:${handle}->${target}`, source, target, source_handle: handle }]); this.touch();
  }
  wheel(ev: WheelEvent) { ev.preventDefault(); const r = this.canvas()!.nativeElement.getBoundingClientRect(); this.zoomAt(ev.deltaY < 0 ? 1.1 : 1 / 1.1, ev.clientX - r.left, ev.clientY - r.top); }
  zoomBy(f: number) { const el = this.canvas()!.nativeElement; this.zoomAt(f, el.clientWidth / 2, el.clientHeight / 2); }
  private zoomAt(f: number, cx: number, cy: number) { const z = this.zoom(), nz = Math.min(1.6, Math.max(0.3, z * f)), p = this.pan(); this.pan.set({ x: cx - ((cx - p.x) / z) * nz, y: cy - ((cy - p.y) / z) * nz }); this.zoom.set(nz); }
  fit() {
    const el = this.canvas()?.nativeElement, ns = this.nodes(); if (!el || !ns.length) return;
    const x1 = Math.min(...ns.map((n) => n.position.x)) - 70, y1 = Math.min(...ns.map((n) => n.position.y)) - 70, x2 = Math.max(...ns.map((n) => n.position.x + W)) + 70, y2 = Math.max(...ns.map((n) => n.position.y + this.height(n))) + 90;
    const z = Math.min(1, Math.max(0.3, Math.min(el.clientWidth / (x2 - x1), el.clientHeight / (y2 - y1))));
    this.zoom.set(z); this.pan.set({ x: (el.clientWidth - (x2 - x1) * z) / 2 - x1 * z, y: (el.clientHeight - (y2 - y1) * z) / 2 - y1 * z });
  }

  // ---- saving and starting
  async save() {
    const w = this.wf(); if (!w) return;
    this.saving.set(true);
    try {
      const saved = await this.api.put<Workflow>(`/api/workflows/${w.id}`, { name: this.name(), description: this.desc(), definition: { nodes: this.nodes(), edges: this.edges() }, expected_version: w.version });
      this.take(saved);
      if (saved.issues.length) { this.toasts.info(`Saved as a draft: ${saved.issues.length} thing${saved.issues.length === 1 ? '' : 's'} to settle before it can run.`); this.pick(null); } else this.toasts.ok('Saved. The workflow is ready to run.');
    } catch (e) { this.toasts.bad(Api.say(e, 'The workflow could not be saved.')); }
    finally { this.saving.set(false); }
  }
  openStart() { this.given.set({}); this.starting.set(true); }
  give(name: string, value: string) { this.given.update((g) => ({ ...g, [name]: value })); }
  async start() {
    const w = this.wf(); if (!w) return;
    this.saving.set(true);
    try { const first = this.startInputs()[0]; const r = await this.api.post<Run>(`/api/workflows/${w.id}/runs`, { inputs: this.given(), title: first ? this.given()[first.name] || null : null }); this.starting.set(false); void this.router.navigateByUrl(`/runs/${r.id}`); }
    catch (e) { this.toasts.bad(Api.say(e, 'The run could not be started.')); }
    finally { this.saving.set(false); }
  }
}
