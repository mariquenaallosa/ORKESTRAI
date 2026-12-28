export const API_BASE = '/api'

export type Agent = { id: string; provider: string }

export type RunStatus = 'completed' | 'failed' | 'cancelled'

export type StepStatus = 'completed' | 'failed' | 'skipped' | 'cancelled'

export type ToolUse = {
  tool: string
  status: 'completed' | 'denied' | 'failed'
  output?: Record<string, number | string> | null
  reason?: DenialReason | null
}

export type DenialReason = 'not_assigned' | 'missing_permission'

export type WorkflowId = 'copy-review' | 'create-reel'

/** The task a step or event belongs to. */
export type StepName = 'copywriter' | 'reviewer' | 'render' | 'verify'

export type WorkflowStep = {
  agent: StepName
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
  step: StepName | 'workflow'
  status:
    | StepStatus
    | 'started'
    | 'progress'
    | 'tool_completed'
    | 'tool_denied'
    | 'tool_failed'
  timestamp: string
  reason?: 'provider_error' | 'render_error' | DenialReason
  skills?: string[]
  tool?: string
  /** Real render progress from 0 to 1, on progress events only. */
  progress?: number
}

export type ReelBrief = { client_id: string; title: string; subtitle: string }

export type ReelFile = 'reel.mp4' | 'thumbnail.jpg'

export type BrandColors = {
  background: string
  surface: string
  primary: string
  accent: string
  text: string
  muted: string
}

export type SocialAccount = { network: string; handle: string }

/** A client profile from `client.yaml` plus its `brand.md` guide. */
export type Client = {
  id: string
  name: string
  activity: string[]
  colors: BrandColors
  fonts: string[]
  audience: string[]
  tone: string[]
  slogans: string[]
  forbidden_slogans: string[]
  restrictions: string[]
  social: SocialAccount[]
  brand: string
}

export type ClientList = {
  clients: { id: string; name: string }[]
  issues: { client: string; message: string }[]
}

export const ASSET_KINDS = ['logos', 'fonts', 'photos', 'videos', 'audio'] as const
export type AssetKind = (typeof ASSET_KINDS)[number]

export type Asset = { kind: AssetKind; name: string; size: number }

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

export function listClients(): Promise<ClientList> {
  return request('/clients')
}

function clientPath(clientId: string): string {
  return `/clients/${encodeURIComponent(clientId)}`
}

export function getClient(clientId: string): Promise<Client> {
  return request(clientPath(clientId))
}

export function createClient(client: Client): Promise<Client> {
  return request('/clients', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(client),
  })
}

export function updateClient(client: Client): Promise<Client> {
  return request(clientPath(client.id), {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(client),
  })
}

export function listAssets(clientId: string): Promise<Asset[]> {
  return request(`${clientPath(clientId)}/assets`)
}

export function uploadAsset(clientId: string, kind: AssetKind, file: File): Promise<Asset> {
  const form = new FormData()
  form.append('file', file)
  return request(`${clientPath(clientId)}/assets/${kind}`, { method: 'POST', body: form })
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

export function cancelCopyReviewRun(runId: string): Promise<void> {
  return cancelRun('copy-review', runId)
}

export function startReelRun(brief: ReelBrief): Promise<{ run_id: string }> {
  return request('/workflows/create-reel/runs/background', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(brief),
  })
}

export function cancelReelRun(runId: string): Promise<void> {
  return cancelRun('create-reel', runId)
}

/** Reel files are served only to the client the run belongs to. */
export function reelFileUrl(runId: string, clientId: string, file: ReelFile): string {
  const query = new URLSearchParams({ client_id: clientId })
  return `${API_BASE}/workflows/create-reel/runs/${runId}/files/${file}?${query}`
}

export function runPath(workflow: WorkflowId, runId: string): string {
  return `/workflows/${workflow}/runs/${runId}`
}

async function cancelRun(workflow: WorkflowId, runId: string): Promise<void> {
  const response = await fetch(`${API_BASE}${runPath(workflow, runId)}/cancel`, {
    method: 'POST',
  })
  if (!response.ok) {
    throw await errorFrom(response)
  }
}

/** Returns the finished run, or null while the run is still in progress. */
export function getCopyReviewRun(
  runId: string,
  signal?: AbortSignal,
): Promise<WorkflowRun | null> {
  return getRun('copy-review', runId, signal)
}

/** Returns the finished run, or null while the run is still in progress. */
export async function getRun(
  workflow: WorkflowId,
  runId: string,
  signal?: AbortSignal,
): Promise<WorkflowRun | null> {
  const response = await fetch(`${API_BASE}${runPath(workflow, runId)}`, { signal })
  if (response.status === 404) {
    return null
  }
  if (!response.ok) {
    throw await errorFrom(response)
  }
  return (await response.json()) as WorkflowRun
}
