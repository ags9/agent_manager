import { Injectable, signal } from '@angular/core';

type Mode = 'light' | 'dark';
const KEY = 'agent_manager.theme';

/** Dark is the default; .light on <html> switches every token. The choice is remembered in this browser. */
@Injectable({ providedIn: 'root' })
export class Theme {
  readonly mode = signal<Mode>(this.initial());
  constructor() { this.apply(); }
  private initial(): Mode { try { if (localStorage.getItem(KEY) === 'light') return 'light'; } catch { /* dark */ } return 'dark'; }
  private apply() { document.documentElement.classList.toggle('light', this.mode() === 'light'); }
  set(m: Mode) { this.mode.set(m); this.apply(); try { localStorage.setItem(KEY, m); } catch { /* per-viewer convenience only */ } }
}
