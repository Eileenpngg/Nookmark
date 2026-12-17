// "just now", "5 minutes ago", "2 days ago", "3 months ago"
const STEPS: [Intl.RelativeTimeFormatUnit, number][] = [
  ['second', 60], ['minute', 60], ['hour', 24], ['day', 30], ['month', 12], ['year', Infinity],
]

export function timeAgo(iso: string, now: Date = new Date()): string {
  // The API sends UTC times; without a zone, JavaScript would read them as local time.
  const when = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`)
  let amount = (when.getTime() - now.getTime()) / 1000
  if (Math.abs(amount) < 45) return 'just now'
  const format = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })
  for (const [unit, size] of STEPS) {
    if (Math.abs(amount) < size) return format.format(Math.round(amount), unit)
    amount /= size
  }
  return format.format(Math.round(amount), 'year')
}

export const itemCount = (n: number) => `${n} ${n === 1 ? 'item' : 'items'}`
