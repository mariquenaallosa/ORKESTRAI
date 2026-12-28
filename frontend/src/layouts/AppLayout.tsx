import {
  BookOpen,
  Bot,
  Building2,
  CalendarDays,
  Clapperboard,
  GitFork,
  LayoutDashboard,
  type LucideIcon,
  Workflow,
} from 'lucide-react'
import { NavLink, Outlet } from 'react-router'

import { cn } from '@/lib/utils'

const NAVIGATION: { to: string; label: string; icon: LucideIcon }[] = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/control', label: 'Control Center', icon: Workflow },
  { to: '/clients', label: 'Clients', icon: Building2 },
  { to: '/agents', label: 'Agents', icon: Bot },
  { to: '/workflows', label: 'Workflows', icon: GitFork },
  { to: '/creative', label: 'Creative', icon: Clapperboard },
  { to: '/calendar', label: 'Calendar', icon: CalendarDays },
  { to: '/skills', label: 'Skills', icon: BookOpen },
]

export function AppLayout() {
  return (
    <div className="flex min-h-svh bg-muted/40">
      <aside className="flex w-56 shrink-0 flex-col gap-6 border-r bg-background p-4">
        <span className="px-2 text-sm font-semibold tracking-wide">ORKESTRAI</span>
        <nav aria-label="Main" className="flex flex-col gap-1">
          {NAVIGATION.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end
              className={({ isActive }) =>
                cn(
                  'flex items-center gap-2 rounded-md px-2 py-1.5 text-sm text-muted-foreground hover:bg-muted hover:text-foreground',
                  isActive && 'bg-muted font-medium text-foreground',
                )
              }
            >
              <Icon className="size-4" aria-hidden />
              {label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <main className="flex-1 p-6">
        <Outlet />
      </main>
    </div>
  )
}
