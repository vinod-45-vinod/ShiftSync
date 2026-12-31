import { useState, type FormEvent } from 'react'
import { CalendarDays, ClipboardCheck, UtensilsCrossed, Users } from 'lucide-react'
import { message } from './api'
import { Button } from './components/ui/button'
import { PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, work, type Session } from './phase4/data'
import { ErrorNote } from './phase4/ui'

export function WorkspaceAccess({onSession}: {onSession: (session: Session) => void}) {
  const query = new URLSearchParams(location.search)
  const invitation = new URLSearchParams(location.hash.slice(1)).get('invite')
  const [invite] = useState(invitation)
  const [mode, setMode] = useState(query.get('view') === 'workforce' ? 'login' : 'home')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const signup = mode === 'signup'
  const demo = mode === 'demo'

  if (mode === 'home' && !invite) return <main className="mx-auto flex min-h-screen max-w-6xl flex-col px-6 py-6">
    <header className="flex items-center justify-between gap-4">
      <span className="flex items-center gap-2 text-lg font-semibold text-forest"><UtensilsCrossed className="size-5" />ShiftSync</span>
      <Button variant="outline" onClick={() => setMode('login')}>Login</Button>
    </header>
    <section className="my-auto grid gap-10 py-12 md:grid-cols-[1.3fr_1fr] md:items-center">
      <div>
        <h1 className="max-w-xl text-4xl font-semibold tracking-tight text-forest sm:text-6xl">Restaurant schedules your team can count on.</h1>
        <p className="mt-5 max-w-md text-lg leading-relaxed text-muted">Plan shifts, fill gaps and keep labor costs visible. Build your roster in ShiftSync or have Claude draft it for your review.</p>
        <div className="mt-7 flex flex-wrap gap-3"><Button onClick={() => setMode('signup')}>Sign Up</Button><Button variant="outline" onClick={() => setMode('demo')}>Try Demo</Button></div>
      </div>
      <div className="p-card grid gap-6 !p-7">
        <div className="flex gap-3"><CalendarDays className="size-5 shrink-0 text-forest" /><div><h2 className="font-semibold">Plan coverage</h2><p className="text-sm text-muted">Validate staffing, availability and labor costs before publishing.</p></div></div>
        <div className="flex gap-3"><Users className="size-5 shrink-0 text-forest" /><div><h2 className="font-semibold">Keep your team in sync</h2><p className="text-sm text-muted">Invite employees to view shifts and request leave or swaps.</p></div></div>
        <div className="flex gap-3"><ClipboardCheck className="size-5 shrink-0 text-forest" /><div><h2 className="font-semibold">Review Claude’s drafts</h2><p className="text-sm text-muted">Approve staffing changes in your own workspace.</p></div></div>
      </div>
    </section>
  </main>

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    const email = String(values.get('email') ?? '').trim()
    const password = values.get('password')
    const restaurant = String(values.get('restaurant') ?? '').trim()
    const body = invite ? {token: invite, password} : signup
      ? {name: String(values.get('name')).trim(), restaurant_name: restaurant, email, password}
      : {restaurant, email, password}
    setBusy(true)
    setError('')
    try {
      const result = await work<Session & {restaurant?: string}>(
        '/auth/' + (invite ? 'invitation' : signup ? 'register' : 'login'), '', 'POST', body,
      )
      try { localStorage.setItem('shiftsync-workspace', result.restaurant ?? restaurant) } catch { /* Optional convenience. */ }
      if (invite) history.replaceState(null, '', '/?view=workforce')
      onSession({...result, email: result.email ?? email})
    } catch (failure) { setError(message(failure)) }
    finally { setBusy(false) }
  }

  let savedRestaurant = ''
  try { savedRestaurant = localStorage.getItem('shiftsync-workspace') ?? '' } catch { /* Optional convenience. */ }
  return <main className="grid min-h-screen place-items-center px-4 py-10">
    <section className="p-card w-full max-w-md !p-7">
      <a href="/" className="flex items-center gap-2 font-semibold text-forest"><UtensilsCrossed className="size-5" />ShiftSync</a>
      <h1 className="mb-5 mt-6 text-2xl font-semibold">{invite ? 'Set up your employee login' : signup ? 'Create your restaurant workspace' : demo ? 'Try The Urban Kitchen demo' : 'Sign in to your workspace'}</h1>
      {demo && <p className="mb-4 text-sm text-muted">The demo sign-in details are filled in. Click Sign in to explore The Urban Kitchen.</p>}
      <form key={mode} onSubmit={submit} className="grid gap-4">
        {signup && <label className="label">Your name<input className="field" name="name" autoComplete="name" required maxLength={100} /></label>}
        {!invite && <>
          <label className="label">{signup ? 'Restaurant name' : 'Restaurant slug'}<input className="field" name="restaurant" autoComplete="organization" maxLength={signup ? 120 : 80} defaultValue={signup ? '' : demo ? 'urban-kitchen' : savedRestaurant || query.get('restaurant') || ''} required /></label>
          <label className="label">Email<input className="field" name="email" type="email" autoComplete="username" defaultValue={demo ? 'manager.urban@example.com' : ''} required /></label>
        </>}
        <label className="label">Password<input className="field" name="password" type="password" defaultValue={demo && !invite ? 'manager' : ''} autoComplete={signup || invite ? 'new-password' : 'current-password'} minLength={signup || invite ? PASSWORD_MIN_LENGTH : 1} maxLength={PASSWORD_MAX_LENGTH} required /></label>
        <ErrorNote>{error}</ErrorNote>
        <Button disabled={busy}>{busy ? 'Please wait' : invite ? 'Create my login' : signup ? 'Create workspace' : 'Sign in'}</Button>
      </form>
      {!invite && <Button className="mt-4" variant="ghost" onClick={() => {setError(''); setMode(signup ? 'login' : 'signup')}}>{signup ? 'Back to login' : 'Create a workspace'}</Button>}
    </section>
  </main>
}
