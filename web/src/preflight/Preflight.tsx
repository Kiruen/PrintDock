import { useEffect, useRef, useState } from 'react'
import { FileCheck2, FolderOpen, X } from 'lucide-react'
import { duration, numeric, type Printer } from '../domain'
import { IconButton, Problem, Wait } from '../shared'
import { inspect } from './inspect'
import type { Plate } from './metadata'

function Thumbnail({ image }: { image: Blob }) {
  const [url,setUrl] = useState('')
  useEffect(() => {
    const source = URL.createObjectURL(image)
    setUrl(source)
    return () => URL.revokeObjectURL(source)
  },[image])
  return url ? <img alt="切片预览" src={url} onError={() => setUrl('')}/> : null
}

export function Preflight({ printers, apply }: { printers: Printer[]; apply: (plate: Plate) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const active = useRef<AbortController>(null)
  const [plates,setPlates] = useState<Plate[]>([])
  const [filename,setFilename] = useState('')
  const [index,setIndex] = useState(0)
  const [device,setDevice] = useState('')
  const [pending,setPending] = useState(false)
  const [error,setError] = useState<unknown>()
  useEffect(() => () => active.current?.abort(),[])

  async function analyze(file?: File) {
    if (!file) return
    active.current?.abort()
    const job = active.current = new AbortController()
    setPending(true); setError(undefined); setPlates([])
    try {
      const { parseFile } = await import('./archive')
      const result = await parseFile(file,job.signal)
      if (job.signal.aborted) return
      setFilename(file.name); setIndex(0); setPlates(result)
      apply(result[0])
    } catch (e) {
      if (!job.signal.aborted) setError(e)
    } finally { if (!job.signal.aborted) setPending(false) }
  }
  const plate = plates[index]
  const p = printers.find(item => item.id === device) || printers[0]
  const report = plate && p ? inspect(plate,p) : undefined
  return <section className="preflight">
    <div className="split flex-row">
      <div>
        <h2 className="inline"><FileCheck2/>切片预检</h2>
        <p className="muted">本机处理 · 不上传，不启动打印</p>
      </div>
      <input ref={input} hidden type="file" aria-label="本地切片" accept=".3mf,.gcode"
        onChange={event => { analyze(event.target.files?.[0]); event.target.value = '' }}/>
      <button className="outline" onClick={() => input.current?.click()}><FolderOpen/>选择 3MF / G-code</button>
    </div>
    {pending && <Wait/>}
    {error != null && <Problem error={error}/>}
    {plate && <div className="preflight-result">
      <div>
        <div className="row files-tools">
          <strong className="filepath">{filename}</strong>
          <select value={index} aria-label="选择打印盘" onChange={e => { setIndex(+e.target.value); apply(plates[+e.target.value]) }}>
            {plates.map((x,i) => <option key={x.number} value={i}>第 {x.number} 盘</option>)}
          </select>
          {p && <select value={p.id} aria-label="预检设备" onChange={e => setDevice(e.target.value)}>
            {printers.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>}
          <IconButton label="清除切片" icon={X} onClick={() => setPlates([])}/>
        </div>
        <div className="row files-tools">
          {plate.thumbnail && <Thumbnail image={plate.thumbnail}/>}
          <div className="slice-info">
            <b>{duration(plate.minutes)} · {plate.grams ?? '–'} g · {numeric(plate.meters) ? plate.meters.toFixed(2) : '–'} m</b>
            <p>{plate.machine || '未知机型'} · {plate.nozzle ?? '–'} mm 喷嘴</p>
            <p className="muted">{plate.grams && plate.minutes ? '已代入成本估算' : '缺少重量或时间，未代入成本估算'}</p>
          </div>
        </div>
      </div>
      {report && <div>
        <strong>在机核对 · {p.name}</strong>
        {report.checks.length > 0 && <p className="caution">{report.checks.join('；')}</p>}
        {report.rows.map((r,i) => <div className="setting split flex-row" key={i}>
          <span className="inline"><i className="chip" title={r.color} style={{background:r.color}}/>{r.material || '未标注'} · {r.grams ?? '–'} g</span>
          <span className={r.issue || r.supply.includes('短缺') || r.supply.includes('不足') ? 'caution' : ''}>{[r.slot,r.issue,r.supply].filter(Boolean).join(' · ')}</span>
        </div>)}
      </div>}
    </div>}
  </section>
}
