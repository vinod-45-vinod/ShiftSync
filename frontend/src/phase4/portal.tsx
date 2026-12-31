import { useState, type FormEvent } from 'react'
import { ArrowRightLeft, CalendarDays, LogOut, UtensilsCrossed } from 'lucide-react'
import { Button } from '../components/ui/button'
import { AvailabilityPanel } from './employees'
import { kinds, roleName, useRead, useResource, work, type Availability, type Context, type Employee, type Mutate, type RequestItem, type Schedule, type Session, type Shift, type SwapOption } from './data'
import { dateTime, dayIn, dayLabel, monday, rememberWorkspaceView, shiftTime, wallToIso, weekDays, weekFromUrl } from './time'
import { Empty, ErrorNote, Loading, Section, Status } from './ui'
import { WeekControl } from './schedule'

type PortalData = { person: Employee; schedules: Schedule[]; requests: RequestItem[] }
type PortalPage = 'shifts' | 'requests' | 'availability'

export function EmployeeWorkspace({session, context, revision, mutate, busy, signOut}: {
  session: Session; context: Context; revision: number; mutate: Mutate; busy: boolean; signOut: () => void
}) {
  const token = session.access_token ?? ''
  const zone = context.timezone_name
  const read = useResource<PortalData>('employee-workspace', async signal => {
    const [person, schedules, requests] = await Promise.all([
      work<Employee>('/me', token, 'GET', undefined, signal),
      work<Schedule[]>('/schedules', token, 'GET', undefined, signal),
      work<RequestItem[]>('/requests', token, 'GET', undefined, signal),
    ])
    return {person, schedules, requests}
  }, revision, 20000)
  const availability = useRead<Availability[]>(read.data ? '/employees/' + read.data.person.id + '/availability' : undefined, token, revision)
  const [page, setPage] = useState<PortalPage>(() => {
    const selected = new URLSearchParams(location.search).get('employee_page')
    return selected === 'requests' || selected === 'availability' ? selected : 'shifts'
  })
  const [week, setWeek] = useState(weekFromUrl)
  const [swap, setSwap] = useState<{scheduleId: number; shift: Shift}>()
  const [error, setError] = useState('')
  const data = read.data
  const currentWeek = monday(dayIn(Date.now(), zone))
  const selectedWeek = week ?? currentWeek
  const selected = data?.schedules.find(item => item.week_start === selectedWeek)
  const next = data?.schedules.flatMap(item => item.assignments)
    .filter(item => Date.parse(item.starts_at) > Date.now()).sort((a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at))[0]
  const options = useRead<SwapOption[]>(swap ? '/schedules/' + swap.scheduleId + '/assignments/' + swap.shift.id + '/swap-options' : undefined, token, revision)

  function changePage(value: PortalPage) {
    rememberWorkspaceView({employee_page: value})
    setPage(value)
  }

  function changeWeek(value: string) {
    rememberWorkspaceView({week: value})
    setWeek(value)
  }

  async function requestLeave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const fields = new FormData(form)
    try {
      setError('')
      const starts_at = wallToIso(String(fields.get('start')), zone)
      const ends_at = wallToIso(String(fields.get('end')), zone)
      if (ends_at <= starts_at) throw new Error('End time must follow the start.')
      const result = await mutate('Request submitted for manager review.', () => work<RequestItem>('/requests/leave', token, 'POST', {
        kind: fields.get('kind'), starts_at, ends_at, note: fields.get('note'),
      }))
      if (result) form.reset()
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'Please check the request dates.') }
  }

  return <div className="min-h-screen bg-canvas">
    <header className="border-b border-line bg-white"><div className="mx-auto flex max-w-3xl items-center justify-between gap-3 px-4 py-3 sm:px-6">
      <div className="flex min-w-0 items-center gap-2.5"><span className="grid size-9 shrink-0 place-items-center rounded-lg bg-forest text-white"><UtensilsCrossed className="size-4" /></span><div className="min-w-0"><p className="font-semibold">ShiftSync</p><p className="truncate text-xs text-muted">{context.name}</p></div></div>
      <Button variant="outline" disabled={busy} onClick={signOut}><LogOut className="size-4" />Sign out</Button>
    </div></header>
    <main className="mx-auto max-w-3xl space-y-5 px-4 py-5 sm:px-6">
      <div><h1 className="text-xl font-semibold">Employee portal</h1><p className="mt-1 text-sm text-muted">{data?.person.name ?? session.email} · {zone}</p></div>
      <nav className="grid grid-cols-3 gap-1 rounded-lg border border-line bg-white p-1" aria-label="Employee navigation">
        {([['shifts', 'My shifts'], ['requests', 'Requests'], ['availability', 'Availability']] as const).map(([key, label]) =>
          <button key={key} type="button" aria-pressed={page === key} onClick={() => changePage(key)} className={'rounded-md px-1 py-2 text-sm font-semibold ' + (page === key ? 'bg-mint text-forest' : 'text-muted hover:bg-canvas')}>{label}</button>)}
      </nav>
      <ErrorNote>{read.error}</ErrorNote>
      {read.loading && <Loading />}
      {data && page === 'shifts' && <>
        <Section title="Next scheduled shift" action={<CalendarDays className="size-4 text-forest" />}>
          {next ? <div className="rounded-lg bg-mint p-4 text-forest"><p className="font-semibold">{roleName(next.required_role)}</p><p className="text-sm">{dateTime(next.starts_at, zone)} · {shiftTime(next.starts_at, next.ends_at, zone)}</p></div> : <Empty>No upcoming published shift.</Empty>}
        </Section>
        <Section title="Published weekly schedule">
          <WeekControl week={selectedWeek} today={currentWeek} onWeek={changeWeek} />
          <ul className="mt-3 p-divide">{weekDays(selectedWeek).map(day => {
            const shifts = selected?.assignments.filter(item => dayIn(item.starts_at, zone) === day) ?? []
            return <li key={day} className="py-3"><p className="text-sm font-semibold">{dayLabel(day, {weekday: 'long', day: 'numeric', month: 'short'})}</p>
              {shifts.length ? shifts.map(shift => <div key={shift.id} className="mt-2 flex flex-wrap items-center justify-between gap-2 text-sm">
                <span>{shiftTime(shift.starts_at, shift.ends_at, zone)} · {roleName(shift.required_role)}</span>
                {Date.parse(shift.starts_at) > Date.now() && <Button variant="outline" onClick={() => setSwap({scheduleId: selected!.id, shift})}><ArrowRightLeft className="size-4" />Request swap</Button>}
              </div>) : <p className="mt-1 text-xs text-muted">No published shift</p>}
            </li>
          })}</ul>
          {!selected && !!data.schedules.length && <Button variant="outline" onClick={() => changeWeek(data.schedules[0].week_start)}>Go to latest published week</Button>}
        </Section>
        {swap && <Section title="Request a shift swap">
          <div className="grid gap-2"><p className="text-sm text-muted">Your shift: {dateTime(swap.shift.starts_at, zone)}</p>
            {options.loading ? <Loading /> : options.error ? <ErrorNote>{options.error}</ErrorNote> : !options.data?.length ? <Empty>No matching colleague shifts in this published week.</Empty> :
              <form className="grid gap-3" onSubmit={async event => {
                event.preventDefault()
                const fields = new FormData(event.currentTarget)
                const result = await mutate('Swap request sent for colleague consent.', () => work<RequestItem>('/requests/swaps', token, 'POST', {
                  own_assignment_id: swap.shift.id, colleague_assignment_id: Number(fields.get('other')), note: fields.get('note'),
                }))
                if (result) { setSwap(undefined); changePage('requests') }
              }}><label className="label">Colleague shift<select name="other" required className="field" defaultValue=""><option value="">Select a shift</option>{options.data!.map(item => <option key={item.assignment_id} value={item.assignment_id}>{dateTime(item.starts_at, zone)} · {roleName(item.required_role)}</option>)}</select></label>
                <label className="label">Note<textarea name="note" className="field" maxLength={500} /></label><Button disabled={busy}>Send swap request</Button></form>}
            <div><Button variant="ghost" onClick={() => setSwap(undefined)}>Cancel swap</Button></div>
          </div>
        </Section>}
      </>}
      {data && page === 'requests' && <>
        <Section title="Request leave or report an absence">
          <form className="grid gap-3" onSubmit={requestLeave}>
            <label className="label">Request type<select name="kind" className="field"><option value="leave">Leave</option><option value="absence">Emergency absence</option></select></label>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="label">Starts ({zone})<input required type="datetime-local" name="start" className="field" /></label>
              <label className="label">Ends ({zone})<input required type="datetime-local" name="end" className="field" /></label>
            </div>
            <label className="label">Note<textarea name="note" maxLength={500} className="field" /></label>
            <ErrorNote>{error}</ErrorNote><div><Button disabled={busy}>Submit request</Button></div>
          </form>
        </Section>
        <Section title="Request status">
          {!data.requests.length ? <Empty>No requests submitted or awaiting your consent.</Empty> : <ul className="p-divide">{data.requests.map(item => <li key={item.id} className="p-row flex-wrap">
            <div><p className="font-semibold">{kinds[item.kind] ?? item.kind}</p><p className="text-xs text-muted">{item.note || dateTime(item.created_at, zone)}</p></div>
            <div className="flex flex-wrap gap-2"><Status value={item.status} />
              {item.kind === 'swap' && item.status === 'pending' && item.payload.peer_id === data.person.id && !item.payload.peer_consented && <>
                <Button variant="outline" disabled={busy} onClick={() => void mutate('Swap declined.', () => work('/requests/' + item.id + '/consent', token, 'POST', {approve: false}))}>Decline</Button>
                <Button disabled={busy} onClick={() => void mutate('Swap accepted. Manager approval is still required.', () => work('/requests/' + item.id + '/consent', token, 'POST', {approve: true}))}>Accept swap</Button>
              </>}
              {item.kind === 'swap' && item.status === 'pending' && item.payload.peer_consented && <span className="self-center text-xs text-muted">Awaiting manager approval</span>}
            </div>
          </li>)}</ul>}
        </Section>
      </>}
      {data && page === 'availability' && <Section title="My availability">
        {availability.loading ? <Loading /> : availability.error ? <ErrorNote>{availability.error}</ErrorNote> :
          <AvailabilityPanel rules={availability.data ?? []} busy={busy} employeeRequest submit={rule => mutate('Availability change sent for approval.', () => work<RequestItem>('/requests/availability', token, 'POST', rule))} />}
      </Section>}
    </main>
  </div>
}
