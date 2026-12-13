/** Icons are registered once; a template names one with <lucide-icon name="…">. The step-kind icons live here too, so a kind looks the same everywhere. */
import {
  Activity, Archive, ArchiveRestore, ArrowLeft, Ban, Bell, Bot, Check, ChevronDown, ChevronRight, CircleCheck, CircleDot, CircleX, Clock, Copy, ExternalLink, Eye, FileText, Flag, FolderOpen, Gauge, GitBranch, GitMerge,
  GitPullRequest, Hand, Hourglass, Inbox, KeyRound, Layers, ListChecks, LoaderCircle, LogIn, LogOut, Maximize, Megaphone, MessageSquare, Moon, Pencil, Play, Plug, Plus, Rocket, RotateCcw, Save, Scale, ScrollText,
  Search, Server, Settings, ShieldCheck, Sparkles, Sun, Trash2, TriangleAlert, User, UserPlus, Users, Webhook, Workflow, X, ZoomIn, ZoomOut,
} from 'lucide-angular';

export const ICONS = {
  Activity, Archive, ArchiveRestore, ArrowLeft, Ban, Bell, Bot, Check, ChevronDown, ChevronRight, CircleCheck, CircleDot, CircleX, Clock, Copy, ExternalLink, Eye, FileText, Flag, FolderOpen, Gauge, GitBranch, GitMerge,
  GitPullRequest, Hand, Hourglass, Inbox, KeyRound, Layers, ListChecks, LoaderCircle, LogIn, LogOut, Maximize, Megaphone, MessageSquare, Moon, Pencil, Play, Plug, Plus, Rocket, RotateCcw, Save, Scale, ScrollText,
  Search, Server, Settings, ShieldCheck, Sparkles, Sun, Trash2, TriangleAlert, User, UserPlus, Users, Webhook, Workflow, X, ZoomIn, ZoomOut,
};

export const KIND_LOOK: Record<string, { icon: string; tone: string }> = {
  'trigger.manual': { icon: 'flag', tone: 'ink' }, 'trigger.webhook': { icon: 'webhook', tone: 'ink' }, 'trigger.schedule': { icon: 'clock', tone: 'ink' },
  'http.check': { icon: 'activity', tone: 'blue' }, 'workspace.digest': { icon: 'file-text', tone: 'blue' }, 'agent.task': { icon: 'bot', tone: 'violet' }, 'agent.external': { icon: 'git-pull-request', tone: 'violet' },
  'human.approval': { icon: 'hand', tone: 'amber' }, 'system.action': { icon: 'server', tone: 'blue' }, 'control.branch': { icon: 'git-branch', tone: 'ink' },
  'control.wait': { icon: 'hourglass', tone: 'ink' }, 'github.checks': { icon: 'list-checks', tone: 'blue' }, 'github.comment': { icon: 'message-square', tone: 'blue' },
  'github.merge': { icon: 'git-merge', tone: 'blue' }, 'github.dispatch': { icon: 'rocket', tone: 'blue' }, notify: { icon: 'megaphone', tone: 'green' },
};
export function look(kind: string) { return KIND_LOOK[kind] ?? { icon: 'circle-dot', tone: 'ink' }; }
export function tone(t: string) { return t === 'ink' ? 'var(--accent-connections)' : `var(--${t})`; }
export function toneSoft(t: string) { return t === 'ink' ? 'var(--sunk)' : `var(--${t}-soft)`; }
