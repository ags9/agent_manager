import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { LucideAngularModule } from 'lucide-angular';
import { Output } from '../core/types';

interface FileChange { path: string; additions?: number; deletions?: number }

/** One step's output, shown as what it is: written text, a change set (branch, pull request, files, diff), or a system's answer. Simulated work says so. */
@Component({
  selector: 'st-output',
  imports: [LucideAngularModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (isChange()) {
      <div class="change">
        <div class="row" style="flex-wrap: wrap; gap: 8px">
          <lucide-icon name="git-pull-request" [size]="15" style="color: var(--violet)" />
          @if (prUrl()) { <a [href]="prUrl()" target="_blank" rel="noopener" class="prlink" data-testid="pr-link"><strong>Pull request #{{ pr() }}</strong> <lucide-icon name="external-link" [size]="12" /></a> }
          @else { <strong>{{ pr() ? 'Pull request #' + pr() : 'Change set' }}</strong> }
          @if (s('branch')) { <span class="chip mono">{{ s('branch') }}</span> }
          @if (s('repository')) { <span class="chip mono">{{ s('repository') }}</span> }
          @if (out()['simulated']) { <span class="chip amber" title="No coding agent is connected yet; this change set was generated to show the shape of the step.">simulated</span> }
        </div>
        @if (s('summary')) { <p class="summary">{{ s('summary') }}</p> }
        @if (files().length) { <div class="files">@for (f of files(); track f.path) { <div class="file"><span class="mono grow truncate">{{ f.path }}</span><span class="add">+{{ f.additions ?? 0 }}</span><span class="del">−{{ f.deletions ?? 0 }}</span></div> }</div> }
        @if (s('diff')) { <pre class="diff">@for (l of diffLines(); track $index) {<span [class]="l.cls">{{ l.text }}
</span>}</pre> }
      </div>
    } @else if (out()['action']) {
      <div class="row" style="gap: 8px; flex-wrap: wrap"><lucide-icon name="server" [size]="15" style="color: var(--blue)" /><span>{{ s('text') }}</span>@if (tests(); as t) { <span class="chip" [class.green]="!t.failed" [class.red]="!!t.failed">{{ t.passed }} passed · {{ t.failed }} failed</span> }
        @if (out()['simulated']) { <span class="chip amber">simulated</span> } @if (s('url') && s('action').startsWith('github.')) { <a [href]="s('url')" target="_blank" rel="noopener" class="small">Open on GitHub <lucide-icon name="external-link" [size]="11" /></a> }</div>
      @if (checks().length) { <div class="files" data-testid="checks">@for (c of checks(); track c.name) { <div class="file"><lucide-icon [name]="good(c) ? 'circle-check' : 'circle-x'" [size]="13" [style.color]="good(c) ? 'var(--green)' : 'var(--red)'" /><span class="mono grow truncate">{{ c.name }}</span><span class="muted small">{{ c.conclusion || 'unfinished' }}</span>@if (c.url) { <a [href]="c.url" target="_blank" rel="noopener" class="small">details</a> }</div> }</div> }
    } @else if (s('error')) {
      <p class="err">{{ s('error') }}</p>
    } @else if (s('text')) {
      <div class="prose" [class.clamp]="clamp()">{{ s('text') }}</div>
      @if (out()['edited_by']) { <p class="muted small" style="margin-top: 6px">Edited by {{ out()['edited_by'] }} at approval.</p> }
    } @else { <p class="muted small">No output.</p> }`,
  styles: [`
    :host { display: block; } .summary { margin: 8px 0; color: var(--ink-2); white-space: pre-wrap; max-height: 160px; overflow: auto; }
    .files { border: 1px solid var(--line); border-radius: 0; margin: 8px 0; } .file { display: flex; gap: 10px; padding: 6px 10px; border-top: 1px solid var(--line); font-size: 12.5px; } .file:first-child { border-top: none; } .add { color: var(--green); font-family: var(--mono); } .del { color: var(--red); font-family: var(--mono); }
    .diff { background: var(--sunk); border: 1px solid var(--line); border-radius: 0; padding: 10px 12px; max-height: 320px; overflow: auto; font-size: 12px; line-height: 1.55; white-space: pre; } .diff span { display: block; } .diff .plus { color: var(--green); } .diff .minus { color: var(--red); } .diff .head { color: var(--ink-3); }
    .err { color: var(--red); } .prlink { display: inline-flex; align-items: center; gap: 5px; color: var(--ink); } .file { align-items: center; } .clamp { max-height: 220px; overflow: hidden; mask-image: linear-gradient(#000 70%, transparent); }
  `],
})
export class OutputView {
  readonly out = input.required<Output>();
  readonly clamp = input(false);
  readonly isChange = computed(() => 'diff' in this.out() || 'pull_request' in this.out());
  readonly pr = computed(() => (this.out()['pull_request'] as { number?: number } | null | undefined)?.number ?? null);
  readonly prUrl = computed(() => (this.out()['pull_request'] as { url?: string | null } | null | undefined)?.url ?? null);
  readonly checks = computed(() => (this.out()['checks'] as { name: string; conclusion: string | null; url: string | null }[] | undefined) ?? []);
  readonly files = computed(() => (this.out()['files'] as FileChange[] | undefined) ?? []);
  readonly tests = computed(() => (this.out()['tests'] as { passed: number; failed: number } | undefined) ?? null);
  readonly diffLines = computed(() => String(this.out()['diff'] ?? '').split('\n').map((text) => ({ text, cls: text.startsWith('+') ? 'plus' : text.startsWith('-') ? 'minus' : text.startsWith('diff ') || text.startsWith('new file') ? 'head' : '' })));
  good(c: { conclusion: string | null }) { return ['success', 'neutral', 'skipped'].includes(c.conclusion ?? ''); }
  s(k: string): string { const v = this.out()[k]; return v === null || v === undefined ? '' : String(v); }
}
