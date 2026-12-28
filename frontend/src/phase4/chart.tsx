import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

export function Chart({data, primary, secondary, format = String}: {
  data: { label: string; primary: number; secondary?: number }[]
  primary: string; secondary?: string; format?: (value: number) => string
}) {
  return <div className="mt-2 min-w-0" aria-label={primary + ' chart'}>
    {secondary && <div className="mb-3 flex gap-4 text-xs text-muted">
      <span><i className="mr-1.5 inline-block size-2 rounded-sm bg-forest" />{primary}</span>
      <span><i className="mr-1.5 inline-block size-2 rounded-sm bg-chart-pale" />{secondary}</span>
    </div>}
    <div className="h-52"><ResponsiveContainer width="100%" height="100%">
      <BarChart data={data} margin={{left: 0, right: 8, top: 8, bottom: 0}} accessibilityLayer>
        <CartesianGrid vertical={false} stroke="#E5EBE8" />
        <XAxis dataKey="label" axisLine={false} tickLine={false} tick={{fontSize: 11, fill: '#64748B'}} />
        <YAxis width={42} axisLine={false} tickLine={false} tickFormatter={format} tick={{fontSize: 11, fill: '#64748B'}} />
          <Tooltip formatter={value => typeof value === 'number' ? format(value) : value} cursor={{fill: '#E8F3EE'}} />
        <Bar dataKey="primary" name={primary} fill="#174D42" radius={[4, 4, 0, 0]} isAnimationActive={false} />
        {secondary && <Bar dataKey="secondary" name={secondary} fill="#B2D7C8" radius={[4, 4, 0, 0]} isAnimationActive={false} />}
      </BarChart>
    </ResponsiveContainer></div>
    <ul className="sr-only">{data.map(point => <li key={point.label}>{point.label}: {primary} {format(point.primary)}{secondary ? ', ' + secondary + ' ' + format(point.secondary ?? 0) : ''}</li>)}</ul>
  </div>
}
