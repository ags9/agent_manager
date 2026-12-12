import { Routes } from '@angular/router';
import { inWorkspace, signedIn } from './core/auth';

export const routes: Routes = [
  { path: 'login/callback', loadComponent: () => import('./pages/callback').then((m) => m.Callback) },
  { path: 'login', loadComponent: () => import('./pages/login').then((m) => m.Login) },
  {
    path: '', canActivate: [signedIn], loadComponent: () => import('./layout/shell').then((m) => m.Shell),
    children: [
      { path: 'workspaces', loadComponent: () => import('./pages/workspaces').then((m) => m.WorkspacesPage) },
      { path: '', canActivateChild: [inWorkspace], children: [
      { path: '', pathMatch: 'full', loadComponent: () => import('./pages/home').then((m) => m.Home) },
      { path: 'inbox', loadComponent: () => import('./pages/inbox').then((m) => m.Inbox) },
      { path: 'inbox/:id', loadComponent: () => import('./pages/approval').then((m) => m.ApprovalPage) },
      { path: 'runs', loadComponent: () => import('./pages/runs').then((m) => m.Runs) },
      { path: 'runs/:id', loadComponent: () => import('./pages/run').then((m) => m.RunPage) },
      { path: 'workflows', loadComponent: () => import('./pages/workflows').then((m) => m.Workflows) },
      { path: 'workflows/:id', loadComponent: () => import('./pages/designer').then((m) => m.Designer) },
      { path: 'agents', loadComponent: () => import('./pages/agents').then((m) => m.Agents) },
      { path: 'agents/:id', loadComponent: () => import('./pages/agent').then((m) => m.AgentPage) },
      { path: 'record', loadComponent: () => import('./pages/record').then((m) => m.RecordPage) },
      { path: 'workspace', loadComponent: () => import('./pages/workspace').then((m) => m.WorkspacePage) },
      { path: 'settings', redirectTo: 'workspace' },
      ] },
    ],
  },
  { path: '**', redirectTo: '' },
];
