import type { AgentProfile, Team } from '@/lib/api'

export const NEW_AGENT: AgentProfile = {
  id: '',
  name: '',
  role: '',
  description: '',
  instructions: '',
  provider: 'simulated',
  model: null,
  skills: [],
  tools: [],
  permissions: {},
  limits: { max_retries: 0, timeout_seconds: 90 },
  status: 'active',
  version: 1,
}

export const NEW_TEAM: Team = { id: '', name: '', description: '', members: [] }

/** Add or remove one item, keeping the list's order. */
export function toggle(items: string[], item: string, checked: boolean): string[] {
  return checked
    ? [...items.filter((other) => other !== item), item]
    : items.filter((other) => other !== item)
}
