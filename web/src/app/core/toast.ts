import { Injectable, signal } from '@angular/core';

export interface Toast { id: number; kind: 'ok' | 'bad' | 'info'; text: string }

@Injectable({ providedIn: 'root' })
export class Toasts {
  readonly items = signal<Toast[]>([]);
  private n = 0;
  private push(kind: Toast['kind'], text: string) { const id = ++this.n; this.items.update((t) => [...t, { id, kind, text }]); setTimeout(() => this.dismiss(id), kind === 'bad' ? 8000 : 4000); }
  ok(text: string) { this.push('ok', text); } bad(text: string) { this.push('bad', text); } info(text: string) { this.push('info', text); }
  dismiss(id: number) { this.items.update((t) => t.filter((x) => x.id !== id)); }
}
