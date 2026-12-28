import { useState } from 'react'
import { ArrowRightLeft, ClipboardCheck, Wallet } from 'lucide-react'
import { Chart } from './chart'
import { Button } from '../components/ui/button'
import { BudgetBar } from './dashboard'
import { employeeName, kinds, roleName, useRead, work, type Candidate, type CostPreview, type ManagerData, type Mutate, type Proposal, type Report, type Schedule } from './data'
import { dateTime, dayLabel, money, shiftTime, weekDays } from './time'
import { Empty, ErrorNote, Loading, Section, Setup, Status } from './ui'
import { WeekControl } from './schedule'

type Props = {
  data: ManagerData; token: string; revision: number; schedule?: Schedule; week: string; today: string;
  onWeek: (week: string) => void; mutate: Mutate; busy: boolean;
}

export function Requests({data, token, revision, schedule, week, today, onWeek, mutate, busy}: Props) {
  const [filter, setFilter] = useState('')
  const requests = data.requests.filter(item => !filter || filter === item.kind)
  const zone = data.restaurant.timezone_name
  const proposed = useRead<Proposal[]>(schedule ? '/schedules/' + schedule.id + '/proposals' : undefined, token, revision)
  return <div className="space-y-5">
    <Section title="Employee requests" action={<select className="field w-48" value={filter} onChange={event => setFilter(event.target.value)} aria-label="Filter request type">
      <option value="">All request types</option>{Object.entries(kinds).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </select>}>
      {!requests.length ? <Empty>No requests match this filter.</Empty> : <ul className="p-divide">
        {requests.map(item => <li key={item.id} className="p-row flex-wrap">
          <div className="min-w-[210px] flex-1">
            <p className="font-semibold">{kinds[item.kind] ?? item.kind} · {employeeName(data.employees, item.employee_id)}</p>
            <p className="text-xs text-muted">{item.starts_at && item.ends_at ? dateTime(item.starts_at, zone) + ' – ' + dateTime(item.ends_at, zone) : 'Submitted ' + dateTime(item.created_at, zone)}</p>
            {item.note && <p className="mt-1 text-sm text-muted">{item.note}</p>}
            {item.kind === 'swap' && item.status === 'pending' && <p className="mt-1 text-xs text-muted">{item.payload.peer_consented ? 'Colleague accepted' : 'Awaiting colleague consent'}</p>}
            {item.status === 'pending' && item.payload.mcp_recommendation && <p className="mt-1 text-xs text-muted">MCP recommendation{item.payload.mcp_recommendation.note && <> · {item.payload.mcp_recommendation.note}</>}</p>}
            {!!item.payload.affected_assignment_ids?.length && <p className="mt-1 text-xs font-medium text-amber-800">{item.payload.affected_assignment_ids.length} published assignments may need replacement.</p>}
            {item.kind === 'availability' && <p className="mt-1 text-xs text-muted">{item.payload.specific_date ?? (item.payload.weekday != null ? ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'][item.payload.weekday] : '')} · {item.payload.windows?.map(window => window.start_time.slice(0, 5) + '–' + window.end_time.slice(0, 5)).join(', ') || 'Unavailable'}</p>}
          </div>
          <div className="flex flex-wrap items-center gap-2"><Status value={item.status} />
            {item.status === 'pending' && <>
              <Button variant="outline" disabled={busy} onClick={() => void mutate('Request rejected.', () => work('/requests/' + item.id + '/decision', token, 'POST', {approve: false}))}>Reject</Button>
              <Button disabled={busy || (item.kind === 'swap' && !item.payload.peer_consented)} onClick={() => void mutate('Request approved.', () => work('/requests/' + item.id + '/decision', token, 'POST', {approve: true}))}>Approve</Button>
            </>}
          </div>
        </li>)}
      </ul>}
    </Section>
    <Section title="Schedule proposals" action={<WeekControl week={week} today={today} onWeek={onWeek} />}>
      {proposed.loading ? <Loading /> : proposed.error ? <ErrorNote>{proposed.error}</ErrorNote> : !proposed.data?.length ? <Empty>No proposals for this week. Claude or a manager can submit replacement changes.</Empty> : <ul className="p-divide">
        {proposed.data.map(item => <li key={item.id} className="p-row flex-wrap">
          <div>
            <p className="font-semibold">Proposal #{item.id} · {item.changes.length} {item.changes.length === 1 ? 'change' : 'changes'}</p>
            <p className="text-xs text-muted">{dateTime(item.created_at, zone)} · Version {item.base_version}</p>
            <ul className="my-2 space-y-1 text-xs text-muted">{item.changes.map(change => <li key={change.assignment_id}>Shift #{change.assignment_id} → {employeeName(data.employees, change.employee_id)}</li>)}</ul>
            {item.status === 'pending' && schedule && item.base_version !== schedule.version && <p className="text-xs text-amber-800">This proposal is stale. Submit a fresh comparison against the current schedule.</p>}
          </div>
          <div className="flex flex-wrap items-center gap-2"><Status value={item.status} />{item.status === 'pending' && <>
            <Button variant="outline" disabled={busy} onClick={() => void mutate('Proposal rejected.', () => work('/proposals/' + item.id + '/decision', token, 'POST', {approve: false}))}>Reject</Button>
            <Button disabled={busy || item.base_version !== schedule?.version} onClick={() => void mutate('Proposal approved and the schedule updated.', () => work('/proposals/' + item.id + '/decision', token, 'POST', {approve: true}))}><ClipboardCheck className="size-4" />Approve</Button>
          </>}</div>
        </li>)}
      </ul>}
    </Section>
    <Comparison key={schedule ? schedule.id + ':' + schedule.version : 'empty'} data={data} token={token} schedule={schedule} revision={revision} mutate={mutate} busy={busy} />
  </div>
}

function Comparison({data, token, schedule, revision, mutate, busy}: Omit<Props, 'week' | 'today' | 'onWeek'>) {
  const [assignmentId, setAssignmentId] = useState('')
  const [candidateId, setCandidateId] = useState<number>()
  const [preview, setPreview] = useState<CostPreview>()
  const [previewBusy, setPreviewBusy] = useState(false)
  const [error, setError] = useState('')
  const zone = data.restaurant.timezone_name
  const currency = data.restaurant.currency
  const candidates = useRead<Candidate[]>(schedule && assignmentId ? '/schedules/' + schedule.id + '/assignments/' + assignmentId + '/replacements' : undefined, token, revision)
  async function compare(id: number) {
    if (!schedule) return
    setCandidateId(id)
    setPreview(undefined)
    setError('')
    setPreviewBusy(true)
    try {
      setPreview(await work<CostPreview>('/schedules/' + schedule.id + '/cost-preview', token, 'POST', {
        version: schedule.version, changes: [{assignment_id: Number(assignmentId), employee_id: id}],
      }))
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'Could not compare costs.') }
    finally { setPreviewBusy(false) }
  }
  return <Section title="Compare replacement candidates">
    {!schedule?.assignments.length ? <Empty>Select a week with assignments to compare replacements.</Empty> : <div className="grid gap-4">
      <label className="label max-w-xl">Assignment<select aria-label="Assignment" className="field" value={assignmentId} disabled={previewBusy} onChange={event => {
        setAssignmentId(event.target.value); setCandidateId(undefined); setPreview(undefined); setError('')
      }}>
        <option value="">Select an assigned shift</option>{schedule.assignments.map(item => <option key={item.id} value={item.id}>
          {employeeName(data.employees, item.employee_id)} · {roleName(item.required_role)} · {dateTime(item.starts_at, zone)} · {shiftTime(item.starts_at, item.ends_at, zone)}
        </option>)}
      </select></label>
      {candidates.loading ? <Loading /> : candidates.error ? <ErrorNote>{candidates.error}</ErrorNote> : assignmentId && !candidates.data?.length ? <Empty>No eligible replacements passed the scheduling and budget rules.</Empty> :
        !!candidates.data?.length && <ul className="p-divide rounded-lg border border-line px-3">{candidates.data.map(candidate => <li key={candidate.employee_id} className="p-row flex-wrap">
          <div><p className="font-semibold">{candidate.name}</p><p className="text-xs text-muted">{money(candidate.hourly_wage_minor, currency)}/h · Projected {money(candidate.projected_cost_minor, currency)} · {candidate.savings_minor >= 0 ? 'Saves ' + money(candidate.savings_minor, currency) : 'Adds ' + money(-candidate.savings_minor, currency)}</p></div>
          <Button variant="outline" disabled={previewBusy || busy} onClick={() => void compare(candidate.employee_id)}>Compare</Button>
        </li>)}</ul>}
      <ErrorNote>{error}</ErrorNote>
      {previewBusy && <Loading />}
      {preview && <div className="rounded-lg bg-mint p-4 text-sm text-forest">
        <p className="font-semibold">Original {money(preview.current_cost_minor, currency)} → Proposed {money(preview.projected_cost_minor, currency)}</p>
        <p className="mt-1">{preview.savings_minor >= 0 ? 'Savings ' + money(preview.savings_minor, currency) : 'Additional cost ' + money(-preview.savings_minor, currency)} · {preview.validation.valid ? 'Coverage and rules passed' : 'Review schedule validation'}</p>
        <Button className="mt-3" disabled={busy || !candidateId || preview.validation.issues.some(issue => schedule.status === 'published' || issue.code !== 'coverage')} onClick={() => void mutate('Replacement proposal queued for approval.', async () => {
          await work('/schedules/' + schedule.id + '/proposals', token, 'POST', {version: schedule.version, changes: [{assignment_id: Number(assignmentId), employee_id: candidateId}]})
          setPreview(undefined)
          return true
        })}><ArrowRightLeft className="size-4" />Queue proposal</Button>
      </div>}
    </div>}
  </Section>
}

export function LaborPage(props: Props & {report?: Report}) {
  const {data, schedule, report, week, today, onWeek} = props
  const currency = data.restaurant.currency
  const byRole = Object.entries(report?.labor.by_role_minor ?? {})
  const daily = schedule && report?.labor.by_day_minor ? weekDays(schedule.week_start).map(day => ({
    label: dayLabel(day, {weekday: 'short'}), primary: report.labor.by_day_minor[day] ?? 0,
  })) : []
  return <div className="space-y-5">
    <Section title="Weekly labor budget" action={<WeekControl week={week} today={today} onWeek={onWeek} />}>
      {report ? <><strong className="mb-3 flex items-center gap-2 text-xl text-forest"><Wallet className="size-5" />{money(report.labor.cost_minor, currency)}</strong><BudgetBar cost={report.labor.cost_minor} budget={report.labor.budget_minor} currency={currency} /></> : <Empty>No labor report for this week.</Empty>}
    </Section>
    <div className="grid gap-5 lg:grid-cols-2">
      <Section title="Daily labor expenses">{daily.length ? <Chart data={daily} primary="Scheduled cost" format={value => money(value, currency)} /> : <Empty>No schedule to analyze.</Empty>}</Section>
      <Section title="Labor cost by role">{byRole.length ? <dl className="p-divide">
        {byRole.sort((a, b) => b[1] - a[1]).map(([role, value]) => <div key={role} className="p-row"><dt>{roleName(role)}</dt><dd className="font-semibold">{money(value, currency)}</dd></div>)}
      </dl> : <Empty>No assignment costs to break down.</Empty>}</Section>
    </div>
    <Comparison key={schedule ? schedule.id + ':' + schedule.version : 'empty'} {...props} />
  </div>
}

export function ActivityPage({data, notify}: {data: ManagerData; notify: (text: string, error?: boolean) => void}) {
  const [filter, setFilter] = useState('all')
  const rows = data.activity.filter(item => item.source === 'mcp' && (filter === 'all' || (filter === 'failure' ? ['error', 'failure'].includes(item.result) : item.result === 'success')))
  return <div className="space-y-5">
    <Section title="Tool execution log" action={<select className="field w-40" aria-label="Filter MCP results" value={filter} onChange={event => setFilter(event.target.value)}><option value="all">All results</option><option value="success">Success</option><option value="failure">Failure</option></select>}>
      {!rows.length ? <Empty>No matching MCP operations have been recorded.</Empty> : <div className="overflow-x-auto"><table className="w-full min-w-[580px] text-left text-sm">
        <thead className="bg-canvas text-xs text-muted"><tr>{['Tool / operation', 'Time', 'Result', 'Affected record'].map(label => <th key={label} className="p-2.5">{label}</th>)}</tr></thead>
        <tbody className="divide-y divide-line">{rows.map(item => <tr key={item.id}><td className="p-2.5 font-mono text-xs">{item.operation}</td>
          <td className="p-2.5">{dateTime(item.created_at, data.restaurant.timezone_name)}</td><td className="p-2.5"><Status value={item.result} /></td>
          <td className="p-2.5 capitalize">{item.entity}{item.entity_id ? ' #' + item.entity_id : ' —'}</td></tr>)}</tbody>
      </table></div>}
    </Section>
    <div className="grid gap-5 lg:grid-cols-2">
      <Section title="Connect Claude"><Setup notify={notify} /></Section>
      <Section title="Example prompts"><ul className="grid gap-3 text-sm text-muted">
        <li className="rounded-lg bg-canvas p-3">Create a draft server named Asha Demo with email asha-demo@example.com. Leave the record for manager review.</li>
        <li className="rounded-lg bg-canvas p-3">Check this week's schedule for coverage gaps and suggest a cheaper eligible replacement.</li>
        <li className="rounded-lg bg-canvas p-3">Draft next week's roster using the current staffing requirements and labor budget.</li>
      </ul></Section>
    </div>
  </div>
}
