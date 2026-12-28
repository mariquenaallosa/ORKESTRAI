export const API_BASE = '/api'

export type Agent = { id: string; provider: string }

export type RunStatus = 'completed' | 'failed' | 'cancelled'

export type StepStatus = 'completed' | 'failed' | 'skipped' | 'cancelled'

export type ToolUse = {
  tool: string
  status: 'completed' | 'denied' | 'failed'
  output?: Record<string, number | string | null> | null
  reason?: DenialReason | null
}

export type DenialReason = 'not_assigned' | 'missing_permission'

/** A built-in workflow (`copy-review`, `create-reel`) or a saved workflow graph's id. */
export type WorkflowId = string

/**
 * The task a step or event belongs to: `copywriter` or `reviewer`, `render` or
 * `verify`, or a node id in a saved workflow graph.
 */
export type StepName = string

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

export const PROVIDERS = ['simulated', 'ollama'] as const
export type Provider = (typeof PROVIDERS)[number]

export type AgentLimits = { max_retries: number; timeout_seconds: number }

export type AgentProfile = {
  id: string
  name: string
  role: string
  description: string
  instructions: string
  provider: Provider
  /** Null uses the provider's default model. */
  model: string | null
  skills: string[]
  tools: string[]
  permissions: Record<string, boolean>
  limits: AgentLimits
  status: 'active' | 'disabled'
  /** The saved version; an edit sends the version it started from. */
  version: number
}

export type ToolSummary = {
  id: string
  name: string
  description: string
  permissions: string[]
}

/** Agents each workflow runs, by workflow id. */
export type WorkflowAgents = Record<string, string[]>

export type WorkflowNode = {
  id: string
  type: 'agent'
  agent: string
  position: { x: number; y: number }
}

export type WorkflowEdge = { source: string; target: string }

/** A workflow graph; `version` is the saved version an edit starts from. */
export type WorkflowGraph = {
  id: string
  name: string
  description: string
  nodes: WorkflowNode[]
  edges: WorkflowEdge[]
  version: number
}

export type WorkflowSummary = {
  id: string
  name: string
  description: string
  version: number
  builtin: boolean
}

export type WorkflowList = {
  workflows: WorkflowSummary[]
  issues: { file: string; error: string }[]
}

export type Validation = { valid: boolean; errors: string[] }

export type Team = { id: string; name: string; description: string; members: string[] }

export type TeamList = { teams: Team[]; issues: { file: string; error: string }[] }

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

function agentPath(agentId: string): string {
  return `/agent-profiles/${encodeURIComponent(agentId)}`
}

function sendJson<T>(path: string, method: 'POST' | 'PUT', body: unknown): Promise<T> {
  return request(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export function getAgentProfile(agentId: string): Promise<AgentProfile> {
  return request(agentPath(agentId))
}

export function createAgentProfile(profile: AgentProfile): Promise<AgentProfile> {
  return sendJson('/agent-profiles', 'POST', profile)
}

export function updateAgentProfile(profile: AgentProfile): Promise<AgentProfile> {
  return sendJson(agentPath(profile.id), 'PUT', profile)
}

export function duplicateAgentProfile(
  agentId: string,
  copy: { id: string; name?: string },
): Promise<AgentProfile> {
  return sendJson(`${agentPath(agentId)}/duplicate`, 'POST', copy)
}

export function listAgentVersions(agentId: string): Promise<AgentProfile[]> {
  return request(`${agentPath(agentId)}/versions`)
}

export function listWorkflowAgents(): Promise<WorkflowAgents> {
  return request('/workflow-agents')
}

export function listTools(): Promise<ToolSummary[]> {
  return request('/tools')
}

export function listTeams(): Promise<TeamList> {
  return request('/teams')
}

export function createTeam(team: Team): Promise<Team> {
  return sendJson('/teams', 'POST', team)
}

export function updateTeam(team: Team): Promise<Team> {
  return sendJson(`/teams/${encodeURIComponent(team.id)}`, 'PUT', team)
}

function definitionPath(workflowId: string): string {
  return `/workflow-definitions/${encodeURIComponent(workflowId)}`
}

export function listWorkflowDefinitions(): Promise<WorkflowList> {
  return request('/workflow-definitions')
}

export function getWorkflowDefinition(workflowId: string): Promise<WorkflowGraph> {
  return request(definitionPath(workflowId))
}

export function createWorkflowDefinition(graph: WorkflowGraph): Promise<WorkflowGraph> {
  return sendJson('/workflow-definitions', 'POST', graph)
}

export function updateWorkflowDefinition(graph: WorkflowGraph): Promise<WorkflowGraph> {
  return sendJson(definitionPath(graph.id), 'PUT', graph)
}

export function duplicateWorkflowDefinition(
  workflowId: string,
  copy: { id: string; name?: string },
): Promise<WorkflowGraph> {
  return sendJson(`${definitionPath(workflowId)}/duplicate`, 'POST', copy)
}

export function validateWorkflow(graph: WorkflowGraph): Promise<Validation> {
  return sendJson('/workflows/validate', 'POST', graph)
}

export function startGraphRun(workflowId: string, brief: string): Promise<{ run_id: string }> {
  return sendJson(`/workflows/${encodeURIComponent(workflowId)}/runs/background`, 'POST', {
    brief,
  })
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
  return `/workflows/${encodeURIComponent(workflow)}/runs/${encodeURIComponent(runId)}`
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
