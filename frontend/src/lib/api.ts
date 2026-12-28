export const API_BASE = '/api'

export type Agent = { id: string; provider: string }

export type RunStatus = 'completed' | 'failed' | 'cancelled'

export type StepStatus = 'completed' | 'failed' | 'skipped' | 'cancelled'

export type ToolUse = {
  tool: string
  status: 'completed' | 'denied' | 'failed'
  output?: Record<string, number> | null
  reason?: DenialReason | null
}

export type DenialReason = 'not_assigned' | 'missing_permission'

export type WorkflowStep = {
  agent: 'copywriter' | 'reviewer'
  status: StepStatus
  output?: string | null
  skills: string[]
  tools: ToolUse[]
}

export type WorkflowRun = {
  run_id: string
  provider: string
  status: RunStatus
  steps: WorkflowStep[]
}

export type WorkflowRunSummary = {
  run_id: string
  status: RunStatus
  provider: string
}

export type WorkflowStepEvent = {
  run_id: string
  step: 'copywriter' | 'reviewer' | 'workflow'
  status: StepStatus | 'started' | 'tool_completed' | 'tool_denied' | 'tool_failed'
  timestamp: string
  reason?: 'provider_error' | DenialReason
  skills?: string[]
  tool?: string
}

export type SkillSummary = {
  id: string
  name: string
  description: string
  path: string
}

export type Skill = SkillSummary & { instructions: string }

export type SkillCatalog = {
  skills: SkillSummary[]
  issues: { id: string; error: string }[]
}

export type AgentProfile = {
  id: string
  name: string
  role: string
  skills: string[]
  tools: string[]
  permissions: Record<string, boolean>
}

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function errorFrom(response: Response): Promise<ApiError> {
  let message = `Request failed with status ${response.status}.`
  try {
    const body: unknown = await response.json()
    if (
      typeof body === 'object' &&
      body !== null &&
      'detail' in body &&
      typeof body.detail === 'string'
    ) {
      message = body.detail
    }
  } catch {
    // Keep the generic message when the body is not JSON.
  }
  return new ApiError(response.status, message)
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, init)
  if (!response.ok) {
    throw await errorFrom(response)
  }
  return (await response.json()) as T
}

export function getHealth(): Promise<{ status: string }> {
  return request('/health')
}

export function listAgents(): Promise<Agent[]> {
  return request('/agents')
}

export function listSkills(): Promise<SkillCatalog> {
  return request('/skills')
}

export function getSkill(skillId: string): Promise<Skill> {
  return request(`/skills/${encodeURIComponent(skillId)}`)
}

export function listAgentProfiles(): Promise<AgentProfile[]> {
  return request('/agent-profiles')
}

export function listCopyReviewRuns(): Promise<WorkflowRunSummary[]> {
  return request('/workflows/copy-review/runs')
}

export function startCopyReviewRun(brief: string): Promise<{ run_id: string }> {
  return request('/workflows/copy-review/runs/background', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ brief }),
  })
}

export async function cancelCopyReviewRun(runId: string): Promise<void> {
  const response = await fetch(
    `${API_BASE}/workflows/copy-review/runs/${runId}/cancel`,
    { method: 'POST' },
  )
  if (!response.ok) {
    throw await errorFrom(response)
  }
}

/** Returns the finished run, or null while the run is still in progress. */
export async function getCopyReviewRun(
  runId: string,
  signal?: AbortSignal,
): Promise<WorkflowRun | null> {
  const response = await fetch(`${API_BASE}/workflows/copy-review/runs/${runId}`, {
    signal,
  })
  if (response.status === 404) {
    return null
  }
  if (!response.ok) {
    throw await errorFrom(response)
  }
  return (await response.json()) as WorkflowRun
}
