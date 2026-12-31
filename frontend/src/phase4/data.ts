import { useEffect, useState } from 'react'
import { ApiError, message, request } from '../api'

export const API = '/api/workforce'
export const PASSWORD_MIN_LENGTH = 6
export const PASSWORD_MAX_LENGTH = 256
export const roles = {
  chef: 'Chef', server: 'Server', cashier: 'Cashier', cleaner: 'Cleaner',
  cook: 'Cook', host: 'Host', bartender: 'Bartender', dishwasher: 'Dishwasher',
}
export type Role = keyof typeof roles
export type Session = {
  access_token?: string; role: 'manager' | 'employee'; expires_at: string; expires_in?: number; email: string
}
export type Context = { name: string; timezone_name: string; currency: string; role: Session['role'] }
export type Restaurant = Omit<Context, 'role'> & { slug: string; weekly_budget_minor: number; enforce_budget: boolean }
export type Employee = { id: number; name: string; email: string; role: Role; status: 'draft' | 'active' | 'inactive'; hourly_wage_minor: number; max_weekly_hours: number }
export type Window = { start_time: string; end_time: string }
export type DayRule = { weekday: number | null; specific_date: string | null }
export type Availability = DayRule & { windows: Window[] }
export type Staffing = DayRule & Window & { id: number; role: Role; minimum_count: number }
export type Assignment = { employee_id: number; required_role: Role; starts_at: string; ends_at: string }
export type Shift = Assignment & { id: number; wage_minor: number | null }
export type Schedule = { id: number; week_start: string; version: number; status: 'draft' | 'published'; assignments: Shift[] }
export type RequestItem = { id: number; employee_id: number; kind: string; status: string; starts_at: string | null; ends_at: string | null; note: string; created_at: string; payload: { peer_id?: number; peer_consented?: boolean; mcp_recommendation?: { note: string }; affected_assignment_ids?: number[]; weekday?: number; specific_date?: string | null; windows?: Window[] } }
export type Coverage = { requirement_id: number; role: Role; starts_at: string; ends_at: string; minimum_count: number; covered_count: number }
export type Labor = { cost_minor: number; budget_minor: number; currency: string; remaining_minor: number; budget_enforced: boolean; by_role_minor: Record<string, number>; by_day_minor: Record<string, number> }
export type Report = { valid: boolean; issues: { code: string; detail: string }[]; labor: Labor; coverage: Coverage[] }
export type Dashboard = { active_employees: number; pending_requests: number; pending_proposals: number; draft_schedules: number; published_schedules: number }
export type Activity = { id: number; actor: string; source: string; operation: string; entity: string; entity_id: number | null; result: string; created_at: string }
export type Replacement = { assignment_id: number; employee_id: number }
export type Proposal = { id: number; schedule_id: number; base_version: number; status: string; changes: Replacement[]; created_at: string }
export type Candidate = { employee_id: number; name: string; hourly_wage_minor: number; projected_cost_minor: number; savings_minor: number }
export type CostPreview = { current_cost_minor: number; projected_cost_minor: number; savings_minor: number; validation: Report }
export type SwapOption = Pick<Shift, 'required_role' | 'starts_at' | 'ends_at'> & { assignment_id: number }
export type ManagerData = { restaurant: Restaurant; employees: Employee[]; schedules: Schedule[]; requests: RequestItem[]; activity: Activity[]; dashboard: Dashboard }

export function work<T>(path: string, token: string, method = 'GET', body?: object, signal?: AbortSignal) {
  return request<T>(API + path, token, {
    method, body: body === undefined ? undefined : JSON.stringify(body), signal,
    credentials: 'include', headers: { 'X-ShiftSync-Browser': '1' },
  })
}

export async function workspaceContext(session: Session, signal: AbortSignal): Promise<Context> {
  try {
    return await work<Context>('/context', session.access_token ?? '', 'GET', undefined, signal)
  } catch (failure) {
    if (!(failure instanceof ApiError) || failure.status !== 404) throw failure
    if (session.role !== 'manager') {
      throw new Error('The running backend needs to be restarted to load the employee workspace. Restart Uvicorn, then select Retry.')
    }
    const { name, timezone_name, currency } = await work<Restaurant>(
      '/restaurant', session.access_token ?? '', 'GET', undefined, signal,
    )
    return { name, timezone_name, currency, role: 'manager' }
  }
}

export function managerData(token: string, signal: AbortSignal): Promise<ManagerData> {
  return Promise.all([
    work<Restaurant>('/restaurant', token, 'GET', undefined, signal),
    work<Employee[]>('/employees', token, 'GET', undefined, signal),
    work<Schedule[]>('/schedules', token, 'GET', undefined, signal),
    work<RequestItem[]>('/requests', token, 'GET', undefined, signal),
    work<Activity[]>('/activity?limit=100', token, 'GET', undefined, signal),
    work<Dashboard>('/dashboard', token, 'GET', undefined, signal),
  ]).then(([restaurant, employees, schedules, requests, activity, dashboard]) => ({
    restaurant, employees, schedules, requests, activity, dashboard,
  }))
}

type ReadState<T> = { key: string; data?: T; error?: string; loading: boolean }

export function useResource<T>(key: string, load: (signal: AbortSignal) => Promise<T>, revision: number, interval = 0) {
  const [state, setState] = useState<ReadState<T>>({ key, loading: Boolean(key) })
  useEffect(() => {
    if (!key) return
    const controller = new AbortController()
    let pending = false
    const run = async () => {
      if (pending) return
      pending = true
      try {
        const data = await load(controller.signal)
        if (!controller.signal.aborted) setState({ key, data, loading: false })
      } catch (failure) {
        if (!controller.signal.aborted) setState(current => ({
          key, loading: false, error: message(failure), data: current.key === key ? current.data : undefined,
        }))
      } finally {
        pending = false
      }
    }
    void run()
    const refreshVisible = () => {
      if (document.visibilityState === 'visible') void run()
    }
    const timer = interval ? window.setInterval(refreshVisible, interval) : undefined
    if (interval) {
      document.addEventListener('visibilitychange', refreshVisible)
      window.addEventListener('focus', refreshVisible)
    }
    return () => {
      controller.abort()
      if (timer) window.clearInterval(timer)
      if (interval) {
        document.removeEventListener('visibilitychange', refreshVisible)
        window.removeEventListener('focus', refreshVisible)
      }
    }
  }, [key, revision, interval]) // The resource key identifies the request, including its parameters.
  return state.key === key ? state : { key, loading: Boolean(key) }
}

export function useRead<T>(path: string | undefined, token: string, revision: number, interval = 0) {
  const key = path ? token + '\u0000' + path : ''
  return useResource<T>(key, signal => work<T>(path!, token, 'GET', undefined, signal), revision, interval)
}

export type Mutate = <T>(label: string, action: () => Promise<T>) => Promise<T | undefined>
export const kinds: Record<string, string> = {
  leave: 'Leave request', absence: 'Emergency absence', swap: 'Shift swap', availability: 'Availability change',
}
export const weekdays = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
export const roleName = (role: string) => roles[role as Role] ?? role
export function employeeName(employees: Employee[], id: number) {
  return employees.find(person => person.id === id)?.name ?? 'Employee #' + id
}
export const assignment = ({employee_id, required_role, starts_at, ends_at}: Assignment): Assignment =>
  ({ employee_id, required_role, starts_at, ends_at })
