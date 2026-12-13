import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { LucideAngularModule } from 'lucide-angular';
import { Api } from '../core/api';
import { Auth } from '../core/auth';
import { STATUS_CHIP, when } from '../core/format';
import { Toasts } from '../core/toast';
import { Registry, Workflow } from '../core/types';

/** Workflows: the firm's way of doing a piece of work, drawn once and run many times. */
@Component({
  selector: 'st-workflows', imports: [RouterLink, LucideAngularModule], changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="page" data-testid="page-workflows">
      <div class="page-head"><div class="grow"><div class="eyebrow">Workflows</div><h1>How the work is done.</h1><p class="lead">A workflow says which agent does what, where a person decides, and what happens when the answer is no. A run always follows the version it started with.</p></div>
        @if (auth.atLeast('lead')) { <button type="button" class="btn" (click)="create(null)" [disabled]="busy()" data-testid="wf-blank"><lucide-icon name="plus" [size]="15" /> Blank workflow</button> }</div>
      @if (auth.atLeast('lead')) {
        <div class="section-title" style="margin-top: 0">Templates</div>
        <div class="tpls">
          @for (t of templates(); track t.key) {
            <div class="card pad tpl" data-testid="template">
              <div class="row"><lucide-icon [name]="t.key.startsWith('ams_') ? 'activity' : t.key.startsWith('github_') ? 'git-pull-request' : 'workflow'" [size]="15" [style.color]="t.key.startsWith('ams_') ? 'var(--status-info)' : 'var(--accent-agents)'" /><h3 class="grow">{{ t.name }}</h3></div>
              <p class="small d">{{ t.description }}</p>
              <div class="chain">@for (s of t.steps; track $index) { <span class="chip">{{ s }}</span>@if (!$last) { <lucide-icon name="chevron-right" [size]="11" class="muted" /> } }</div>
              <button type="button" class="btn sm" style="align-self: flex-start; margin-top: auto" (click)="create(t.key, t.name)" [disabled]="busy()" data-testid="use-template" [attr.data-template]="t.key">Use this template</button>
            </div>
          }
        </div>
        <div class="section-title">Workflows</div>
      }
      @if (!rows()) { <div class="empty">Loading…</div> }
      @else if (!rows()!.length) { <div class="card empty"><h3>No workflows yet.</h3></div> }
      @else {
        <div class="card"><table class="table" data-testid="wf-table"><thead><tr><th>Workflow</th><th>Status</th><th class="num">Steps</th><th class="num">Runs</th><th>Saved</th></tr></thead><tbody>
          @for (w of rows(); track w.id) { <tr class="click" [routerLink]="'/workflows/' + w.id" data-testid="wf-row"><td><strong>{{ w.name }}</strong><div class="muted small truncate" style="max-width: 560px">{{ w.description }}</div></td><td>@if (w.trigger === 'schedule') { <span class="chip blue">every {{ w.every_minutes }} min</span> } @if (w.trigger === 'webhook') { <span class="chip blue">on alert</span> } <span class="chip" [class]="'chip ' + chip(w.status)">{{ w.status }}</span>@if (w.issues.length) { <span class="muted small"> {{ w.issues.length }} to settle</span> }</td><td class="num">{{ w.steps }}</td><td class="num">{{ w.runs }}</td><td class="muted small">v{{ w.version }} · {{ ago(w.updated_at) }}</td></tr> }
        </tbody></table></div>
      }
    </div>`,
  styles: [`.tpls { display: grid; grid-template-columns: repeat(auto-fill, minmax(420px, 1fr)); gap: 12px; } .tpl { display: flex; flex-direction: column; gap: 10px; } .d { color: var(--ink-2); line-height: 1.55; } .chain { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; }`],
})
export class Workflows {
  readonly auth = inject(Auth); private readonly api = inject(Api); private readonly toasts = inject(Toasts); private readonly router = inject(Router);
  readonly rows = signal<Workflow[] | null>(null); readonly templates = signal<Registry['templates']>([]); readonly busy = signal(false);
  constructor() { void this.load(); }
  async load() { try { const [w, r] = await Promise.all([this.api.get<{ workflows: Workflow[] }>('/api/workflows'), this.api.get<Registry>('/api/registry')]); this.rows.set(w.workflows); this.templates.set(r.templates); } catch (e) { this.rows.set([]); this.toasts.bad(Api.say(e, 'Workflows could not be loaded.')); } }
  async create(template: string | null, name = 'Untitled workflow') { this.busy.set(true); try { const w = await this.api.post<Workflow>('/api/workflows', { name, template }); void this.router.navigateByUrl(`/workflows/${w.id}`); } catch (e) { this.toasts.bad(Api.say(e, 'The workflow could not be created.')); } finally { this.busy.set(false); } }
  chip(s: string) { return STATUS_CHIP[s] ?? ''; } ago(s: string) { return when(s); }
}
