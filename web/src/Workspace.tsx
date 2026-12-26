import { useState } from 'react'
import { Archive, Calculator, Check, Download, ExternalLink, RotateCcw } from 'lucide-react'
import useSWR from 'swr'
import { usePref, write } from './api'
import { Bridge } from './Bridge'
import { Preflight } from './preflight/Preflight'
import { estimate, type Log, type Printer, type Rule } from './domain'
import { LogRows } from './Overview'
import { IconButton, Problem, Segments, Toggle, Wait } from './shared'

export function Audit({ printers, admin }: { printers: Printer[]; admin: boolean }) {
  const [target, setTarget] = useState('')
  const [level, setLevel] = useState('')
  const [query, setQuery] = useState('')
  const { data, error, mutate } = useSWR<Log[]>('events?limit=500' + (target ? '&printer_id=' + encodeURIComponent(target) : ''), { refreshInterval: 12000 })
  const filtered = data?.filter(e => (!level || e.level === level) && (e.message + e.kind).toLowerCase().includes(query.trim().toLowerCase()))
  return <>
    <div className="title split"><h1>事件记录</h1><a className="outline" href="/api/events.csv" download><Download/>导出 CSV</a></div>
    <div className="row files-tools">
      <select aria-label="选择设备" value={target} onChange={e => setTarget(e.target.value)}>
        <option value="">所有设备</option>
        {printers.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select>
      <input placeholder="搜索事件" type="search" value={query} onChange={e => setQuery(e.target.value)}/>
      <Segments label="事件级别" value={level} onChange={setLevel} options={[[ '','全部'], ['info','信息'], ['warning','警告'], ['error','错误']]}/>
    </div>
    {target && <Bridge key={target} id={target} admin={admin}/>}
    {error ? <Problem error={error} retry={mutate}/> : filtered ? <LogRows logs={filtered}/> : <Wait/>}
  </>
}

function RuleRow({ rule: r, admin, changed }: { rule: Rule; admin: boolean; changed: () => Promise<unknown> }) {
  const [draft, setDraft] = useState<string>()
  const [error, setError] = useState<unknown>()
  const [pending, setPending] = useState(false)
  async function patch(values: { threshold?: number; enabled?: boolean }) {
    if (pending || !admin) return
    setPending(true); setError(undefined)
    try {
      await write('rules/' + encodeURIComponent(r.id), values, 'PATCH')
      await changed(); setDraft(undefined)
    } catch (e) { setError(e) }
    finally { setPending(false) }
  }
  return <>
    <div className="setting rule">
      <div><strong>{r.name}</strong><p>{r.description}</p></div>
      {r.threshold != null && <form className="inline" onSubmit={e => { e.preventDefault(); if (draft) patch({ threshold: Number(draft) }) }}>
        <input aria-label={r.name + '阈值'} type="number" required min={r.min ?? undefined} max={r.max ?? undefined}
          disabled={!admin || pending} value={draft ?? r.threshold} onChange={e => setDraft(e.target.value)}/>{r.unit}
        {draft != null && <IconButton type="submit" icon={Check} label="保存阈值" disabled={pending}/>}
      </form>}
      <Toggle label={r.name} disabled={!admin || pending} checked={r.enabled} onChange={enabled => patch({ enabled })}/>
    </div>
    {error != null && <Problem error={error}/>}
  </>
}

export function Rules({ admin }: { admin: boolean }) {
  const { data, error, mutate } = useSWR<Rule[]>('rules')
  const [q, setQ] = useState('')
  const [enabledOnly, setEnabledOnly] = useState(false)
  const visible = data?.filter(r => (!enabledOnly || r.enabled) && (r.category + r.name + r.description).includes(q.trim()))
  return <>
    <div className="title split"><h1>自动化</h1>
      <div className="row flex-row"><input type="search" value={q} placeholder="搜索规则" onChange={e => setQ(e.target.value)}/>
        <label className="inline">仅已启用<input type="checkbox" checked={enabledOnly} onChange={e => setEnabledOnly(e.target.checked)}/></label>
      </div>
    </div>
    {error ? <Problem error={error} retry={mutate}/> : !visible ? <Wait/> : !visible.length ? <div className="empty">未找到规则</div> :
      [...new Set(visible.map(r => r.category))].map(category => <section key={category} className="category">
        <h2>{category}</h2>
        {visible.filter(r => r.category === category).map(r => <RuleRow key={r.id} rule={r} admin={admin} changed={mutate}/>)}
      </section>)}
  </>
}

const fields = ['耗材用量 (g)', '耗材单价 (元/kg)', '打印时长 (分钟)', '平均功率 (W)', '电费 (元/kWh)']
const defaults = [100, 65, 180, 100, 0.55]
export function Tools({ printers }: { printers: Printer[] }) {
  const [numbers, setNumbers] = usePref('cost', defaults)
  const cost = estimate(numbers[0], numbers[1], numbers[2], numbers[3], numbers[4])
  return <>
    <div className="title split"><h1>工具箱</h1></div>
    <Preflight printers={printers} apply={plate => {
      const {grams,minutes} = plate
      if (grams && minutes) setNumbers(old => [grams,old[1],minutes,old[3],old[4]])
    }}/>
    <div className="printer-grid">
      <section>
        <div className="split"><h2 className="inline"><Calculator/>打印成本估算</h2><IconButton icon={RotateCcw} label="重置" onClick={() => setNumbers(defaults)}/></div>
        {fields.map((field, i) => <label className="setting split" key={field}>{field}
          <input type="number" step="any" min="0" value={numbers[i] || ''} placeholder="0" onChange={e => {
            const value = Number(e.target.value)
            if (Number.isFinite(value) && value >= 0 && value <= 1e7) setNumbers(numbers.map((n,j) => i === j ? value : n))
          }}/>
        </label>)}
        <div className="setting split">耗材成本<strong>¥ {cost.material.toFixed(2)}</strong></div>
        <div className="setting split">电费 · {cost.energy.toFixed(3)} kWh<strong>¥ {cost.electricity.toFixed(2)}</strong></div>
        <div className="setting split">预计合计<h2>¥ {cost.total.toFixed(2)}</h2></div>
      </section>
      <section>
        <h2 className="inline"><Archive/>集成与官方工具</h2>
        <div className="setting split">MCP<input aria-label="MCP 地址" readOnly value={location.origin + '/mcp'} onFocus={e => e.target.select()}/></div>
        {[
          ['REST API', '/docs'],
          ['Bambu Handy', 'https://bambulab.com/zh/handy'],
          ['Bambu Studio', 'https://bambulab.com/zh/download/studio'],
          ['拓竹 Wiki', 'https://wiki.bambulab.com/zh/home'],
          ['MakerWorld', 'https://makerworld.com.cn/'],
        ].map(([text, url]) => <a className="setting split link" key={url} href={url} target="_blank" rel="noreferrer">{text}<ExternalLink/></a>)}
      </section>
    </div>
  </>
}
