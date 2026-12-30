export const API_BASE = '/api'

export type Agent = { id: string; provider: string }

export type RunStatus = 'completed' | 'failed' | 'cancelled' | 'interrupted'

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
  /** Tokens the provider reported; absent when it reported none. */
  usage?: TokenUsage
}

export type TokenUsage = {
  prompt_tokens: number | null
  completion_tokens: number | null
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
    | 'retrying'
    | 'interrupted'
    | 'resumed'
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

export type TemplateId = 'BrandReel' | 'TitleCard' | 'LowerThird'
export type FormatId = '9x16' | '4x5' | '1x1' | '16x9'
export type Caption = { start: number; end: number; text: string }

/** The confirmation recorded with every run that uses music. */
export const RIGHTS_CONFIRMATION = 'Tengo los derechos de uso de este audio'

export type Music = {
  file: string
  volume: number
  fade_seconds: number
  rights_confirmation: typeof RIGHTS_CONFIRMATION
}

/** What to produce. Only `client_id` and `title` are required. */
export type ReelBrief = {
  client_id: string
  title: string
  subtitle?: string
  template?: TemplateId
  text?: string
  name?: string
  role?: string
  formats?: FormatId[]
  fps?: number
  duration_seconds?: number
  campaign?: string
  logo?: string
  captions?: Caption[]
  music?: Music
}

export type TemplateCatalog = {
  templates: { id: TemplateId; name: string; description: string; fields: string[] }[]
  formats: { id: FormatId; width: number; height: number }[]
  frame_rates: number[]
  min_duration_seconds: number
  max_duration_seconds: number
}

export type ReelRunSummary = WorkflowRunSummary & {
  title: string
  campaign: string
  formats: FormatId[]
}

/** A file of a reel run, such as `reel.mp4` or `thumbnail-1x1.jpg`. */
export type ReelFile = string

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

export const PROVIDERS = ['simulated', 'ollama', 'openai-compatible'] as const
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

/**
 * Build an ApiError from a failed response. With `validationMessages`, FastAPI's
 * list of validation issues becomes their messages instead of a generic text.
 */
async function errorFrom(
  response: Response,
  { validationMessages = false } = {},
): Promise<ApiError> {
  let message = `Request failed with status ${response.status}.`
  try {
    const body: unknown = await response.json()
    if (typeof body === 'object' && body !== null && 'detail' in body) {
      if (typeof body.detail === 'string') {
        message = body.detail
      } else if (validationMessages && Array.isArray(body.detail)) {
        // FastAPI validation errors: show each message, without Pydantic's prefix.
        const messages = body.detail
          .map((item: unknown) =>
            typeof item === 'object' && item !== null && 'msg' in item ? String(item.msg) : '',
          )
          .filter(Boolean)
          .map((text: string) => text.replace(/^Value error, /, ''))
        if (messages.length > 0) {
          message = messages.join(' ')
        }
      }
    }
  } catch {
    // Keep the generic message when the body is not JSON.
  }
  return new ApiError(response.status, message)
}

async function request<T>(
  path: string,
  init?: RequestInit,
  options?: { validationMessages?: boolean },
): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, init)
  if (!response.ok) {
    throw await errorFrom(response, options)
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

/** Resumes an interrupted run from its last checkpointed step. */
export function resumeRun(workflow: WorkflowId, runId: string): Promise<{ run_id: string }> {
  return request(`${runPath(workflow, runId)}/resume`, { method: 'POST' })
}

export function startReelRun(brief: ReelBrief): Promise<{ run_id: string }> {
  return request(
    '/workflows/create-reel/runs/background',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(brief),
    },
    { validationMessages: true },
  )
}

export function getCreativeTemplates(): Promise<TemplateCatalog> {
  return request('/creative/templates')
}

export function parseCaptionFile(file: File): Promise<{ captions: Caption[] }> {
  const form = new FormData()
  form.append('file', file)
  return request('/creative/captions/parse', { method: 'POST', body: form })
}

/** Render one frame of the brief as PNG, without making the video. */
export async function previewFrame(preview: {
  brief: ReelBrief
  format?: FormatId
  seconds: number
}): Promise<Blob> {
  const response = await fetch(`${API_BASE}/creative/preview`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(preview),
  })
  if (!response.ok) {
    throw await errorFrom(response, { validationMessages: true })
  }
  return response.blob()
}

export function listReelRuns(clientId: string): Promise<ReelRunSummary[]> {
  const query = new URLSearchParams({ client_id: clientId })
  return request(`/workflows/create-reel/runs?${query}`)
}

export function cancelReelRun(runId: string): Promise<void> {
  return cancelRun('create-reel', runId)
}

/** Reel files are served only to the client the run belongs to. */
export function reelFileUrl(runId: string, clientId: string, file: ReelFile): string {
  const query = new URLSearchParams({ client_id: clientId })
  return `${API_BASE}/workflows/create-reel/runs/${runId}/files/${encodeURIComponent(file)}?${query}`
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

export const POST_STATUSES = [
  'draft',
  'pending_approval',
  'approved',
  'scheduled',
  'published',
  'failed',
  'rejected',
  'cancelled',
] as const
export type PostStatus = (typeof POST_STATUSES)[number]

/** Only the simulated publisher is configured; the others are refused. */
export const PUBLISHERS = ['simulated', 'meta', 'tiktok', 'youtube'] as const
export type PublisherId = (typeof PUBLISHERS)[number]

export type PostInput = {
  client_id: string
  network: string
  account: string
  text: string
  run_id: string | null
  media_file: string | null
  /** ISO 8601 with a time zone; the backend stores it in UTC. */
  scheduled_at: string
  publisher: PublisherId
}

export type SocialPost = Omit<PostInput, 'publisher'> & {
  post_id: string
  publisher: string
  status: PostStatus
  version: number
  approved_by: string | null
  result: { message: string; simulated: boolean; published_externally: boolean } | null
  created_at: string
  updated_at: string
  published_at: string | null
}

export type PostEvent = {
  post_id: string
  sequence: number
  action: string
  from_status: PostStatus | null
  to_status: PostStatus
  actor: 'user' | 'scheduler' | 'publisher'
  reason: string | null
  timestamp: string
}

const POSTS = '/social/posts'

function postPath(postId: string, action = ''): string {
  return `${POSTS}/${encodeURIComponent(postId)}${action}`
}

function sendPost<T>(path: string, method: 'POST' | 'PUT', body: unknown): Promise<T> {
  return request(
    path,
    { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) },
    { validationMessages: true },
  )
}

export function listPosts(
  clientId: string,
  { network, start, end }: { network?: string; start?: string; end?: string } = {},
): Promise<SocialPost[]> {
  const query = new URLSearchParams({ client_id: clientId })
  if (network) query.set('network', network)
  if (start) query.set('start', start)
  if (end) query.set('end', end)
  return request(`${POSTS}?${query}`)
}

export function createPost(post: PostInput): Promise<SocialPost> {
  return sendPost(POSTS, 'POST', post)
}

export function updatePost(postId: string, post: PostInput, version: number): Promise<SocialPost> {
  return sendPost(postPath(postId), 'PUT', { ...post, version })
}

export function submitPost(postId: string): Promise<SocialPost> {
  return sendPost(postPath(postId, '/submit'), 'POST', {})
}

export function approvePost(postId: string, approvedBy: string): Promise<SocialPost> {
  return sendPost(postPath(postId, '/approve'), 'POST', { approved_by: approvedBy, confirm: true })
}

export function rejectPost(postId: string, reason: string): Promise<SocialPost> {
  return sendPost(postPath(postId, '/reject'), 'POST', { reason })
}

export function cancelPost(postId: string): Promise<SocialPost> {
  return sendPost(postPath(postId, '/cancel'), 'POST', { confirm: true })
}

export function postHistoryStreamUrl(postId: string): string {
  return `${API_BASE}${postPath(postId, '/history/stream')}`
}
