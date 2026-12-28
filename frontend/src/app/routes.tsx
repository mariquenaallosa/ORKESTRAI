import { lazy, Suspense } from 'react'
import { Route, Routes } from 'react-router'

import { AppLayout } from '@/layouts/AppLayout'
import { AgentsPage } from '@/pages/AgentsPage'
import { CalendarPage } from '@/pages/CalendarPage'
import { ClientsPage } from '@/pages/ClientsPage'
import { ControlCenterPage } from '@/pages/ControlCenterPage'
import { CreativePage } from '@/pages/CreativePage'
import { DashboardPage } from '@/pages/DashboardPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { SkillsPage } from '@/pages/SkillsPage'

// React Flow is large, so the workflow editor loads only when opened.
const WorkflowsPage = lazy(() =>
  import('@/pages/WorkflowsPage').then((module) => ({ default: module.WorkflowsPage })),
)

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<DashboardPage />} />
        <Route path="control" element={<ControlCenterPage />} />
        <Route path="clients" element={<ClientsPage />} />
        <Route path="agents" element={<AgentsPage />} />
        <Route
          path="workflows"
          element={
            <Suspense fallback={<p className="text-muted-foreground">Loading…</p>}>
              <WorkflowsPage />
            </Suspense>
          }
        />
        <Route path="creative" element={<CreativePage />} />
        <Route path="calendar" element={<CalendarPage />} />
        <Route path="skills" element={<SkillsPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  )
}
