import { useCallback, useEffect, useState } from 'react'
import { Activity, Bell, CalendarDays, ClipboardList, LayoutGrid, LogOut, Menu, Settings as SettingsIcon, Users, UtensilsCrossed, Wallet, X } from 'lucide-react'
import { Button } from './components/ui/button'
import { WorkspaceAccess } from './access'
import { ApiError, message } from './api'
import { ActivityPage, LaborPage, Requests } from './phase4/planning'
import { Overview } from './phase4/dashboard'
import { Team } from './phase4/employees'
import { EmployeeWorkspace } from './phase4/portal'
import { WeeklySchedule } from './phase4/schedule'
import { Settings } from './phase4/settings'
import { managerData, useRead, useResource, work, workspaceContext, type Context, type Mutate, type Report, type Session } from './phase4/data'
import { dayIn, dayLabel, monday, rememberWorkspaceView, weekFromUrl } from './phase4/time'
import { ErrorNote, Loading, Toast } from './phase4/ui'

const pages = [
  { id: 'overview', name: 'Operations dashboard', short: 'Overview', description: 'Staffing, labor and the decisions that need your attention.', Icon: LayoutGrid },
  { id: 'schedule', name: 'Weekly schedule', short: 'Schedule', description: 'Assign shifts, check coverage and publish your weekly roster.', Icon: CalendarDays },
  { id: 'employees', name: 'Employees', short: 'Employees', description: 'Manage your team, review drafts and set employee availability.', Icon: Users },
  { id: 'requests', name: 'Requests', short: 'Requests', description: 'Review absences, shift swaps, availability and schedule changes.', Icon: ClipboardList },
  { id: 'labor', name: 'Labor costs', short: 'Labor costs', description: 'Track weekly spend and compare staffing alternatives.', Icon: Wallet },
  { id: 'activity', name: 'MCP activity', short: 'MCP activity', description: 'Review connector operations and connect Claude to ShiftSync.', Icon: Activity },
  { id: 'settings', name: 'Settings', short: 'Settings', description: 'Manage restaurant details, staffing requirements and labor policy.', Icon: SettingsIcon },
] as const

function routePage() {
  const id = new URLSearchParams(location.search).get('page')
  return pages.find(candidate => candidate.id === id) ?? pages[0]
}

export function Workforce() {
  const [session, setSession] = useState<Session>()
  const [checkingSession, setCheckingSession] = useState(() => !new URLSearchParams(location.hash.slice(1)).has('invite'))
  const [restoreError, setRestoreError] = useState('')
  const [restoreAttempt, setRestoreAttempt] = useState(0)
  const [pending, setPending] = useState(false)
  const [notice, setNotice] = useState<{ text: string; error?: boolean }>()
  const [revision, setRevision] = useState(0)
  const context = useResource(
    session?.expires_at ?? '', signal => workspaceContext(session!, signal), revision,
  )
  const notify = useCallback((text: string, error = false) => setNotice({text, error}), [])
  const dismiss = useCallback(() => setNotice(undefined), [])

  useEffect(() => {
    if (new URLSearchParams(location.hash.slice(1)).has('invite')) return
    const controller = new AbortController()
    setCheckingSession(true)
    setRestoreError('')
    void work<Session>('/auth/session', '', 'GET', undefined, controller.signal)
      .then(result => {
        if (!controller.signal.aborted) {
          rememberWorkspaceView({})
          setSession(result)
        }
      })
      .catch(failure => {
        if (!controller.signal.aborted && !(failure instanceof ApiError && failure.status === 401)) {
          setRestoreError(message(failure))
        }
      })
      .finally(() => { if (!controller.signal.aborted) setCheckingSession(false) })
    return () => controller.abort()
  }, [restoreAttempt])

  useEffect(() => { document.title = 'Workforce · ShiftSync' }, [])
  useEffect(() => {
    if (!session) return
    const remainingMs = session.expires_in === undefined
      ? Date.parse(session.expires_at) - Date.now()
      : session.expires_in * 1000
    const timer = window.setTimeout(() => {
      setSession(undefined)
      notify('Your session expired. Please sign in again.', true)
    }, Math.max(0, remainingMs))
    return () => window.clearTimeout(timer)
  }, [session, notify])

  const mutate: Mutate = async (label, action) => {
    setPending(true)
    try {
      const result = await action()
      notify(label)
      setRevision(current => current + 1)
      return result
    } catch (failure) {
      notify(message(failure), true)
      setRevision(current => current + 1)
    } finally {
      setPending(false)
    }
  }

  async function signOut() {
    if (!session) return
    setPending(true)
    try {
      await work('/auth/logout', session.access_token ?? '', 'POST')
      history.replaceState(null, '', '/')
      setSession(undefined)
      setNotice(undefined)
    } catch (failure) {
      notify(message(failure), true)
    } finally {
      setPending(false)
    }
  }

  const restaurant = context.data
  return <>
    {checkingSession ? <main className="mx-auto max-w-xl px-4 py-12"><Loading /></main>
    : restoreError ? <main className="mx-auto max-w-xl px-4 py-12"><ErrorNote retry={() => setRestoreAttempt(attempt => attempt + 1)}>{restoreError}</ErrorNote></main>
    : !session ? <WorkspaceAccess onSession={result => {
      rememberWorkspaceView({})
      setSession(result)
      setRevision(current => current + 1)
    }} /> : !restaurant ? <main className="mx-auto max-w-xl px-4 py-12">
      {context.error ? <><ErrorNote retry={() => setRevision(current => current + 1)}>{context.error}</ErrorNote><Button className="mt-4" variant="outline" onClick={signOut}>Sign out</Button></> : <Loading />}
    </main> : restaurant.role === 'manager' ?
      <ManagerWorkspace session={session} context={restaurant} revision={revision} reload={() => setRevision(current => current + 1)} busy={pending} mutate={mutate} notify={notify} signOut={signOut} /> :
      <EmployeeWorkspace session={session} context={restaurant} revision={revision} busy={pending} mutate={mutate} signOut={signOut} />}
    <Toast notice={notice} onClose={dismiss} />
  </>
}

function Brand() {
  return <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-forest text-white"><UtensilsCrossed className="size-4" aria-hidden /></span>
}

function ManagerWorkspace({session, context, revision, reload, busy, mutate, notify, signOut}: {
  session: Session; context: Context; revision: number; reload: () => void; busy: boolean;
  mutate: Mutate; notify: (text: string, error?: boolean) => void; signOut: () => void
}) {
  const [page, setPage] = useState(routePage)
  const [drawer, setDrawer] = useState(false)
  const [notifications, setNotifications] = useState(false)
  const [week, setWeek] = useState(weekFromUrl)
  const [employee, setEmployee] = useState<number | 'new'>()
  const token = session.access_token ?? ''
  const read = useResource('manager-workspace', signal => managerData(token, signal), revision, 15000)
  const data = read.data
  const today = dayIn(Date.now(), context.timezone_name)
  const currentWeek = monday(today)
  const todaySchedule = data?.schedules.find(item => item.week_start === currentWeek)
  const selectedWeek = week ?? todaySchedule?.week_start ?? data?.schedules[0]?.week_start ?? currentWeek
  const schedule = data?.schedules.find(item => item.week_start === selectedWeek)
  const validation = useRead<Report>(schedule && ['overview', 'schedule', 'labor'].includes(page.id)
    ? '/schedules/' + schedule.id + '/validation' : undefined, token, revision + (schedule?.version ?? 0), 15000)
  const todayValidation = useRead<Report>(page.id === 'overview' && todaySchedule && todaySchedule.id !== schedule?.id
    ? '/schedules/' + todaySchedule.id + '/validation' : undefined, token, revision + (todaySchedule?.version ?? 0), 15000)
  const pendingItems = (data?.dashboard.pending_requests ?? 0) + (data?.dashboard.pending_proposals ?? 0)
  const hasMcp = data?.activity.some(item => item.source === 'mcp' && item.result === 'success')
  const initials = session.email.slice(0, 2).toUpperCase()

  useEffect(() => {
    const onHistory = () => { setPage(routePage()); setWeek(weekFromUrl()); setDrawer(false); setNotifications(false) }
    const onEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { setDrawer(false); setNotifications(false) }
    }
    window.addEventListener('popstate', onHistory)
    window.addEventListener('keydown', onEscape)
    return () => {
      window.removeEventListener('popstate', onHistory)
      window.removeEventListener('keydown', onEscape)
    }
  }, [])

  function go(id: string) {
    const target = pages.find(candidate => candidate.id === id) ?? pages[0]
    if (target.id !== page.id) rememberWorkspaceView({page: target.id}, true)
    setPage(target)
    setDrawer(false)
    setNotifications(false)
    setEmployee(undefined)
  }

  function changeWeek(value: string) {
    rememberWorkspaceView({week: value})
    setWeek(value)
  }

  const props = data && {data, token, revision, schedule, week: selectedWeek, today: currentWeek, onWeek: changeWeek, mutate, busy}
  const menu = <nav className="space-y-1" aria-label="Manager navigation">{pages.map(({id, short, Icon}) =>
    <button key={id} type="button" title={short} aria-current={page.id === id ? 'page' : undefined}
      className={'p-nav ' + (page.id === id ? 'p-nav-active' : '')} onClick={() => go(id)}>
      <Icon aria-hidden className="size-[17px] shrink-0" /><span>{short}</span>
    </button>
  )}</nav>

  return <div className="min-h-screen bg-canvas">
    {drawer && <button type="button" className="fixed inset-0 z-30 bg-ink/30 lg:hidden" onClick={() => setDrawer(false)} aria-label="Close navigation overlay" />}
    <aside className={'fixed inset-y-0 left-0 z-40 flex w-56 flex-col border-r border-line bg-white lg:visible lg:translate-x-0 ' + (drawer ? 'visible translate-x-0' : 'invisible -translate-x-full')} aria-label="ShiftSync navigation">
      <div className="flex items-center gap-2.5 border-b border-line px-4 py-4"><Brand /><div className="min-w-0 flex-1"><p className="font-semibold">ShiftSync</p><p className="truncate text-xs text-muted">{context.name}</p></div>
        <button type="button" className="rounded p-1 text-muted lg:hidden" aria-label="Close navigation" onClick={() => setDrawer(false)}><X className="size-4" /></button>
      </div>
      <div className="flex-1 overflow-y-auto px-3 py-4"><p className="mb-2 px-2.5 text-xs font-semibold uppercase tracking-wide text-muted">Workspace</p>{menu}</div>
      <div className="border-t border-line p-3"><a className="p-nav" href="/?view=directory">Legacy token directory</a></div>
    </aside>
    <div className="lg:ml-56">
      <header className="sticky top-0 z-20 flex min-h-15 items-center justify-between gap-2 border-b border-line bg-white px-3 py-2 sm:px-6">
        <div className="flex min-w-0 items-center gap-2"><Button variant="ghost" className="lg:hidden" aria-label="Open navigation" aria-expanded={drawer} onClick={() => setDrawer(true)}><Menu className="size-5" /></Button>
          <p className="hidden truncate text-sm font-medium text-muted sm:block">{dayLabel(today, {weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'})}</p>
          <p className="truncate text-sm font-medium text-muted sm:hidden">{dayLabel(today)}</p>
        </div>
        <div className="flex shrink-0 items-center gap-1.5 sm:gap-3">
          <span className="hidden items-center gap-1.5 rounded-full bg-canvas px-2.5 py-1 text-xs font-medium text-muted md:flex" title={hasMcp ? 'Successful MCP activity recorded' : 'No successful MCP activity recorded'}>
            <span className={'size-1.5 rounded-full ' + (read.error ? 'bg-error' : read.data ? 'bg-accent' : 'bg-warning')} />{read.error ? 'API interrupted' : read.data ? 'API connected' : 'Connecting'} · MCP {hasMcp ? 'activity recorded' : 'awaiting activity'}
          </span>
          <div className="relative"><Button variant="ghost" aria-label="Notifications" aria-expanded={notifications} className="relative" onClick={() => setNotifications(!notifications)}><Bell className="size-[17px]" />{!!pendingItems && <span aria-hidden className="absolute right-2 top-2 size-1.5 rounded-full bg-warning" />}</Button>
            {notifications && <div className="absolute right-0 top-11 z-20 w-64 rounded-xl border border-line bg-white p-4 shadow-lg">
              <p className="font-semibold">Notifications</p><p className="my-2 text-sm text-muted">{pendingItems ? pendingItems + ' requests or proposals await review.' : 'Nothing is waiting for review.'}</p>
              <Button variant="outline" onClick={() => go('requests')}>View requests</Button>
            </div>}
          </div>
          <span title={session.email} aria-label={'Manager ' + session.email} className="grid size-8 place-items-center rounded-full bg-mint text-xs font-semibold text-forest">{initials}</span>
          <Button variant="ghost" aria-label="Sign out" onClick={signOut}><LogOut className="size-4" /></Button>
        </div>
      </header>
      <main className="mx-auto max-w-[1480px] px-4 py-5 sm:px-6 lg:px-7">
        <div className="mb-5"><p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">Workspace / {page.short}</p>
          <h1 className="text-[25px] font-semibold tracking-tight text-forest">{page.name}</h1><p className="mt-1 text-sm text-muted">{page.description}</p>
        </div>
        <ErrorNote retry={reload}>{read.error}</ErrorNote>
        {read.loading && <Loading />}
        {props && data && page.id === 'overview' && <>
          {!data.schedules.length && <section className="p-card mb-5">
            <h2 className="font-semibold text-forest">Getting started</h2>
            <p className="mt-1 text-sm text-muted">Workspace slug <strong>{data.restaurant.slug}</strong>. Keep it for your next login.</p>
            <ol className="mt-3 list-decimal space-y-1 pl-5 text-sm">
              <li><button className="text-forest hover:underline" onClick={() => go('settings')}>Configure restaurant settings, budget and staffing</button></li>
              <li><button className="text-forest hover:underline" onClick={() => go('employees')}>Add employees</button>{data.employees.length > 0 && ' ✓'}</li>
              <li><button className="text-forest hover:underline" onClick={() => go('employees')}>Set employee availability</button></li>
              <li><button className="text-forest hover:underline" onClick={() => go('settings')}>Connect Claude</button> (optional)</li>
              <li><button className="text-forest hover:underline" onClick={() => go('schedule')}>Create your first schedule</button></li>
            </ol>
          </section>}
          <Overview data={data} today={today} schedule={schedule} report={validation.data} todayReport={todaySchedule?.id === schedule?.id ? validation.data : todayValidation.data} go={go} />
        </>}
        {props && page.id === 'schedule' && <WeeklySchedule {...props} report={validation.data} reportLoading={validation.loading} reportError={validation.error} go={go} />}
        {data && page.id === 'employees' && <Team data={data} token={token} revision={revision} mutate={mutate} busy={busy} selectedId={employee} select={setEmployee} />}
        {props && page.id === 'requests' && <Requests {...props} />}
        {props && page.id === 'labor' && <LaborPage {...props} report={validation.data} />}
        {data && page.id === 'activity' && <ActivityPage data={data} notify={notify} />}
        {data && page.id === 'settings' && <Settings data={data} token={token} revision={revision} mutate={mutate} busy={busy} go={go} notify={notify} />}
      </main>
    </div>
  </div>
}
