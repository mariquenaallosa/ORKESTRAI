import { Route, Routes } from 'react-router'

import { AppLayout } from '@/layouts/AppLayout'
import { AgentsPage } from '@/pages/AgentsPage'
import { ClientsPage } from '@/pages/ClientsPage'
import { ControlCenterPage } from '@/pages/ControlCenterPage'
import { CreativePage } from '@/pages/CreativePage'
import { DashboardPage } from '@/pages/DashboardPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { SkillsPage } from '@/pages/SkillsPage'

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<DashboardPage />} />
        <Route path="control" element={<ControlCenterPage />} />
        <Route path="clients" element={<ClientsPage />} />
        <Route path="agents" element={<AgentsPage />} />
        <Route path="creative" element={<CreativePage />} />
        <Route path="skills" element={<SkillsPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  )
}
