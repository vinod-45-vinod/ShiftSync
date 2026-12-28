import { useEffect, useState, type FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import { ArrowRight, ClipboardList, KeyRound, Pencil, RefreshCw, Users, UtensilsCrossed } from 'lucide-react'
import { Button } from './components/ui/button'
import { message, request } from './api'
import { Workforce } from './workforce'
import './styles.css'

const roles = {
  chef: 'Chef',
  cashier: 'Cashier',
  cleaner: 'Cleaner',
  server: 'Server',
  cook: 'Cook',
  host: 'Host',
  bartender: 'Bartender',
  dishwasher: 'Dishwasher',
}

type Details = { name: string; email: string; role: keyof typeof roles }
type Employee = Details & { id: number; status: 'draft' | 'active' | 'inactive' }
type EmployeeAccess = { employee: Employee; access_token: string }

function api<T>(token: string, suffix = '', options?: RequestInit) {
  return request<T>('/api/employees' + suffix, token, options)
}

function EmployeeEditor({ employee, token, onCancel, onSaved }: {
  employee: Employee
  token: string
  onCancel: () => void
  onSaved: (employee: Employee) => void
}) {
  const [name, setName] = useState(employee.name)
  const [email, setEmail] = useState(employee.email)
  const [role, setRole] = useState(employee.role)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  async function save(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError('')
    try {
      onSaved(await api<Employee>(token, '/' + employee.id, {
        method: 'PUT',
        body: JSON.stringify({ name, email, role }),
      }))
    } catch (failure) {
      setError(message(failure))
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={save} className="self-start rounded-2xl border border-line bg-white p-5 shadow-sm sm:p-6" aria-label="Edit employee">
      <h2 className="text-xl font-semibold">Edit employee</h2>
      <div className="mt-5 grid gap-4">
        <label className="label">Full name<input className="field" autoFocus required maxLength={100} value={name} onChange={e => setName(e.target.value)} /></label>
        <label className="label">Email<input className="field" type="email" required maxLength={254} value={email} onChange={e => setEmail(e.target.value)} /></label>
        <label className="label">Job role
          <select className="field" value={role} onChange={e => setRole(e.target.value as Details['role'])}>
            {Object.entries(roles).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
      </div>
      {error && <p role="alert" className="mt-4 text-sm text-red-700">{error}</p>}
      <div className="mt-6 flex flex-wrap gap-2">
        <Button type="submit" disabled={saving}>{saving ? 'Saving…' : 'Save changes'}</Button>
        <Button type="button" variant="outline" disabled={saving} onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  )
}

function AccessPanel({ employee, token, onClose, onApproved }: {
  employee: Employee
  token: string
  onClose: () => void
  onApproved: (employee: Employee) => void
}) {
  const [profile, setProfile] = useState(employee)
  const [issuedToken, setIssuedToken] = useState('')
  const [feedback, setFeedback] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function changeAccess(action: 'approve' | 'replace' | 'revoke') {
    setBusy(true)
    setError('')
    setFeedback('')
    const path = '/' + employee.id + (action === 'approve' ? '/approve' : '/access')
    try {
      if (action === 'revoke') {
        await api<void>(token, path, { method: 'DELETE' })
        setIssuedToken('')
        setFeedback('Portal access revoked.')
      } else {
        const access = await api<EmployeeAccess>(token, path, { method: 'POST' })
        setProfile(access.employee)
        onApproved(access.employee)
        setIssuedToken(access.access_token)
      }
    } catch (failure) {
      setError(message(failure))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label="Employee portal access" className="self-start rounded-2xl border border-line bg-white p-5 shadow-sm sm:p-6">
      <h2 className="text-xl font-semibold">{profile.status === 'draft' ? 'Approve employee' : 'Portal access'}</h2>
      <p className="mt-2 break-words text-sm font-medium">{profile.name}</p>
      {profile.status === 'draft' ? (
        <p className="mt-3 text-sm text-muted">Approval activates the profile and issues an employee access token.</p>
      ) : issuedToken ? (
        <label className="label mt-4">New employee access token
          <input className="field font-mono" readOnly value={issuedToken} onFocus={event => event.currentTarget.select()} />
          <span className="font-normal text-muted">Share this token privately with the employee. It is displayed here once.</span>
        </label>
      ) : (
        <p className="mt-3 text-sm text-muted">Replacing or revoking access invalidates any existing token for this employee.</p>
      )}
      {error && <p role="alert" className="mt-4 text-sm text-red-700">{error}</p>}
      {feedback && <p role="status" className="mt-4 text-sm text-forest">{feedback}</p>}
      <div className="mt-5 flex flex-wrap gap-2">
        {profile.status === 'draft' ? (
          <Button disabled={busy} onClick={() => changeAccess('approve')}>Approve and issue token</Button>
        ) : (
          <>
            {!issuedToken && <Button disabled={busy} onClick={() => changeAccess('replace')}>Issue new token</Button>}
            <Button variant="outline" disabled={busy} onClick={() => changeAccess('revoke')}>Revoke access</Button>
          </>
        )}
        <Button variant="ghost" disabled={busy} onClick={onClose}>Close</Button>
      </div>
    </section>
  )
}

function Directory({ token, initialEmployees }: { token: string; initialEmployees: Employee[] }) {
  const [employees, setEmployees] = useState(initialEmployees)
  const [editing, setEditing] = useState<Employee>()
  const [access, setAccess] = useState<Employee>()
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const draftCount = employees.filter(employee => employee.status === 'draft').length

  async function refresh() {
    setRefreshing(true)
    setError('')
    setNotice('')
    try {
      setEmployees(await api<Employee[]>(token))
      setNotice('Directory refreshed.')
    } catch (failure) {
      setError(message(failure))
    } finally {
      setRefreshing(false)
    }
  }

  function replaceEmployee(employee: Employee) {
    setEmployees(current => current.map(item => item.id === employee.id ? employee : item))
  }

  function saved(employee: Employee) {
    replaceEmployee(employee)
    setEditing(undefined)
    setNotice('Saved changes for ' + employee.name + '.')
  }

  return (
    <>
      <div className="mb-6 grid gap-3 sm:grid-cols-2">
        {[
          { label: 'Employees', value: employees.length, Icon: Users },
          { label: 'Draft profiles', value: draftCount, Icon: ClipboardList },
        ].map(({ label, value, Icon }) => (
          <div key={label} className="flex items-center gap-4 rounded-2xl border border-line bg-white p-5">
            <span className="grid size-11 place-items-center rounded-xl bg-mint text-forest"><Icon size={20} aria-hidden /></span>
            <div><p className="text-sm text-muted">{label}</p><p className="text-2xl font-semibold tabular-nums">{value}</p></div>
          </div>
        ))}
      </div>
      {error && <p role="alert" className="mb-4 rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      <p role="status" className={notice ? 'mb-4 rounded-lg bg-mint p-3 text-sm text-forest' : 'sr-only'}>{notice}</p>
      <div className={editing || access ? 'grid gap-5 lg:grid-cols-[minmax(0,1fr)_320px]' : ''}>
        <section className="min-w-0 rounded-2xl border border-line bg-white shadow-sm" aria-label="Employee directory">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
            <h2 className="text-lg font-semibold">Team directory</h2>
            <Button variant="outline" disabled={refreshing} onClick={refresh}><RefreshCw size={15} aria-hidden />{refreshing ? 'Refreshing…' : 'Refresh'}</Button>
          </div>
          {employees.length === 0 ? (
            <div className="px-5 py-12 text-center">
              <Users className="mx-auto mb-3 text-forest" size={26} aria-hidden />
              <p className="font-semibold">No employees yet</p>
              <p className="mt-1 text-sm text-muted">Create a draft through the ShiftSync connector, then refresh the directory.</p>
            </div>
          ) : (
            <ul className="divide-y divide-line">
              {employees.map(employee => (
                <li key={employee.id} className="flex flex-wrap items-center gap-x-4 gap-y-3 px-5 py-4 sm:flex-nowrap">
                  <span className="grid size-9 shrink-0 place-items-center rounded-full bg-mint text-sm font-semibold text-forest" aria-hidden>{employee.name.slice(0, 1).toUpperCase()}</span>
                  <div className="min-w-0 flex-1 basis-3/4 sm:basis-0">
                    <p className="break-words font-semibold">{employee.name}</p>
                    <p className="break-words text-sm text-muted">{employee.email}</p>
                  </div>
                  <span className="text-sm text-muted sm:w-24">{roles[employee.role]}</span>
                  <span className="rounded-full bg-mint px-2.5 py-1 text-xs font-semibold text-forest capitalize">{employee.status}</span>
                  <div className="ml-auto flex flex-wrap gap-1">
                    <Button variant="ghost" aria-label={'Edit ' + employee.name} onClick={() => setEditing(employee)} disabled={!!editing || !!access}>
                      <Pencil size={15} aria-hidden />Edit
                    </Button>
                    {employee.status !== 'inactive' && (
                      <Button variant="outline" onClick={() => setAccess(employee)} disabled={!!editing || !!access}>
                        {employee.status === 'draft' ? 'Approve' : 'Access'}
                      </Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
        {editing && <EmployeeEditor key={editing.id} employee={editing} token={token} onCancel={() => setEditing(undefined)} onSaved={saved} />}
        {access && <AccessPanel key={access.id} employee={access} token={token} onClose={() => setAccess(undefined)} onApproved={replaceEmployee} />}
      </div>
    </>
  )
}

function EmployeePortal() {
  const [token, setToken] = useState('')
  const [profile, setProfile] = useState<Employee>()
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  useEffect(() => { document.title = 'Employee portal · ShiftSync' }, [])

  async function signIn(event: FormEvent) {
    event.preventDefault()
    setError('')
    setLoading(true)
    try {
      setProfile(await request<Employee>('/api/me', token.trim()))
      setToken('')
    } catch (failure) {
      setError(message(failure))
    } finally {
      setLoading(false)
    }
  }

  return (
    <main className="mx-auto max-w-xl px-5 py-9">
      <a href="/?view=directory" className="text-sm font-semibold text-forest hover:underline">ShiftSync manager directory</a>
      <h1 className="mb-6 mt-4 text-3xl font-semibold tracking-tight">Employee portal</h1>
      {profile ? (
        <section className="rounded-2xl border border-line bg-white p-6" aria-label="Your profile">
          <h2 className="break-words text-xl font-semibold">{profile.name}</h2>
          <dl className="mt-4 grid gap-3">
            <div><dt className="text-sm text-muted">Email</dt><dd className="break-words">{profile.email}</dd></div>
            <div><dt className="text-sm text-muted">Job role</dt><dd>{roles[profile.role]}</dd></div>
          </dl>
          <Button className="mt-6" variant="outline" onClick={() => setProfile(undefined)}>Sign out</Button>
        </section>
      ) : (
        <form onSubmit={signIn} className="rounded-2xl border border-line bg-white p-6">
          <label className="label">Employee access token
            <input className="field" type="password" autoComplete="off" value={token} onChange={event => setToken(event.target.value)} required />
          </label>
          {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
          <Button type="submit" className="mt-5" disabled={loading}>{loading ? 'Signing in.' : 'Sign in'}</Button>
        </form>
      )}
    </main>
  )
}

function App() {
  const [token, setToken] = useState('')
  const [credentials, setCredentials] = useState<{ token: string; employees: Employee[] }>()
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  useEffect(() => { document.title = 'Employees · ShiftSync' }, [])

  async function signIn(event: FormEvent) {
    event.preventDefault()
    setError('')
    setLoading(true)
    try {
      const candidate = token.trim()
      setCredentials({ token: candidate, employees: await api<Employee[]>(candidate) })
      setToken('')
    } catch (failure) {
      setError(message(failure))
    } finally {
      setLoading(false)
    }
  }

  return (
    <>
      <header className="border-b border-line bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-4 sm:px-8">
          <div className="flex items-center gap-3 text-lg font-bold text-forest">
            <span className="grid size-10 place-items-center rounded-xl bg-forest text-white"><UtensilsCrossed size={19} aria-hidden /></span>
            ShiftSync
          </div>
          <div className="flex flex-wrap justify-end gap-2">
            <Button asChild variant="ghost"><a href="/?view=workforce">Workforce workspace</a></Button>
            <Button asChild variant="ghost"><a href="/?view=employee">Employee portal</a></Button>
            {credentials && <Button variant="outline" onClick={() => setCredentials(undefined)}>Sign out</Button>}
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-5 py-9 sm:px-8 sm:py-12">
        <div className="mb-7">
          <h1 className="text-4xl font-semibold tracking-tight">Employees</h1>
          <p className="mt-2 text-muted">Review draft profiles and keep your restaurant’s team details up to date.</p>
        </div>
        {credentials ? <Directory token={credentials.token} initialEmployees={credentials.employees} /> : (
          <form onSubmit={signIn} className="max-w-md rounded-2xl border border-line bg-white p-6 shadow-sm">
            <div className="mb-4 flex items-center gap-2 text-lg font-semibold"><KeyRound size={19} className="text-forest" aria-hidden /> Manager sign-in</div>
            <label className="label">Manager access token
              <input className="field" type="password" autoComplete="off" value={token} onChange={e => setToken(e.target.value)} required />
            </label>
            {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
            <Button type="submit" className="mt-5" disabled={loading}>{loading ? 'Signing in…' : 'Open directory'}<ArrowRight size={15} aria-hidden /></Button>
          </form>
        )}
      </main>
    </>
  )
}

const view = new URLSearchParams(window.location.search).get('view')
createRoot(document.getElementById('root')!).render(
  view === 'directory' ? <App /> : view === 'employee' ? <EmployeePortal /> : <Workforce />,
)
