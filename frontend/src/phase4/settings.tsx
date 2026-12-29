import { useState, type FormEvent } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { Button } from '../components/ui/button'
import { mcpEndpoint } from '../api'
import { roleName, roles, useRead, weekdays, work, type ManagerData, type Mutate, type Staffing } from './data'
import { minorFactor, toMinor } from './time'
import { Empty, ErrorNote, Loading, Section } from './ui'

type ConnectorStatus = { url: string; active: boolean; expires_at: string | null }

function ConnectClaude({token, revision, busy, mutate, notify}: {
  token: string; revision: number; busy: boolean; mutate: Mutate;
  notify: (text: string, error?: boolean) => void;
}) {
  const connection = useRead<ConnectorStatus>('/connector', token, revision)
  const [key, setKey] = useState('')
  const url = connection.data?.url || mcpEndpoint()
  async function copy(value: string, label: string) {
    try {
      await navigator.clipboard.writeText(value)
      notify(label + ' copied.')
    } catch { notify('Select and copy the value manually.', true) }
  }
  return <div className="grid gap-3 text-sm">
    {connection.error && <ErrorNote>{connection.error}</ErrorNote>}
    <div className="flex gap-2">
      <input className="field font-mono" aria-label="MCP endpoint URL" readOnly value={url} onFocus={event => event.currentTarget.select()} />
      <Button variant="outline" onClick={() => void copy(url, 'MCP URL')}>Copy URL</Button>
    </div>
    {!url.startsWith('https://') && <p className="text-muted">Claude requires a publicly reachable HTTPS endpoint.</p>}
    {connection.loading ? <Loading /> : connection.data && <>
      {connection.data.active && <p>Active key expires {new Date(connection.data.expires_at!).toLocaleDateString()}.</p>}
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => void mutate('Connector key created.', async () => {
          const issued = await work<{token: string}>('/connector', token, 'POST')
          setKey(issued.token)
        })}>{connection.data.active ? 'Replace key' : 'Generate key'}</Button>
        {connection.data.active && <Button variant="outline" disabled={busy} onClick={() => void mutate('Connector key revoked.', async () => {
          await work('/connector', token, 'DELETE')
          setKey('')
        })}>Revoke key</Button>}
      </div>
    </>}
    {key && <div className="grid gap-2">
      <p>Copy this key now. It is shown only after generation.</p>
      <div className="flex gap-2"><input className="field font-mono" aria-label="Claude API key" readOnly value={key} onFocus={event => event.currentTarget.select()} />
        <Button variant="outline" onClick={() => void copy(key, 'API key')}>Copy key</Button></div>
    </div>}
    <ol className="list-decimal space-y-1 pl-5 text-muted">
      <li>In Claude, open Connectors and add a custom Web connector using the MCP URL above.</li>
      <li>Choose API key and Authorization: Bearer. Paste the key shown here, then enable ShiftSync in a chat.</li>
      <li>Try “Use ShiftSync to list my employees” or “Read my staffing requirements and prepare a weekly schedule draft for review.”</li>
    </ol>
  </div>
}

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
        <Section title="Connect Claude"><ConnectClaude token={token} revision={revision} busy={busy} mutate={mutate} notify={notify} /></Section>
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
