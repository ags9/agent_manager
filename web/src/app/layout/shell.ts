import { ChangeDetectionStrategy, Component, ElementRef, HostListener, OnDestroy, inject, signal } from '@angular/core';
import { Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { LucideAngularModule } from 'lucide-angular';
import { Auth } from '../core/auth';
import { when } from '../core/format';
import { Notice, Pulse } from '../core/pulse';
import { Theme } from '../core/theme';
import { Toasts } from '../core/toast';

/** The frame: a 240px sidebar (square corners, mono micro-labels, a 3px accent bar on the active link) beside the scrolling content column. */
@Component({
  selector: 'st-shell',
  imports: [RouterOutlet, RouterLink, RouterLinkActive, LucideAngularModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="frame">
      <aside class="side" data-testid="sidebar">
        <a class="brand" routerLink="/"><span class="logo"><lucide-icon name="shield-check" [size]="15" /></span><span class="word">Agent Manager</span></a>
        <div class="tile"><lucide-icon name="users" [size]="14" style="color: var(--accent-connections)" /><div class="grow"><div class="tile-name truncate">{{ auth.user()?.organization }}</div><div class="tile-sub">organization</div></div></div>
        <nav class="nav">
          <a class="link" routerLink="/" routerLinkActive="on" [routerLinkActiveOptions]="{ exact: true }" data-testid="nav-home"><lucide-icon name="gauge" [size]="15" style="color: var(--accent)" /> Overview</a>
          <a class="link" routerLink="/inbox" routerLinkActive="on" data-testid="nav-inbox"><lucide-icon name="inbox" [size]="15" style="color: var(--status-warning)" /> Inbox @if (pulse.waitingForMe()) { <span class="count" data-testid="inbox-badge">{{ pulse.waitingForMe() }}</span> }</a>
          <a class="link" routerLink="/runs" routerLinkActive="on" data-testid="nav-runs"><lucide-icon name="play" [size]="15" style="color: var(--accent-pipelines)" /> Runs</a>
          <a class="link" routerLink="/workflows" routerLinkActive="on" data-testid="nav-workflows"><lucide-icon name="workflow" [size]="15" style="color: var(--accent-workflows)" /> Workflows</a>
          <a class="link" routerLink="/agents" routerLinkActive="on" data-testid="nav-agents"><lucide-icon name="bot" [size]="15" style="color: var(--accent-agents)" /> Agents</a>
          <a class="link" routerLink="/record" routerLinkActive="on" data-testid="nav-record"><lucide-icon name="scroll-text" [size]="15" style="color: var(--accent-reports)" /> Record</a>
        </nav>
        <div class="about">
          <div class="micro"><lucide-icon name="hand" [size]="10" /> How it works</div>
          <p class="hint">Agents prepare the work. A person decides at every gate, until an agent's record earns it the right to pass.</p>
        </div>
        <div class="bottom">
          <button type="button" class="link" (click)="toggleNotices()" data-testid="bell"><span class="bellwrap"><lucide-icon name="bell" [size]="15" />@if (pulse.unread()) { <span class="unread">{{ pulse.unread() > 99 ? '99' : pulse.unread() }}</span> }</span> Notifications</button>
          @if (noticesOpen()) {
            <div class="pop" data-testid="notices">
              <div class="pophead"><span class="micro" style="margin: 0">Notifications</span>@if (pulse.unread()) { <button type="button" class="btn quiet sm" (click)="pulse.readAll()">Mark all read</button> }</div>
              @if (!pulse.notices().length) { <p class="hint" style="padding: 14px">Nothing yet.</p> }
              @for (n of pulse.notices(); track n.id) { <button type="button" class="notice" [class.new]="!n.read" (click)="open(n)"><div class="nt">{{ n.title }}</div>@if (n.body) { <div class="nb truncate">{{ n.body }}</div> }<div class="nw">{{ ago(n.created_at) }}</div></button> }
            </div>
          }
          <a class="link" routerLink="/settings" routerLinkActive="on" data-testid="nav-settings"><lucide-icon name="settings" [size]="15" /> Settings</a>
          <div class="version"><span class="dot"></span> delivery · v0.1.0</div>
          <div class="user">
            <span class="avatar">{{ (auth.user()?.name || '?').charAt(0).toUpperCase() }}</span>
            <div class="grow"><div class="uname truncate">{{ auth.user()?.name }}</div><div class="umail truncate">{{ auth.user()?.role }} · {{ auth.user()?.email }}</div></div>
            <button type="button" class="iconbtn" (click)="signOut()" title="Sign out" data-testid="sign-out"><lucide-icon name="log-out" [size]="13" /></button>
          </div>
          <div class="theme">
            <button type="button" [class.on]="theme.mode() === 'light'" (click)="theme.set('light')" data-testid="theme-light"><lucide-icon name="sun" [size]="12" /> Light</button>
            <button type="button" [class.on]="theme.mode() === 'dark'" (click)="theme.set('dark')" data-testid="theme-dark"><lucide-icon name="moon" [size]="12" /> Dark</button>
          </div>
        </div>
      </aside>
      <main class="main"><router-outlet /></main>
      <div class="toasts" aria-live="polite">@for (t of toasts.items(); track t.id) { <button type="button" class="toast" [class]="'toast ' + t.kind" (click)="toasts.dismiss(t.id)" data-testid="toast">{{ t.text }}</button> }</div>
    </div>`,
  styles: [`
    .frame { display: flex; height: 100vh; overflow: hidden; background: var(--bg-root); }
    .main { flex: 1; min-width: 0; height: 100%; overflow-y: auto; background: var(--bg-surface); }
    .side { width: 240px; flex-shrink: 0; height: 100vh; display: flex; flex-direction: column; background: var(--sidebar-bg); border-right: 1px solid var(--border-default); }
    .brand { display: flex; align-items: center; gap: 10px; padding: 14px 16px 10px; color: var(--text-primary); } .brand:hover { text-decoration: none; }
    .logo { display: inline-flex; width: 28px; height: 28px; align-items: center; justify-content: center; background: var(--accent-syntropy); color: #000; }
    .word { font-family: var(--font-display); font-weight: 700; font-size: 15px; letter-spacing: 0.08em; text-transform: uppercase; white-space: nowrap; }
    .grow { flex: 1; min-width: 0; }
    .tile { margin: 4px 10px 8px; padding: 8px 10px; display: flex; align-items: center; gap: 10px; border: 1px solid var(--border-default); background: var(--bg-card); }
    .tile-name { font-size: 13px; font-weight: 600; color: var(--text-primary); } .tile-sub { font-family: var(--font-mono); font-size: 10px; color: var(--text-dim); }
    .nav { padding: 0 10px; }
    .link { position: relative; display: flex; align-items: center; gap: 8px; height: 30px; padding: 0 8px; font-size: 13px; color: var(--text-secondary); text-decoration: none; width: 100%; background: none; border: none; font-family: inherit; cursor: pointer; text-align: left; }
    .link:hover { background: var(--sidebar-item-hover); color: var(--text-primary); text-decoration: none; }
    .link.on { color: var(--text-primary); background: var(--sidebar-item-active); }
    .link.on::before { content: ''; position: absolute; left: -10px; top: 4px; bottom: 4px; width: 3px; background: var(--accent); }
    .count { margin-left: auto; min-width: 18px; height: 16px; padding: 0 5px; display: inline-flex; align-items: center; justify-content: center; background: var(--accent); color: var(--on-accent); font-family: var(--font-mono); font-size: 10px; font-weight: 700; }
    .about { flex: 1; min-height: 0; overflow-y: auto; padding: 14px 18px; border-top: 1px solid var(--sidebar-divider); margin-top: 10px; }
    .micro { display: flex; align-items: center; gap: 6px; font-family: var(--font-mono); font-size: 9px; letter-spacing: 0.08em; text-transform: uppercase; color: var(--accent); margin-bottom: 8px; }
    .hint { font-size: 11px; line-height: 1.5; color: var(--text-dim); margin: 0; }
    .bottom { position: relative; padding: 8px 10px 12px; border-top: 1px solid var(--sidebar-divider); }
    .bellwrap { position: relative; display: inline-flex; } .unread { position: absolute; top: -7px; right: -8px; min-width: 14px; height: 13px; padding: 0 3px; background: var(--accent); color: var(--on-accent); font-family: var(--font-mono); font-size: 9px; font-weight: 700; display: inline-flex; align-items: center; justify-content: center; }
    .pop { position: absolute; left: calc(100% + 8px); bottom: 60px; width: 340px; max-height: 440px; overflow-y: auto; z-index: 40; background: var(--bg-card); border: 1px solid var(--border-default); box-shadow: var(--shadow-lg); } .pophead { display: flex; align-items: center; justify-content: space-between; padding: 10px 12px; border-bottom: 1px solid var(--border-default); }
    .notice { display: block; width: 100%; text-align: left; padding: 9px 12px; border: none; border-bottom: 1px solid var(--border-divider); border-left: 3px solid transparent; background: none; color: var(--text-secondary); font-family: inherit; cursor: pointer; } .notice:hover { background: var(--bg-card-hover); } .notice.new { border-left-color: var(--accent); color: var(--text-primary); } .nt { font-size: 12px; font-weight: 600; } .nb { font-size: 12px; color: var(--text-muted); } .nw { font-family: var(--font-mono); font-size: 10px; color: var(--text-dim); margin-top: 2px; }
    .version { display: flex; align-items: center; gap: 6px; font-family: var(--font-mono); font-size: 9px; color: var(--text-dim); padding: 8px 8px 4px; letter-spacing: 0.04em; } .dot { width: 6px; height: 6px; background: var(--status-success); display: inline-block; }
    .user { display: flex; align-items: center; gap: 10px; padding: 8px; } .avatar { width: 30px; height: 30px; display: inline-flex; align-items: center; justify-content: center; background: var(--accent); color: var(--on-accent); font-family: var(--font-mono); font-weight: 700; font-size: 12px; flex-shrink: 0; }
    .uname { font-size: 13px; font-weight: 600; color: var(--text-primary); } .umail { font-size: 11px; color: var(--text-dim); }
    .iconbtn { display: inline-flex; align-items: center; justify-content: center; width: 26px; height: 26px; color: var(--text-dim); background: none; border: none; cursor: pointer; } .iconbtn:hover { color: var(--text-primary); background: var(--sidebar-item-hover); }
    .theme { display: flex; gap: 2px; padding: 0 8px; } .theme button { flex: 1; display: inline-flex; align-items: center; justify-content: center; gap: 6px; height: 28px; font-size: 11px; background: var(--sidebar-toggle-bg); color: var(--text-muted); border: none; cursor: pointer; } .theme button.on { background: var(--sidebar-toggle-active); color: var(--text-primary); }
    .toasts { position: fixed; right: 20px; bottom: 20px; display: flex; flex-direction: column; gap: 8px; z-index: 1000; max-width: 420px; }
    .toast { text-align: left; font-family: inherit; padding: 10px 14px; font-size: 12px; background: var(--bg-card); border: 1px solid var(--border-default); border-left: 3px solid var(--status-info); color: var(--text-primary); box-shadow: var(--shadow-md); cursor: pointer; } .toast.ok { border-left-color: var(--status-success); } .toast.bad { border-left-color: var(--status-error); }
  `],
})
export class Shell implements OnDestroy {
  readonly auth = inject(Auth); readonly pulse = inject(Pulse); readonly theme = inject(Theme); readonly toasts = inject(Toasts);
  private readonly router = inject(Router); private readonly host = inject(ElementRef<HTMLElement>);
  readonly noticesOpen = signal(false);
  constructor() { this.pulse.start(); }
  ngOnDestroy() { this.pulse.stop(); }
  ago(s: string) { return when(s); }
  toggleNotices() { this.noticesOpen.set(!this.noticesOpen()); if (this.noticesOpen()) void this.pulse.refresh(); }
  open(n: Notice) { this.noticesOpen.set(false); void this.pulse.readAll(); if (n.link) void this.router.navigateByUrl(n.link); }
  @HostListener('document:mousedown', ['$event']) onDoc(e: MouseEvent) { if (this.noticesOpen() && !(this.host.nativeElement.querySelector('.bottom') as HTMLElement).contains(e.target as Node)) this.noticesOpen.set(false); }
  signOut() { this.auth.logout(); void this.router.navigateByUrl('/login'); }
}
