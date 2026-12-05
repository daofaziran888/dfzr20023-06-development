/** 限航复核单专用接口封装：复核结论、许可、签出、出航回报、待办与断线查询。 */
import { fetchJson, request } from './client'

export interface NavObservation {
  obs_id: string
  segment_no: string
  monitor_area: string
  sampled_at: string | null
  recorded_at: string | null
  confirmed_at?: string | null
  wave_height_m: number
  wave_height?: string
  wind_level?: string
  recorder?: string
  source?: string
  status: string
  note?: string
}

export interface NavCheck {
  code: string
  label: string
  passed: boolean
  blocking: boolean
  detail: string
  [key: string]: unknown
}

export interface NavPermit {
  permit_no: string
  status: string
  issued_at?: string | null
  issued_by?: string | null
  based_on_obs_id?: string | null
  captain_accepted_at?: string | null
  captain_accepted_by?: string | null
  revoked_at?: string | null
  revoked_by?: string | null
  revoke_reason?: string | null
  closed_at?: string | null
}

export interface NavSignoutRequest {
  request_no: string
  client_request_id: string
  requested_at?: string
  channel?: string
  captain?: string
  status: string
  note?: string
  attempts?: number
  replayed?: boolean
  accepted_at?: string | null
  accepted_by?: string | null
  decision?: string | null
  blocked_at?: string
  blocked_by?: string
}

export interface NavTodo {
  todo_no: string
  type: string
  title: string
  assignee: string
  role?: string
  status: string
  priority?: string
  created_at: string
  ref?: string
  review_no?: string
  segment_no?: string
  detail?: string
  completed_at?: string
  complete_result?: string
  order_status?: string
}

export interface NavEvaluation {
  sea_verdict: string
  verdict: string
  can_issue_permit: boolean
  can_continue_signout: boolean
  already_departed: boolean
  wave_limit_m: number
  boundary_at?: string
  controlling_observation: NavObservation | null
  basis_observations: NavObservation[]
  pending_observations: NavObservation[]
  post_departure_observations: NavObservation[]
  ignored_other_area: NavObservation[]
  area_mismatch: NavObservation[]
  open_transit_permits: Array<Record<string, string>>
  active_other_permits: Array<Record<string, string>>
  checks: NavCheck[]
  blockers: Array<{ code: string; message: string }>
  responsible: { name: string; role: string }
  next_step: string
}

export interface NavEvent {
  at: string
  actor: string
  type: string
  detail: string
}

export interface NavOrder {
  id: number
  review_no: string
  status: string
  pending: boolean
  abnormal: boolean
  created_at?: string
  updated_at?: string
  segment_no: string
  segment_name?: string
  monitor_area: string
  area_code?: string
  ship_schedule_id?: number | null
  船名: string
  船号?: string
  船长?: string
  作业类型?: string
  planned_departure_at: string
  actual_departure_at?: string | null
  departure_reported_at?: string | null
  actual_return_at?: string | null
  departure_confirmed: boolean
  captain_departure_state?: string
  wave_limit_m: number
  restriction_standard?: string
  duty_dispatcher: string
  verifier_role?: string
  verdict?: string
  verdict_reason?: string
  controlling_obs_id?: string | null
  remark?: string
  observations: NavObservation[]
  permits: NavPermit[]
  signout_requests: NavSignoutRequest[]
  departure_reports?: Array<Record<string, unknown>>
  todos: NavTodo[]
  events: NavEvent[]
  delays?: Array<Record<string, unknown>>
  evaluation?: NavEvaluation
}

export interface NavActionResult {
  ok: boolean
  message: string
  order?: NavOrder
  decision?: NavEvaluation
  request?: NavSignoutRequest
  permit?: NavPermit
  observation?: NavObservation
  todo?: NavTodo
  replayed?: boolean
  reconciled?: string[]
  synced_at?: string
  actions?: string[]
  [key: string]: unknown
}

export interface NavMeta {
  ok: boolean
  wave_limit_m: number
  standard: string
  duty_dispatcher: string
  verifier_role: string
  time_fields: string[]
}

async function postJson<T>(path: string, body: Record<string, unknown> = {}): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  const data = (await response.json().catch(() => ({}))) as T & { detail?: string }
  if (!response.ok) {
    throw new Error(data.detail || `接口返回 ${response.status}，操作未完成`)
  }
  return data
}

export async function fetchNavMeta(): Promise<NavMeta> {
  return fetchJson<NavMeta>('/api/nav_review/meta')
}

export async function listNavOrders(): Promise<NavOrder[]> {
  const result = await fetchJson<{ ok: boolean; items: NavOrder[]; total: number }>(
    '/api/nav_review/orders',
  )
  return result.items
}

export async function getNavOrder(reviewNo: string): Promise<NavOrder> {
  const result = await fetchJson<{ ok: boolean; order: NavOrder }>(
    `/api/nav_review/orders/${encodeURIComponent(reviewNo)}`,
  )
  return result.order
}

export async function listNavTodos(): Promise<NavTodo[]> {
  const result = await fetchJson<{ ok: boolean; items: NavTodo[]; total: number }>(
    '/api/nav_review/todos',
  )
  return result.items
}

export function createNavOrder(values: Record<string, unknown>): Promise<NavActionResult> {
  return postJson<NavActionResult>('/api/nav_review/orders', values)
}

export function evaluateNavOrder(reviewNo: string, body: Record<string, unknown> = {}): Promise<NavActionResult> {
  return postJson<NavActionResult>(`/api/nav_review/orders/${encodeURIComponent(reviewNo)}/evaluate`, body)
}

export function issueNavPermit(reviewNo: string, body: Record<string, unknown> = {}): Promise<NavActionResult> {
  return postJson<NavActionResult>(`/api/nav_review/orders/${encodeURIComponent(reviewNo)}/permits`, body)
}

export function createSignoutRequest(reviewNo: string, body: Record<string, unknown>): Promise<NavActionResult> {
  return postJson<NavActionResult>(
    `/api/nav_review/orders/${encodeURIComponent(reviewNo)}/signout-requests`,
    body,
  )
}

export function acceptSignoutRequest(
  reviewNo: string,
  requestNo: string,
  body: Record<string, unknown> = {},
): Promise<NavActionResult> {
  return postJson<NavActionResult>(
    `/api/nav_review/orders/${encodeURIComponent(reviewNo)}/signout-requests/${encodeURIComponent(requestNo)}/accept`,
    body,
  )
}

export function reportDeparture(reviewNo: string, body: Record<string, unknown>): Promise<NavActionResult> {
  return postJson<NavActionResult>(
    `/api/nav_review/orders/${encodeURIComponent(reviewNo)}/departure-report`,
    body,
  )
}

export function revokeNavPermit(reviewNo: string, body: Record<string, unknown> = {}): Promise<NavActionResult> {
  return postJson<NavActionResult>(`/api/nav_review/orders/${encodeURIComponent(reviewNo)}/revoke-permit`, body)
}

export function delayNavOrder(reviewNo: string, body: Record<string, unknown> = {}): Promise<NavActionResult> {
  return postJson<NavActionResult>(`/api/nav_review/orders/${encodeURIComponent(reviewNo)}/delay`, body)
}

export function confirmNavReturn(reviewNo: string, body: Record<string, unknown> = {}): Promise<NavActionResult> {
  return postJson<NavActionResult>(`/api/nav_review/orders/${encodeURIComponent(reviewNo)}/confirm-return`, body)
}

export function createNavObservation(body: Record<string, unknown>): Promise<NavActionResult> {
  return postJson<NavActionResult>('/api/nav_review/observations', body)
}

export function confirmNavObservation(obsId: string, body: Record<string, unknown> = {}): Promise<NavActionResult> {
  return postJson<NavActionResult>(
    `/api/nav_review/observations/${encodeURIComponent(obsId)}/confirm`,
    body,
  )
}

export function completeNavTodo(todoNo: string, body: Record<string, unknown> = {}): Promise<NavActionResult> {
  return postJson<NavActionResult>(`/api/nav_review/todos/${encodeURIComponent(todoNo)}/complete`, body)
}

export function syncNav(): Promise<NavActionResult> {
  return postJson<NavActionResult>('/api/nav_review/sync', {})
}

export async function lookupSignout(key: string): Promise<NavActionResult> {
  return fetchJson<NavActionResult>(
    `/api/nav_review/signout-requests/lookup?key=${encodeURIComponent(key)}`,
  )
}

// ---------------- 船端离线队列与已领复核单缓存（localStorage） ----------------

const QUEUE_KEY = 'nav-departure-queue-v1'
const CACHED_ORDER_KEY = 'nav-cached-review-order-v1'

export interface QueuedDeparture {
  id: string
  reviewNo: string
  payload: Record<string, unknown>
  queuedAt: string
}

export function loadDepartureQueue(): QueuedDeparture[] {
  try {
    const raw = localStorage.getItem(QUEUE_KEY)
    return raw ? (JSON.parse(raw) as QueuedDeparture[]) : []
  } catch {
    return []
  }
}

export function saveDepartureQueue(queue: QueuedDeparture[]): void {
  localStorage.setItem(QUEUE_KEY, JSON.stringify(queue))
}

export function cacheReviewOrder(order: NavOrder): void {
  const snapshot = {
    review_no: order.review_no,
    segment_no: order.segment_no,
    monitor_area: order.monitor_area,
    船名: order.船名,
    船长: order.船长,
    planned_departure_at: order.planned_departure_at,
    wave_limit_m: order.wave_limit_m,
    restriction_standard: order.restriction_standard,
    permits: order.permits,
    cachedAt: new Date().toISOString(),
  }
  localStorage.setItem(CACHED_ORDER_KEY, JSON.stringify(snapshot))
}

export function loadCachedReviewOrder(): { review_no: string; cachedAt: string; permits: NavPermit[] } | null {
  try {
    const raw = localStorage.getItem(CACHED_ORDER_KEY)
    return raw ? (JSON.parse(raw) as { review_no: string; cachedAt: string; permits: NavPermit[] }) : null
  } catch {
    return null
  }
}

/** "2026-12-05 19:00" -> datetime-local 所需的 "2026-12-05T19:00"。 */
export function toDateTimeLocal(value: string | null | undefined): string {
  if (!value) return ''
  return value.replace(' ', 'T').slice(0, 16)
}

export function nowDateTimeLocal(): string {
  const d = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}
