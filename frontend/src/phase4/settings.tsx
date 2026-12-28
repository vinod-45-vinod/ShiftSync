import { useState, type FormEvent } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { Button } from '../components/ui/button'
import { roleName, roles, useRead, weekdays, work, type ManagerData, type Mutate, type Staffing } from './data'
import { minorFactor, toMinor } from './time'
import { Empty, ErrorNote, Loading, Section, Setup } from './ui'

export function Settings({data, token, revision, mutate, busy, go, notify}: {
  data: ManagerData; token: string; revision: number; mutate: Mutate; busy: boolean;
  go: (page: string) => void; notify: (text: string, error?: boolean) => void;
}) {
  const restaurant = data.restaurant
  const rules = useRead<Staffing[]>('/staffing', token, revision)
  const [specific, setSpecific] = useState(false)
  const [error, setError] = useState('')
  const [adding, setAdding] = useState(false)
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    try {
      setError('')
      const currency = String(fields.get('currency')).trim().toUpperCase()
      const name = String(fields.get('name')).trim()
      if (!name) throw new Error('Enter a restaurant name.')
      void mutate('Restaurant settings saved.', () => work('/restaurant', token, 'PUT', {
        name, currency, timezone_name: String(fields.get('timezone')).trim(),
        weekly_budget_minor: toMinor(fields.get('weeklyBudget'), currency), enforce_budget: fields.has('enforce'),
      }))
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'Enter valid restaurant settings.') }
  }
  function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    if (fields.get('start') === fields.get('end')) {
      notify('The staffing window must have different start and end times.', true)
      return
    }
    void mutate('Staffing requirement added.', async () => {
      const saved = await work('/staffing', token, 'POST', {
        weekday: specific ? null : Number(fields.get('weekday')), specific_date: specific ? fields.get('date') : null,
        start_time: fields.get('start'), end_time: fields.get('end'), role: fields.get('role'), minimum_count: Number(fields.get('count')),
      })
      setAdding(false)
      return saved
    })
  }
  return <div className="space-y-5">
    <div className="grid items-start gap-5 lg:grid-cols-2">
      <Section title="Restaurant and labor policy">
        <form className="grid gap-4" onSubmit={save}>
          <label className="label">Restaurant name<input required maxLength={120} className="field" name="name" defaultValue={restaurant.name} /></label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="label">IANA timezone<input required className="field" name="timezone" defaultValue={restaurant.timezone_name} /></label>
            <label className="label">Currency code<input required pattern="[A-Za-z]{3}" maxLength={3} className="field uppercase" name="currency" defaultValue={restaurant.currency} /></label>
          </div>
          <label className="label">Weekly labor budget<input required min="0" type="number" step="any" className="field" name="weeklyBudget" defaultValue={restaurant.weekly_budget_minor / minorFactor(restaurant.currency)} /></label>
          <label className="flex gap-2 text-sm"><input type="checkbox" defaultChecked={restaurant.enforce_budget} name="enforce" className="accent-forest" />Require proposed schedules to stay within budget</label>
          <ErrorNote>{error}</ErrorNote><div><Button disabled={busy}>Save restaurant settings</Button></div>
        </form>
      </Section>
      <div className="grid gap-5">
        <Section title="Working-hour rules">
          <dl className="p-divide text-sm">
            <div className="p-row"><dt>Weekly limit</dt><dd>Configured per employee</dd></div>
            <div className="p-row"><dt>Week starts</dt><dd>Monday · {restaurant.timezone_name}</dd></div>
            <div className="p-row"><dt>Maximum shift</dt><dd>24 hours</dd></div>
          </dl><Button variant="outline" className="mt-4" onClick={() => go('employees')}>Manage employee limits</Button>
        </Section>
        <Section title="MCP connection"><Setup notify={notify} /></Section>
      </div>
    </div>
    <Section title="Staffing requirements" action={<Button variant="outline" onClick={() => setAdding(!adding)}><Plus className="size-4" />{adding ? 'Close form' : 'Add requirement'}</Button>}>
      {adding && <form onSubmit={add} className="mb-4 grid gap-3 rounded-xl bg-canvas p-4 md:grid-cols-3">
        <label className="label">Applies to<select className="field" value={specific ? 'date' : 'weekly'} onChange={event => setSpecific(event.target.value === 'date')}><option value="weekly">Weekly</option><option value="date">Specific date</option></select></label>
        {specific ? <label className="label">Date<input required type="date" name="date" className="field" /></label> :
          <label className="label">Day<select name="weekday" className="field">{weekdays.map((day, index) => <option key={day} value={index}>{day}</option>)}</select></label>}
        <label className="label">Required role<select name="role" className="field">{Object.entries(roles).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
        <label className="label">Start time<input type="time" name="start" required className="field" defaultValue="09:00" /></label>
        <label className="label">End time<input type="time" name="end" required className="field" defaultValue="17:00" /></label>
        <label className="label">Minimum employees<input type="number" name="count" min="1" max="50" required className="field" defaultValue="1" /></label>
        <div><Button disabled={busy}>Save requirement</Button></div>
      </form>}
      {rules.loading ? <Loading /> : rules.error ? <ErrorNote>{rules.error}</ErrorNote> : !rules.data?.length ? <Empty>No staffing requirements configured.</Empty> : <ul className="p-divide">
        {rules.data.map(rule => <li className="p-row" key={rule.id}>
          <div><p className="font-semibold">{rule.specific_date ?? weekdays[rule.weekday!]} · {roleName(rule.role)}</p><p className="text-xs text-muted">{rule.start_time.slice(0, 5)}–{rule.end_time.slice(0, 5)} · {rule.minimum_count} required</p></div>
          <Button variant="ghost" aria-label={'Remove staffing requirement ' + rule.id} disabled={busy} onClick={() => {
            if (window.confirm('Remove this staffing requirement?')) void mutate('Staffing requirement removed.', () => work('/staffing/' + rule.id, token, 'DELETE'))
          }}><Trash2 className="size-4 text-error" /></Button>
        </li>)}
      </ul>}
    </Section>
  </div>
}
