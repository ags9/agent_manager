/** Icons are registered once; a template names one with <lucide-icon name="…">. The step-kind icons live here too, so a kind looks the same everywhere. */
import {
  Archive, ArchiveRestore, ArrowLeft, Ban, Bell, Bot, Check, ChevronDown, ChevronRight, CircleCheck, CircleDot, CircleX, Clock, Copy, Eye, FileText, Flag, FolderOpen, Gauge, GitBranch,
  GitPullRequest, Hand, Hourglass, Inbox, KeyRound, Layers, LoaderCircle, LogIn, LogOut, Maximize, Megaphone, Moon, Pencil, Play, Plus, RotateCcw, Save, Scale, ScrollText,
  Search, Server, Settings, ShieldCheck, Sparkles, Sun, Trash2, TriangleAlert, User, UserPlus, Users, Workflow, X, ZoomIn, ZoomOut,
} from 'lucide-angular';

export const ICONS = {
  Archive, ArchiveRestore, ArrowLeft, Ban, Bell, Bot, Check, ChevronDown, ChevronRight, CircleCheck, CircleDot, CircleX, Clock, Copy, Eye, FileText, Flag, FolderOpen, Gauge, GitBranch,
  GitPullRequest, Hand, Hourglass, Inbox, KeyRound, Layers, LoaderCircle, LogIn, LogOut, Maximize, Megaphone, Moon, Pencil, Play, Plus, RotateCcw, Save, Scale, ScrollText,
  Search, Server, Settings, ShieldCheck, Sparkles, Sun, Trash2, TriangleAlert, User, UserPlus, Users, Workflow, X, ZoomIn, ZoomOut,
};

export const KIND_LOOK: Record<string, { icon: string; tone: string }> = {
  'trigger.manual': { icon: 'flag', tone: 'ink' }, 'agent.task': { icon: 'bot', tone: 'violet' }, 'agent.external': { icon: 'git-pull-request', tone: 'violet' },
  'human.approval': { icon: 'hand', tone: 'amber' }, 'system.action': { icon: 'server', tone: 'blue' }, 'control.branch': { icon: 'git-branch', tone: 'ink' },
  'control.wait': { icon: 'hourglass', tone: 'ink' }, notify: { icon: 'megaphone', tone: 'green' },
};
export function look(kind: string) { return KIND_LOOK[kind] ?? { icon: 'circle-dot', tone: 'ink' }; }
export function tone(t: string) { return t === 'ink' ? 'var(--accent-connections)' : `var(--${t})`; }
export function toneSoft(t: string) { return t === 'ink' ? 'var(--sunk)' : `var(--${t}-soft)`; }
