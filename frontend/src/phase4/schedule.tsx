import { useState, type FormEvent } from 'react'
import { CalendarPlus, ChevronLeft, ChevronRight, Plus, Send, Trash2 } from 'lucide-react'
import { Button } from '../components/ui/button'
import { assignment, roleName, work, type Assignment, type Employee, type ManagerData, type Mutate, type Report, type Schedule, type Shift } from './data'
import { addDays, dayIn, dayLabel, dayTimeIn, money, shiftBand, shiftTime, wallToIso, weekDays } from './time'
import { Empty, ErrorNote, Loading, Section, Sheet, Status } from './ui'

export function WeekControl({week, onWeek, today}: {week: string; onWeek: (week: string) => void; today: string}) {
  return <div className="flex flex-wrap items-center gap-2">
    <Button variant="outline" aria-label="Previous week" onClick={() => onWeek(addDays(week, -7))}><ChevronLeft className="size-4" /></Button>
    <span className="min-w-34 text-center text-sm font-semibold">{dayLabel(week)} – {dayLabel(addDays(week, 6))}</span>
    <Button variant="outline" aria-label="Next week" onClick={() => onWeek(addDays(week, 7))}><ChevronRight className="size-4" /></Button>
    <Button variant="ghost" onClick={() => onWeek(today)}>This week</Button>
  </div>
}

const shiftClass = { Morning: 'bg-mint text-forest', Afternoon: 'bg-amber-50 text-amber-900', Evening: 'bg-blue-50 text-blue-900' }
type Selection = { employeeId?: number; day: string; shift?: Shift; version: number }

export function WeeklySchedule({data, schedule, week, today, report, reportLoading, reportError, onWeek, token, mutate, busy, go}: {
  data: ManagerData; schedule?: Schedule; week: string; today: string; report?: Report; reportLoading?: boolean; reportError?: string;
  onWeek: (week: string) => void; token: string; mutate: Mutate; busy: boolean; go: (page: string) => void;
}) {
  const [editing, setEditing] = useState<Selection>()
  const [filter, setFilter] = useState('')
  const zone = data.restaurant.timezone_name
  const days = weekDays(week)
  const employees = data.employees.filter(person => (person.status === 'active' || schedule?.assignments.some(shift => shift.employee_id === person.id))
    && (person.name + ' ' + roleName(person.role)).toLowerCase().includes(filter.toLowerCase()))
  async function saveShift(selection: Selection, shift?: Assignment) {
    if (!schedule) return
    const list = schedule.assignments.filter(item => item.id !== selection.shift?.id).map(assignment)
    if (shift) list.push(shift)
    const saved = await mutate(shift ? 'Draft shift saved.' : 'Draft shift removed.', () =>
      work<Schedule>('/schedules/' + schedule.id, token, 'PUT', {version: selection.version, assignments: list}))
    if (saved) setEditing(undefined)
  }
  const currency = data.restaurant.currency

  return <div className="space-y-5">
    <div className="p-card flex flex-wrap items-center justify-between gap-3">
      <WeekControl week={week} onWeek={onWeek} today={today} />
      <div className="flex flex-wrap items-center gap-2">
        {schedule && <Status value={schedule.status} />}
        {schedule?.status === 'draft' && <Button disabled={busy} onClick={() => void mutate('Weekly schedule published.', () => work('/schedules/' + schedule.id + '/publish', token, 'POST', {version: schedule.version}))}><Send className="size-4" />Approve and publish</Button>}
        {!schedule && <Button disabled={busy} onClick={() => void mutate('Weekly draft created.', () => work('/schedules', token, 'POST', {week_start: week, assignments: []}))}><CalendarPlus className="size-4" />Create draft</Button>}
      </div>
    </div>
    {!schedule ? <Section title="Weekly calendar"><Empty>No schedule exists for this week. Create a draft to begin assigning shifts.</Empty></Section> : (
      <Section title="Weekly calendar" action={<div className="flex flex-wrap items-center gap-2">
        <input className="field w-44" aria-label="Filter calendar employees" placeholder="Find employee…" value={filter} onChange={event => setFilter(event.target.value)} />
        {schedule.status === 'draft' && <Button variant="outline" onClick={() => setEditing({day: week, version: schedule.version})}><Plus className="size-4" />Add shift</Button>}
        {schedule.status === 'published' && <Button variant="outline" onClick={() => go('requests')}>Propose replacement</Button>}
      </div>}>
        <div className="mb-3 flex flex-wrap gap-2 text-xs">
          {Object.entries(shiftClass).map(([label, style]) => <span key={label} className={'rounded px-2 py-1 ' + style}>{label}</span>)}
          <span className="py-1 text-muted">{zone} · Version {schedule.version}</span>
        </div>
        {!employees.length ? <Empty>No matching active employees or assigned shifts.</Empty> : (
          <div className="overflow-x-auto rounded-lg border border-line" tabIndex={0} aria-label="Scrollable weekly calendar">
            <table className="w-full min-w-[920px] table-fixed text-left text-xs">
              <thead className="bg-canvas"><tr><th scope="col" className="sticky left-0 z-10 w-39 bg-canvas p-3">Employee</th>
                {days.map(day => <th scope="col" key={day} className={'border-l border-line p-2.5 ' + (day === today ? 'bg-mint text-forest' : '')}><span className="block">{dayLabel(day, {weekday: 'short'})}</span><span className="text-muted">{dayLabel(day)}</span></th>)}
              </tr></thead>
              <tbody>{employees.map(person => <tr key={person.id} className="border-t border-line">
                <th scope="row" className="sticky left-0 z-10 bg-white p-3"><span className="block text-sm">{person.name}</span><span className="font-normal text-muted">{roleName(person.role)}</span></th>
                {days.map(day => {
                  const shifts = schedule.assignments.filter(item => item.employee_id === person.id && dayIn(item.starts_at, zone) === day)
                  return <td key={day} className="border-l border-line p-1.5 align-top">
                    {shifts.map(shift => {
                      const body = <><span className="block font-semibold">{shiftTime(shift.starts_at, shift.ends_at, zone)}</span><span>{roleName(shift.required_role)}</span></>
                      const style = 'mb-1 block w-full rounded-md p-1.5 text-left ' + shiftClass[shiftBand(shift.starts_at, zone)]
                      return schedule.status === 'draft' ? <button key={shift.id} aria-label={'Edit shift for ' + person.name + ' on ' + day} className={style} onClick={() => setEditing({employeeId: person.id, day, shift, version: schedule.version})}>{body}</button> : <div key={shift.id} className={style}>{body}</div>
                    })}
                    {!shifts.length && (schedule.status === 'draft' ? <button aria-label={'Add shift for ' + person.name + ' on ' + day} className="grid min-h-10 w-full place-items-center rounded text-muted hover:bg-mint hover:text-forest" onClick={() => setEditing({employeeId: person.id, day, version: schedule.version})}><Plus className="size-4" /></button> : <span className="block py-2 text-center text-muted">—</span>)}
                  </td>
                })}
              </tr>)}</tbody>
            </table>
          </div>
        )}
      </Section>
    )}
    {schedule && <div className="grid gap-5 lg:grid-cols-2">
      <Section title="Validation report">
        {reportLoading ? <Loading /> : reportError ? <ErrorNote>{reportError}</ErrorNote> : !report ? <Empty>No validation report.</Empty> :
          report.valid ? <p className="rounded-lg bg-mint p-3 text-sm font-semibold text-forest">No scheduling issues found.</p> :
            <ul className="max-h-56 space-y-2 overflow-auto">{report.issues.map((issue, index) => <li key={index} className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900"><strong className="capitalize">{issue.code}</strong> · {issue.detail}</li>)}</ul>}
      </Section>
      <Section title="Labor cost summary">
        {report ? <dl className="space-y-2 text-sm">{[['Scheduled cost', report.labor.cost_minor], ['Weekly budget', report.labor.budget_minor], ['Remaining', report.labor.remaining_minor]].map(([label, value]) => <div key={label} className="flex justify-between border-b border-line pb-2"><dt>{label}</dt><dd className="font-semibold">{money(Number(value), currency)}</dd></div>)}</dl> : <Empty>No labor report available.</Empty>}
      </Section>
    </div>}
    {schedule && editing && <ShiftEditor selection={editing} employees={data.employees.filter(person => person.status === 'active' || person.id === editing.employeeId)} zone={zone} busy={busy} onClose={() => setEditing(undefined)} save={shift => saveShift(editing, shift)} />}
  </div>
}

function ShiftEditor({selection, employees, zone, save, onClose, busy}: {
  selection: Selection; employees: Employee[]; zone: string; save: (shift?: Assignment) => Promise<void>; onClose: () => void; busy: boolean
}) {
  const shift = selection.shift
  const [error, setError] = useState('')
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    const fields = new FormData(event.currentTarget)
    try {
      const employee = employees.find(person => person.id === Number(fields.get('employee')))
      if (!employee) throw new Error('Select an employee.')
      const starts_at = wallToIso(String(fields.get('start')), zone)
      const ends_at = wallToIso(String(fields.get('end')), zone)
      if (ends_at <= starts_at) throw new Error('Shift end must follow the start. For overnight shifts, choose the next date.')
      await save({employee_id: employee.id, required_role: shift?.required_role ?? employee.role, starts_at, ends_at})
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not save the shift.')
    }
  }
  return <Sheet title={shift ? 'Edit draft shift' : 'Add shift'} onClose={onClose}>
    <form onSubmit={submit} className="grid gap-4">
      <label className="label">Assign to employee<select required className="field" name="employee" defaultValue={selection.employeeId ?? ''}>
        <option value="">Select employee</option>{employees.filter(person => !shift || person.role === shift.required_role).map(person => <option key={person.id} value={person.id}>{person.name} · {roleName(person.role)}</option>)}
      </select></label>
      <label className="label">Shift starts ({zone})<input required type="datetime-local" className="field" name="start" defaultValue={shift ? dayTimeIn(shift.starts_at, zone) : selection.day + 'T09:00'} /></label>
      <label className="label">Shift ends ({zone})<input required type="datetime-local" className="field" name="end" defaultValue={shift ? dayTimeIn(shift.ends_at, zone) : selection.day + 'T17:00'} /></label>
      <ErrorNote>{error}</ErrorNote>
      <div className="flex flex-wrap gap-2"><Button disabled={busy}>Save draft shift</Button>{shift && <Button type="button" variant="outline" disabled={busy} onClick={() => void save()}><Trash2 className="size-4" />Remove shift</Button>}</div>
    </form>
  </Sheet>
}
