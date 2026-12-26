import { useState } from 'react'
import { Download } from 'lucide-react'
import useSWR from 'swr'
import { endpoint } from './api'
import { dateTime, numeric, round, type Printer, type Sample } from './domain'
import { Problem, Wait } from './shared'

export function Chart({ p, hours }: { p: Printer; hours: number }) {
  const { data, error, mutate } = useSWR<Sample[]>(endpoint(p.id) + '/history?hours=' + hours + '&limit=300', { refreshInterval: 20000 })
  const [hover, setHover] = useState<number>()
  const first = data?.[0]?.ts ?? 0
  const last = data?.at(-1)?.ts ?? first
  const item = numeric(hover) && data?.length ? data.reduce((a,b) => Math.abs(a.ts - hover) <= Math.abs(b.ts - hover) ? a : b) : data?.at(-1)
  const project = (ts: number) => 800 * (ts - first) / (last - first || 1)
  return <>
    <div className="split">
      <h2>温度曲线 <small>°C</small></h2>
      <a className="icon" aria-label="导出历史" title="导出历史 CSV" href={'/api/' + endpoint(p.id) + '/history.csv?hours=' + hours} download><Download/></a>
    </div>
    {error ? <Problem error={error} retry={mutate}/> : !data ? <Wait/> : data.length < 2 ? <div className="empty">等待更多采样</div> : <>
      <div className="row chart-key">
        <strong>喷嘴 {round(item?.nozzle_temper)}°</strong><strong>热床 {round(item?.bed_temper)}°</strong>
        <time>{item && dateTime(item.ts)}</time>
      </div>
      <div className="chart">
        {[300,200,100,0].map(t => <span key={t} style={{top: (300 - t) / 3 + '%'}}>{t}</span>)}
        <svg viewBox="0 0 800 300" preserveAspectRatio="none" aria-label="温度趋势" role="img"
          onPointerMove={e => {
            const {left,width} = e.currentTarget.getBoundingClientRect()
            setHover(first + Math.max(0, Math.min(1, (e.clientX - left) / width)) * (last - first))
          }} onPointerLeave={() => setHover(undefined)}>
          {(['nozzle_temper','bed_temper'] as const).map(key => {
            let line = ''
            let prev = false
            for (const d of data) {
              const val = d[key]
              if (!numeric(val) || !d.online) { prev = false; continue }
              line += (prev ? 'L' : 'M') + project(d.ts) + ',' + (300 - val)
              prev = true
            }
            return <path d={line} key={key} fill="none" stroke={key === 'nozzle_temper' ? 'var(--orange)' : 'var(--blue)'} strokeWidth="2" vectorEffect="non-scaling-stroke"/>
          })}
          {item && hover && <line x1={project(item.ts)} x2={project(item.ts)} y2="300" stroke="currentColor"/>}
        </svg>
      </div>
      <div className="split"><time>{dateTime(first)}</time><time>{dateTime(last)}</time></div>
    </>}
  </>
}
