import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { LucideAngularModule } from 'lucide-angular';
import { Api } from '../core/api';
import { Auth } from '../core/auth';
import { Toasts } from '../core/toast';
import { Workspace } from '../core/types';

/** Every workspace the person belongs to, and the door to a new one. Whoever creates a workspace owns it. */
@Component({
  selector: 'st-workspaces', imports: [FormsModule, LucideAngularModule], changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="page" data-testid="page-workspaces">
      <div class="page-head"><div class="grow"><div class="eyebrow">Workspaces</div><h1>Workspaces.</h1><p class="lead">A workspace is one team's or one project's own space: its workflows, agents, runs and record, its people and their roles, its budget and its rules. Nothing crosses from one to another.</p></div>
        <button type="button" class="btn primary" (click)="adding.set(!adding())" data-testid="ws-new"><lucide-icon name="plus" [size]="14" /> New workspace</button></div>
      @if (adding()) {
        <form class="card pad new" (ngSubmit)="create()" data-testid="ws-form">
          <div class="field"><label class="label" for="w-name">Title</label><input id="w-name" class="input" name="name" [(ngModel)]="name" required maxlength="200" data-testid="ws-name" /></div>
          <div class="field"><label class="label" for="w-desc">Description</label><textarea id="w-desc" class="input" rows="3" name="description" [(ngModel)]="description" data-testid="ws-desc"></textarea><span class="hint">What this team or project is doing. Shown to everyone who is added.</span></div>
          <div class="row" style="justify-content: flex-end"><button type="button" class="btn quiet" (click)="adding.set(false)">Cancel</button><button type="submit" class="btn primary" [disabled]="!name.trim() || busy()" data-testid="ws-create">Create — you will be its owner</button></div>
        </form>
      }
      @if (!rows()) { <div class="empty">Loading…</div> }
      @else if (!rows()!.length) { <div class="card empty" data-testid="ws-empty"><h3>You are not in a workspace yet.</h3><p>Create one, or ask the owner of an existing workspace to add you by your email: {{ auth.user()?.email }}</p></div> }
      @else {
        <div class="grid" data-testid="ws-grid">
          @for (w of rows(); track w.id) {
            <button type="button" class="card pad ws" [class.current]="w.id === auth.wsId()" [class.arch]="w.archived" (click)="open(w)" data-testid="ws-card">
              <div class="row"><lucide-icon [name]="w.archived ? 'archive' : 'folder-open'" [size]="16" style="color: var(--accent-connections)" /><strong class="grow truncate">{{ w.name }}</strong>
                @if (w.archived) { <span class="chip">archived</span> } <span class="chip" [class.amber]="w.role === 'owner'">{{ w.role }}</span></div>
              <p class="d">{{ w.description || 'No description.' }}</p>
              <div class="stats"><span><b>{{ w.members }}</b> {{ w.members === 1 ? 'person' : 'people' }}</span><span><b>{{ w.in_motion }}</b> in motion</span><span [class.hot]="w.waiting"><b>{{ w.waiting }}</b> waiting on a person</span></div>
              @if (w.id === auth.wsId()) { <span class="here">You are here</span> }
            </button>
          }
        </div>
      }
    </div>`,
  styles: [`
    .new { display: flex; flex-direction: column; gap: 14px; margin-bottom: 20px; max-width: 720px; } .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px; }
    .ws { position: relative; display: flex; flex-direction: column; gap: 10px; text-align: left; color: var(--text-primary); font-family: inherit; cursor: pointer; } .ws:hover { border-color: var(--border-hover); background: var(--bg-card-hover); } .ws.current { border-left: 3px solid var(--accent); } .ws.arch { opacity: 0.7; }
    .ws strong { font-size: 15px; } .d { font-size: 12px; line-height: 1.5; color: var(--text-secondary); min-height: 36px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
    .stats { display: flex; gap: 16px; padding-top: 10px; border-top: 1px solid var(--border-divider); font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.04em; text-transform: uppercase; color: var(--text-dim); } .stats b { color: var(--text-primary); font-size: 12px; } .stats .hot, .stats .hot b { color: var(--status-warning); }
    .here { position: absolute; right: 10px; bottom: -8px; padding: 0 6px; background: var(--accent); color: var(--on-accent); font-family: var(--font-mono); font-size: 9px; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; }
  `],
})
export class WorkspacesPage {
  readonly auth = inject(Auth); private readonly api = inject(Api); private readonly toasts = inject(Toasts);
  readonly rows = signal<Workspace[] | null>(null); readonly adding = signal(false); readonly busy = signal(false);
  name = ''; description = '';
  constructor() { void this.load(); }
  async load() { try { const r = (await this.api.get<{ workspaces: Workspace[] }>('/api/workspaces')).workspaces; this.rows.set(r); if (!r.length) this.adding.set(true); } catch (e) { this.rows.set([]); this.toasts.bad(Api.say(e, 'Workspaces could not be loaded.')); } }
  open(w: Workspace) { this.auth.choose(w.id); }
  async create() {
    this.busy.set(true);
    try { const w = await this.api.post<Workspace>('/api/workspaces', { name: this.name, description: this.description }); this.auth.choose(w.id); }
    catch (e) { this.toasts.bad(Api.say(e, 'The workspace could not be created.')); this.busy.set(false); }
  }
}
