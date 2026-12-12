/** What needs attention right now, across every workspace the person belongs to: decisions waiting for them, and unread notices. Polled lightly. */
import { Injectable, inject, signal } from '@angular/core';
import { Api } from './api';
import { Auth } from './auth';

export interface Notice { id: string; title: string; body: string; link: string | null; created_at: string; read: boolean; workspace_id: string; workspace: string }

@Injectable({ providedIn: 'root' })
export class Pulse {
  private readonly api = inject(Api);
  private readonly auth = inject(Auth);
  readonly waitingForMe = signal(0);
  readonly unread = signal(0);
  readonly notices = signal<Notice[]>([]);
  private timer: ReturnType<typeof setInterval> | null = null;
  start() { if (this.timer) return; void this.refresh(); this.timer = setInterval(() => void this.refresh(), 15000); }
  stop() { if (this.timer) clearInterval(this.timer); this.timer = null; }
  async refresh() {
    if (!this.auth.user()) return;
    try {
      const [a, n] = await Promise.all([this.api.get<{ waiting_for_me: number }>('/api/inbox'), this.api.get<{ unread: number; notifications: Notice[] }>('/api/notifications')]);
      this.waitingForMe.set(a.waiting_for_me); this.unread.set(n.unread); this.notices.set(n.notifications);
    } catch { /* the next pass tries again */ }
  }
  async readAll() { try { await this.api.post('/api/notifications/read-all'); } catch { /* best effort */ } await this.refresh(); }
}
