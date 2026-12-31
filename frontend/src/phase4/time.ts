const DAY = 86_400_000
const localFormatter = (zone: string) => new Intl.DateTimeFormat('en-CA', {
  timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})
function localParts(instant: string | number | Date, zone: string) {
  const parts = Object.fromEntries(localFormatter(zone).formatToParts(new Date(instant)).map(x => [x.type, x.value]))
  return { day: [parts.year, parts.month, parts.day].join('-'), time: parts.hour + ':' + parts.minute }
}
export const dayIn = (instant: string | number | Date, zone: string) => localParts(instant, zone).day
export const timeIn = (instant: string | number | Date, zone: string) => localParts(instant, zone).time
export const dayTimeIn = (instant: string | number | Date, zone: string) => {
  const {day, time} = localParts(instant, zone)
  return day + 'T' + time
}
export const addDays = (day: string, days: number) => new Date(Date.parse(day + 'T00:00:00Z') + days * DAY).toISOString().slice(0, 10)
export function monday(day: string) {
  return addDays(day, -((new Date(day + 'T00:00:00Z').getUTCDay() + 6) % 7))
}
export function weekFromUrl() {
  const week = new URLSearchParams(location.search).get('week')
  if (week && /^\d{4}-\d{2}-\d{2}$/.test(week) && Number.isFinite(Date.parse(week)) && monday(week) === week) return week
}

export function rememberWorkspaceView(values: Record<string, string>, push = false) {
  const url = new URL(location.href)
  url.searchParams.set('view', 'workforce')
  for (const [key, value] of Object.entries(values)) url.searchParams.set(key, value)
  if (push) history.pushState(null, '', url)
  else history.replaceState(null, '', url)
}
export const weekDays = (week: string) => Array.from({ length: 7 }, (_, index) => addDays(week, index))
export const dayLabel = (day: string, options?: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat('en-IN', {
  timeZone: 'UTC', ...(options ?? { day: 'numeric', month: 'short' }),
}).format(new Date(day + 'T00:00:00Z'))
export const dateTime = (instant: string, zone: string) => new Intl.DateTimeFormat('en-IN', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: zone,
}).format(new Date(instant))
export const shiftTime = (start: string, end: string, zone: string) => {
  const overnight = dayIn(start, zone) !== dayIn(end, zone) ? ' (+1 day)' : ''
  return timeIn(start, zone) + ' – ' + timeIn(end, zone) + overnight
}
export function wallToIso(wall: string, zone: string) {
  const guess = Date.parse(wall + 'Z')
  if (!Number.isFinite(guess)) throw new Error('Enter a valid date and time.')
  const offsets = new Set([-DAY, 0, DAY].map(delta => {
    const anchor = guess + delta
    return Date.parse(dayTimeIn(anchor, zone) + 'Z') - anchor
  }))
  const candidates = [...offsets].map(offset => guess - offset).filter(ms => dayTimeIn(ms, zone) === wall)
  if (candidates.length !== 1) throw new Error('Choose an unambiguous local time in ' + zone + '.')
  return new Date(candidates[0]).toISOString()
}
function dayStart(day: string, zone: string) {
  const midnight = Date.parse(day + 'T00:00:00Z')
  // Some timezones move the clock at midnight. Locate the first minute of the local day.
  let before = midnight - DAY
  let after = midnight + DAY
  while (after - before > 60_000) {
    const middle = Math.floor((after + before) / 120_000) * 60_000
    if (dayIn(middle, zone) < day) before = middle
    else after = middle
  }
  return after
}
export const dayRange = (day: string, zone: string) => [dayStart(day, zone), dayStart(addDays(day, 1), zone)] as const
export const minorFactor = (currency: string) => 10 ** (new Intl.NumberFormat('en-IN', {style: 'currency', currency}).resolvedOptions().maximumFractionDigits ?? 2)
export const money = (minor: number, currency: string) => new Intl.NumberFormat('en-IN', {
  style: 'currency', currency, minimumFractionDigits: 0,
}).format(minor / minorFactor(currency))
export const toMinor = (value: FormDataEntryValue | null, currency: string) => {
  const numeric = Number(value)
  if (!Number.isFinite(numeric) || numeric < 0) throw new Error('Enter a non-negative amount.')
  return Math.round(numeric * minorFactor(currency))
}
export const shiftBand = (start: string, zone: string) => {
  const hour = Number(timeIn(start, zone).slice(0, 2))
  return hour < 12 ? 'Morning' : hour < 17 ? 'Afternoon' : 'Evening'
}
