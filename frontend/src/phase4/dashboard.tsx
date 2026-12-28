import { Activity as ActivityIcon, ArrowDownRight, ArrowRight, CalendarDays, CircleAlert, ClipboardList, UserRound, Wallet } from 'lucide-react'
import { Chart } from './chart'
import { Button } from '../components/ui/button'
import { employeeName, kinds, roleName, type Coverage, type ManagerData, type Report, type Schedule } from './data'
import { dateTime, dayIn, dayLabel, dayRange, money, shiftTime, weekDays } from './time'
import { Empty, Section, Status } from './ui'

export function BudgetBar({cost, budget, currency}: {cost: number; budget: number; currency: string}) {
  const percentage = budget ? cost / budget * 100 : 0
  const over = cost > budget
  return <>
    <div className="h-2 overflow-hidden rounded-full bg-neutral-100"><div className={'h-full rounded-full ' + (over ? 'bg-warning' : 'bg-accent')} style={{width: Math.min(100, budget ? percentage : cost ? 100 : 0) + '%'}} /></div>
    <div className="mt-2.5 flex flex-wrap justify-between gap-1 text-xs text-muted"><span>{money(cost, currency)} scheduled</span><span>{money(budget, currency)} budget{budget ? ' · ' + percentage.toFixed(1) + '% used' : ''}</span></div>
  </>
}

function totals(rows: Coverage[]) {
  return rows.reduce((result, row) => ({
    required: result.required + row.minimum_count,
    covered: result.covered + Math.min(row.covered_count, row.minimum_count),
  }), {required: 0, covered: 0})
}

export function Overview({data, today, schedule, todayReport, report, go}: {
  data: ManagerData; today: string; schedule?: Schedule; todayReport?: Report; report?: Report; go: (page: string) => void
}) {
  const {restaurant, dashboard, employees, requests, activity, schedules} = data
  const zone = restaurant.timezone_name
  const todayCoverage = totals((todayReport?.coverage ?? []).filter(row => dayIn(row.starts_at, zone) === today))
  const [todayStart, todayEnd] = dayRange(today, zone)
  const affected = new Set(requests.filter(item => item.status === 'approved').flatMap(item =>
    schedules.flatMap(schedule => schedule.assignments).filter(shift =>
      item.employee_id === shift.employee_id && item.payload.affected_assignment_ids?.includes(shift.id)
      && Date.parse(shift.starts_at) < todayEnd && Date.parse(shift.ends_at) > todayStart,
    ).map(shift => shift.id),
  ))
  const gap = Math.max(todayCoverage.required - todayCoverage.covered, affected.size)
  const pending = requests.filter(item => item.status === 'pending')
  const upcoming = schedules.filter(item => item.status === 'published').flatMap(item => item.assignments)
    .filter(shift => Date.parse(shift.starts_at) > Date.now())
    .sort((a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at)).slice(0, 5)
  const mcp = activity.filter(item => item.source === 'mcp').slice(0, 5)
  const roles = [...new Set(report?.coverage.map(row => row.role) ?? [])]
  const trend = schedule && weekDays(schedule.week_start).map(day => {
    const result = totals((report?.coverage ?? []).filter(row => dayIn(row.starts_at, zone) === day))
    return {label: dayLabel(day, {weekday: 'short'}), primary: result.covered, secondary: result.required}
  })
  return <div className="space-y-5">
    <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
      {[
        {label: 'Active employees', value: dashboard.active_employees, foot: 'Current restaurant roster', Icon: UserRound, path: 'employees'},
        {label: "Today's staffing coverage", value: todayCoverage.required ? Math.round(todayCoverage.covered / todayCoverage.required * 100) + '%' : '—', foot: todayCoverage.required ? todayCoverage.covered + ' of ' + todayCoverage.required + ' required positions' : 'No coverage report for today', Icon: CalendarDays, path: 'schedule'},
        {label: 'Open shifts today', value: todayCoverage.required || affected.size ? gap : '—', foot: 'Coverage gaps or approved absences', Icon: CircleAlert, path: 'requests'},
        {label: 'Weekly scheduled labor', value: report ? money(report.labor.cost_minor, restaurant.currency) : '—', foot: schedule ? 'Week of ' + dayLabel(schedule.week_start) : 'No schedule selected', Icon: Wallet, path: 'labor'},
      ].map(({label, value, foot, Icon, path}) => <button key={label} type="button" onClick={() => go(path)} className="p-card text-left transition hover:border-accent">
        <span className="flex items-start justify-between gap-2 text-xs font-medium text-muted sm:text-sm">{label}<Icon className="size-4 shrink-0 text-forest" aria-hidden /></span>
        <span className="mt-2 block text-xl font-semibold tracking-tight text-forest sm:text-2xl">{value}</span><span className="mt-1 block text-xs text-muted">{foot}</span>
      </button>)}
    </div>
    <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)]">
      <div className="space-y-5">
        <Section title="Weekly staffing" action={schedule && <span className="text-xs text-muted">Week of {dayLabel(schedule.week_start)}</span>}>
          {trend && report?.coverage.length ? <Chart data={trend} primary="Covered" secondary="Required" /> : <Empty>No staffing coverage is available for this week.</Empty>}
        </Section>
        <Section title="Coverage by department">
          {!roles.length ? <Empty>Set staffing requirements and validate a schedule to see coverage.</Empty> : <div className="space-y-4">
            {roles.map(role => {
              const data = totals(report!.coverage.filter(row => row.role === role))
              return <div key={role}><div className="mb-1.5 flex justify-between text-sm"><span>{roleName(role)}</span><span className="tabular-nums text-muted">{data.covered} / {data.required}</span></div>
                <div className="h-1.5 rounded-full bg-neutral-100"><div className="h-full rounded-full bg-accent" style={{width: data.covered / data.required * 100 + '%'}} /></div>
              </div>
            })}
          </div>}
        </Section>
        <Section title="Upcoming shifts" action={<Button variant="ghost" onClick={() => go('schedule')}>View schedule <ArrowRight className="size-4" /></Button>}>
          {!upcoming.length ? <Empty>No upcoming published shifts.</Empty> : <ul className="p-divide">
            {upcoming.map(shift => <li key={shift.id} className="p-row"><div><p className="font-medium">{employeeName(employees, shift.employee_id)}</p><p className="text-xs text-muted">{roleName(shift.required_role)} · {dayLabel(dayIn(shift.starts_at, zone))}</p></div><span className="text-xs text-muted">{shiftTime(shift.starts_at, shift.ends_at, zone)}</span></li>)}
          </ul>}
        </Section>
      </div>
      <div className="space-y-5">
        <Section title="Weekly labor budget">
          {report ? <BudgetBar cost={report.labor.cost_minor} budget={report.labor.budget_minor} currency={report.labor.currency} /> : <Empty>No weekly labor report.</Empty>}
        </Section>
        <Section title="Needs your attention" action={<Button variant="ghost" onClick={() => go('requests')}>Requests <ArrowRight className="size-4" /></Button>}>
          {!pending.length && !dashboard.pending_proposals && !gap ? <Empty>No requests, staffing gaps or proposals need review.</Empty> : <ul className="p-divide">
            {gap > 0 && <li><button className="p-row w-full text-left" type="button" onClick={() => go('schedule')}><span><span className="block font-medium">{gap} unfilled {gap === 1 ? 'position' : 'positions'}</span><span className="text-xs text-muted">Today's staffing</span></span><CircleAlert className="size-4 text-warning" /></button></li>}
            {pending.slice(0, 4).map(item => <li key={item.id}><button type="button" className="p-row w-full text-left" onClick={() => go('requests')}><span><span className="block font-medium">{kinds[item.kind] ?? item.kind}</span><span className="text-xs text-muted">{employeeName(employees, item.employee_id)}</span></span><ClipboardList className="size-4 text-muted" /></button></li>)}
            {!!dashboard.pending_proposals && <li><button type="button" className="p-row w-full text-left" onClick={() => go('requests')}>{dashboard.pending_proposals} pending proposals <ArrowRight className="size-4" /></button></li>}
          </ul>}
        </Section>
        <Section title="Recent MCP operations" action={<Button variant="ghost" onClick={() => go('activity')}>Activity <ActivityIcon className="size-4" /></Button>}>
          {!mcp.length ? <Empty>No MCP operations recorded yet.</Empty> : <ul className="p-divide">{mcp.map(item => <li key={item.id} className="p-row"><div className="min-w-0"><p className="truncate font-medium">{item.operation.replaceAll('_', ' ')}</p><p className="text-xs text-muted">{dateTime(item.created_at, zone)}</p></div><Status value={item.result} /></li>)}</ul>}
        </Section>
        <Section title="Quick navigation"><div className="grid grid-cols-2 gap-2">
          <Button variant="outline" onClick={() => go('employees')}>Team directory <UserRound className="size-4" /></Button>
          <Button variant="outline" onClick={() => go('labor')}>Labor analysis <ArrowDownRight className="size-4" /></Button>
        </div></Section>
      </div>
    </div>
  </div>
}
