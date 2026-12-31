import { useState, type FormEvent } from 'react'
import { Search, UserPlus } from 'lucide-react'
import { Button } from '../components/ui/button'
import { PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, roleName, roles, useRead, weekdays, work, type Availability, type Employee, type ManagerData, type Mutate } from './data'
import { money, minorFactor, toMinor } from './time'
import { Empty, ErrorNote, Loading, Section, Sheet, Status } from './ui'

export function Team({data, token, mutate, revision, busy, selectedId, select}: {
  data: ManagerData; token: string; mutate: Mutate; revision: number; busy: boolean;
  selectedId?: number | 'new'; select: (id?: number | 'new') => void;
}) {
  const [search, setSearch] = useState('')
  const [role, setRole] = useState('')
  const [status, setStatus] = useState('')
  const employees = data.employees.filter(person =>
    (person.name + ' ' + person.email).toLowerCase().includes(search.trim().toLowerCase())
    && (!role || role === person.role) && (!status || status === person.status))
  const selected = data.employees.find(person => person.id === selectedId)
  const currency = data.restaurant.currency
  return <>
    <Section title="Employee directory" action={<Button onClick={() => select('new')}><UserPlus className="size-4" />Add employee</Button>}>
      <div className="mb-4 grid gap-2 sm:grid-cols-[minmax(0,1fr)_170px_155px]">
        <div className="relative"><Search aria-hidden className="pointer-events-none absolute left-3 top-3 size-4 text-muted" /><input className="field pl-9" aria-label="Search employees" placeholder="Search name or email" value={search} onChange={event => setSearch(event.target.value)} /></div>
        <select className="field" aria-label="Filter by role" value={role} onChange={event => setRole(event.target.value)}><option value="">All roles</option>{Object.entries(roles).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select>
        <select className="field" aria-label="Filter by status" value={status} onChange={event => setStatus(event.target.value)}><option value="">All statuses</option><option value="active">Active</option><option value="draft">Draft</option><option value="inactive">Inactive</option></select>
      </div>
      {!employees.length ? <Empty>No employees match the current filters.</Empty> : <div className="overflow-x-auto">
        <table className="w-full min-w-[640px] text-left text-sm">
          <thead className="border-b border-line bg-canvas text-xs text-muted"><tr>{['Employee', 'Role', 'Status', 'Hourly wage', 'Weekly limit', ''].map((label, index) => <th key={index} className="px-3 py-2.5">{label}</th>)}</tr></thead>
          <tbody className="divide-y divide-line">{employees.map(person => <tr key={person.id}>
            <td className="px-3 py-3"><button type="button" className="font-semibold text-forest hover:underline" onClick={() => select(person.id)}>{person.name}</button><span className="block text-xs text-muted">{person.email}</span></td>
            <td className="px-3">{roleName(person.role)}</td><td className="px-3"><Status value={person.status} /></td><td className="px-3">{money(person.hourly_wage_minor, currency)}</td><td className="px-3">{person.max_weekly_hours} h</td>
            <td className="px-3"><Button variant="ghost" onClick={() => select(person.id)}>Details</Button></td>
          </tr>)}</tbody>
        </table>
      </div>}
    </Section>
    {(selected || selectedId === 'new') && <EmployeeEditor key={selectedId} employee={selected} token={token} currency={currency} revision={revision} mutate={mutate} busy={busy} close={() => select()} select={select} />}
  </>
}

function EmployeeEditor({employee, token, currency, revision, mutate, busy, close, select}: {
  employee?: Employee; token: string; currency: string; revision: number; mutate: Mutate; busy: boolean; close: () => void; select: (id: number) => void
}) {
  const [error, setError] = useState('')
  const [confirm, setConfirm] = useState(false)
  const [invitation, setInvitation] = useState('')
  const availability = useRead<Availability[]>(employee ? '/employees/' + employee.id + '/availability' : undefined, token, revision)
  const path = '/employees' + (employee ? '/' + employee.id : '')
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    const values = new FormData(event.currentTarget)
    try {
      const body = {
        name: String(values.get('name')).trim(), email: String(values.get('email')).trim(),
        role: values.get('role'), hourly_wage_minor: toMinor(values.get('wage'), currency),
        max_weekly_hours: Number(values.get('hours')),
      }
      if (!body.name) throw new Error('Enter an employee name.')
      const saved = await mutate(employee ? 'Employee details saved.' : 'Employee draft created.', () =>
        work<Employee>(path, token, employee ? 'PUT' : 'POST', body))
      if (saved && !employee) select(saved.id)
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'Enter valid details.') }
  }
  return <Sheet title={employee?.name ?? 'Add employee'} onClose={close}>
    {employee && <div className="flex items-center gap-2"><Status value={employee.status} />
      {employee.status === 'draft' && <Button disabled={busy} onClick={() => void mutate('Employee activated.', () => work<Employee>(path + '/approve', token, 'POST'))}>Activate profile</Button>}
    </div>}
    <form className="grid gap-3" onSubmit={save}>
      <label className="label">Full name<input className="field" name="name" required maxLength={100} defaultValue={employee?.name} /></label>
      <label className="label">Work email<input className="field" name="email" required type="email" defaultValue={employee?.email} /></label>
      <label className="label">Job role<select className="field" name="role" defaultValue={employee?.role ?? 'server'}>
        {Object.entries(roles).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      <div className="grid grid-cols-2 gap-3">
        <label className="label">Hourly wage ({currency})<input className="field" name="wage" type="number" required min="0" step={1 / minorFactor(currency)} defaultValue={(employee?.hourly_wage_minor ?? 0) / minorFactor(currency)} /></label>
        <label className="label">Weekly hour limit<input className="field" name="hours" type="number" required min="1" max="168" step="1" defaultValue={employee?.max_weekly_hours ?? 40} /></label>
      </div>
      <ErrorNote>{error}</ErrorNote><div><Button disabled={busy}>{employee ? 'Save employee' : 'Create draft'}</Button></div>
    </form>
    {employee && <Section title="Availability">
      {availability.loading ? <Loading /> : availability.error ? <ErrorNote>{availability.error}</ErrorNote> :
        <AvailabilityPanel rules={availability.data ?? []} busy={busy} submit={body =>
          mutate('Availability updated.', () => work<Availability>(path + '/availability', token, 'PUT', body))} />}
    </Section>}
    {employee?.status === 'active' && <Section title="Invite employee">
      <p className="mb-2 text-sm text-muted">Share a single-use link so the employee can set their own password. The link expires in 48 hours.</p>
      <Button disabled={busy} variant="outline" onClick={() => void mutate('Invitation created.', async () => {
        const result = await work<{token: string}>(path + '/invitation', token, 'POST')
        setInvitation(location.origin + '/#invite=' + result.token)
      })}>{invitation ? 'Replace invitation' : 'Create invitation'}</Button>
      {invitation && <div className="mt-2 flex gap-2">
        <input className="field" aria-label="Employee invitation link" readOnly value={invitation} onFocus={event => event.currentTarget.select()} />
        <Button variant="outline" disabled={busy} onClick={() => void mutate('Invitation link copied.', () => navigator.clipboard.writeText(invitation))}>Copy link</Button>
      </div>}
    </Section>}
    {employee?.status === 'active' && <form className="grid gap-2" onSubmit={event => {
      event.preventDefault()
      const form = event.currentTarget
      const password = new FormData(form).get('password')
      void mutate('Employee password saved.', async () => {
        await work(path + '/password', token, 'PUT', {password})
        form.reset()
        return true
      })
    }}>
      <label className="label">Employee portal password<input className="field" type="password" name="password" required minLength={PASSWORD_MIN_LENGTH} maxLength={PASSWORD_MAX_LENGTH} autoComplete="new-password" /></label>
      <div><Button disabled={busy} variant="outline">Set portal password</Button></div>
    </form>}
    {employee && employee.status !== 'inactive' && <div className="border-t border-line pt-4">
      {confirm ? <div className="space-y-2"><p className="text-sm text-muted">Deactivate this employee and end their portal access?</p><div className="flex gap-2">
        <Button disabled={busy} variant="outline" onClick={() => void mutate('Employee deactivated.', async () => {
          await work(path, token, 'DELETE')
          close()
          return true
        })}>Confirm deactivation</Button><Button variant="ghost" onClick={() => setConfirm(false)}>Cancel</Button>
      </div></div> : <Button variant="ghost" className="text-red-700" onClick={() => setConfirm(true)}>Deactivate employee</Button>}
    </div>}
  </Sheet>
}

export function AvailabilityPanel({rules, submit, busy, employeeRequest = false}: {
  rules: Availability[]; submit: (rule: Availability) => Promise<unknown>; busy: boolean; employeeRequest?: boolean
}) {
  const [editing, setEditing] = useState<Availability>()
  const time = (value: string) => value.slice(0, 5)
  return <div className="grid gap-3">
    {rules.length ? <ul className="p-divide">{rules.map(rule => <li key={rule.specific_date ?? rule.weekday} className="p-row">
      <span><span className="block font-medium">{rule.specific_date ?? weekdays[rule.weekday!]}</span><span className="text-xs text-muted">
        {rule.windows.length ? rule.windows.map(item => time(item.start_time) + '–' + time(item.end_time)).join(', ') : 'Unavailable'}
      </span></span>
      <Button variant="ghost" onClick={() => setEditing(rule)}>Edit</Button>
    </li>)}</ul> : <Empty>No availability has been recorded.</Empty>}
    {editing ? <AvailabilityForm key={editing.specific_date ?? editing.weekday} rule={editing} busy={busy} employeeRequest={employeeRequest} cancel={() => setEditing(undefined)} submit={async value => {
      if (await submit(value) !== undefined) setEditing(undefined)
    }} /> : <div><Button variant="outline" onClick={() => setEditing({weekday: 0, specific_date: null, windows: [{start_time: '09:00', end_time: '17:00'}]})}>Add availability</Button></div>}
  </div>
}

function AvailabilityForm({rule, busy, employeeRequest, submit, cancel}: {
  rule: Availability; busy: boolean; employeeRequest: boolean; submit: (rule: Availability) => Promise<void>; cancel: () => void
}) {
  const [dated, setDated] = useState(rule.specific_date !== null)
  const [windows, setWindows] = useState(rule.windows.map(item => ({ start_time: item.start_time.slice(0, 5), end_time: item.end_time.slice(0, 5) })))
  const [error, setError] = useState('')
  return <form className="grid gap-3 rounded-lg border border-line bg-canvas p-3" onSubmit={event => {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    if (windows.some(window => window.start_time === window.end_time)) {
      setError('A time window must start and end at different times.')
      return
    }
    setError('')
    void submit({weekday: dated ? null : Number(values.get('weekday')), specific_date: dated ? String(values.get('day')) : null, windows})
  }}>
    <label className="label">Repeats<select className="field" value={dated ? 'date' : 'weekly'} onChange={event => setDated(event.target.value === 'date')}><option value="weekly">Every week</option><option value="date">Specific date</option></select></label>
    {dated ? <label className="label">Date<input required type="date" className="field" name="day" defaultValue={rule.specific_date ?? ''} /></label> :
      <label className="label">Weekday<select className="field" name="weekday" defaultValue={rule.weekday ?? 0}>{weekdays.map((label, index) => <option key={label} value={index}>{label}</option>)}</select></label>}
    {windows.map((item, index) => <div className="grid grid-cols-2 gap-2" key={index}>
      <label className="label">Available from<input required type="time" className="field" value={item.start_time} onChange={event => setWindows(current => current.map((value, key) => key === index ? {...value, start_time: event.target.value} : value))} /></label>
      <label className="label">Available until<input required type="time" className="field" value={item.end_time} onChange={event => setWindows(current => current.map((value, key) => key === index ? {...value, end_time: event.target.value} : value))} /></label>
      <Button type="button" variant="ghost" className="col-span-2 justify-self-start" onClick={() => setWindows(current => current.filter((_, key) => key !== index))}>Remove window</Button>
    </div>)}
    {!windows.length && <p className="text-sm text-muted">Unavailable for this day.</p>}
    <Button type="button" variant="outline" disabled={windows.length >= 12} onClick={() => setWindows(current => [...current, {start_time: '09:00', end_time: '17:00'}])}>Add time window</Button>
    <ErrorNote>{error}</ErrorNote>
    <div className="flex flex-wrap gap-2"><Button disabled={busy}>{employeeRequest ? 'Request change' : 'Save availability'}</Button><Button type="button" variant="ghost" onClick={cancel}>Cancel</Button></div>
  </form>
}
