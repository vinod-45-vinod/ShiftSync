import { useEffect, useRef, type ReactNode } from 'react'
import { AlertCircle, Check, Clipboard, Inbox, LoaderCircle, X } from 'lucide-react'
import { Button } from '../components/ui/button'
import { mcpEndpoint } from '../api'

export function Section({ title, children, action, className = '' }: { title: string; children: ReactNode; action?: ReactNode; className?: string }) {
  return <section className={'p-card ' + className} aria-label={title}>
    <header className="mb-4 flex flex-wrap items-center justify-between gap-3">
      <h2 className="text-base font-semibold">{title}</h2>{action}
    </header>{children}
  </section>
}
export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-xl border border-dashed border-line px-4 py-7 text-center text-sm text-muted"><Inbox aria-hidden className="mx-auto mb-2 size-5" />{children}</div>
}
export function Loading() {
  return <div role="status" className="p-card flex items-center gap-2 text-sm text-muted"><LoaderCircle aria-hidden className="size-4 motion-safe:animate-spin" />Loading workspace data…</div>
}
export function ErrorNote({ children, retry }: { children?: ReactNode; retry?: () => void }) {
  return children ? <div role="alert" className="flex flex-wrap items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"><AlertCircle aria-hidden className="size-4" />{children}{retry && <Button variant="outline" onClick={retry}>Retry</Button>}</div> : null
}
export function Status({ value }: { value: string }) {
  const color = ['failed', 'failure', 'rejected', 'inactive', 'error'].includes(value) ? 'bg-red-50 text-red-800'
    : ['pending', 'draft'].includes(value) ? 'bg-amber-50 text-amber-800' : 'bg-mint text-forest'
  return <span className={'inline-flex whitespace-nowrap rounded-md px-2 py-1 text-xs font-semibold capitalize ' + color}>{value.replaceAll('_', ' ')}</span>
}
export function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { dialog.current?.showModal() }, [])
  return <dialog ref={dialog} className="p-sheet" aria-label={title} onCancel={event => { event.preventDefault(); onClose() }}>
    <header className="sticky top-0 z-10 flex items-center justify-between gap-4 border-b border-line bg-white px-5 py-4">
      <h2 className="text-lg font-semibold">{title}</h2><Button variant="ghost" aria-label="Close panel" onClick={onClose}><X className="size-4" /></Button>
    </header>
    <div className="grid gap-5 p-5">{children}</div>
  </dialog>
}
export function Toast({ notice, onClose }: { notice?: { text: string; error?: boolean }; onClose: () => void }) {
  useEffect(() => {
    if (!notice || notice.error) return
    const timer = window.setTimeout(onClose, 5000)
    return () => window.clearTimeout(timer)
  }, [notice, onClose])
  if (!notice) return null
  return <div role={notice.error ? 'alert' : 'status'} className={'fixed bottom-4 right-4 z-40 flex max-w-[calc(100vw-2rem)] items-start gap-3 rounded-xl border px-4 py-3 text-sm shadow-lg ' + (notice.error ? 'border-red-200 bg-red-50 text-red-900' : 'border-line bg-white text-forest')}>
    {notice.error ? <AlertCircle aria-hidden className="mt-0.5 size-4 shrink-0" /> : <Check aria-hidden className="mt-0.5 size-4 shrink-0" />}
    <span className="max-w-md">{notice.text}</span><button type="button" aria-label="Dismiss notification" onClick={onClose}><X className="size-4" /></button>
  </div>
}
export function Setup({ notify }: { notify: (text: string, error?: boolean) => void }) {
  const endpoint = mcpEndpoint()
  return <div className="space-y-3 text-sm">
    <p className="leading-relaxed text-muted">In Claude, add a custom remote connector using the deployed HTTPS URL. Choose API key with Authorization: Bearer and enter your connector credential.</p>
    <div className="flex items-center gap-2">
      <input className="field font-mono" aria-label="MCP endpoint URL" readOnly value={endpoint} onFocus={event => event.currentTarget.select()} />
      <Button type="button" variant="outline" onClick={() => void navigator.clipboard.writeText(endpoint).then(() => notify('MCP endpoint copied.'), () => notify('Select the endpoint and copy it manually.', true))}><Clipboard className="size-4" />Copy</Button>
    </div>
    {!endpoint.startsWith('https://') && <p className="text-muted">This is the local endpoint. Claude remote connectors require the public HTTPS endpoint.</p>}
  </div>
}
