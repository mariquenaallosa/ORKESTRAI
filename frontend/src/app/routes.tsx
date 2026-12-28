import { Route, Routes } from 'react-router'

import { AppLayout } from '@/layouts/AppLayout'
import { ControlCenterPage } from '@/pages/ControlCenterPage'
import { DashboardPage } from '@/pages/DashboardPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { SkillsPage } from '@/pages/SkillsPage'

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<DashboardPage />} />
        <Route path="control" element={<ControlCenterPage />} />
        <Route path="skills" element={<SkillsPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  )
}
