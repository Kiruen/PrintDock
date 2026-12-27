import { useState, type CSSProperties } from 'react'
import { ArrowUpRight, ChevronRight, Clock3, Disc3, Droplets, Fan, FolderOpen, Layers3, Lightbulb, LightbulbOff, LoaderCircle, RefreshCw, Thermometer, Video, Waves, Wifi, WifiOff } from 'lucide-react'
import { useSWRConfig } from 'swr'
import { Pause, Play } from 'lucide-react'
import { endpoint, write } from './api'
import { busy, dateTime, duration, fan, filamentColor, numeric, percent, round, status, type Log, type Printer } from './domain'
import { IconButton, Modal, Problem, Segments } from './shared'

export function Light({ p, admin }: { p: Printer; admin: boolean }) {
  const { mutate } = useSWRConfig()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<unknown>()
  const on = p.light === 'on'
  const allowed = admin && p.can_control && p.online && ['IDLE', 'FINISH'].includes(p.gcode_state ?? '') && !!p.light
  const Icon = pending ? LoaderCircle : on ? Lightbulb : LightbulbOff
  async function toggle() {
    if (!allowed || pending) return
    setPending(true)
    try {
      const updated = await write<Printer>(endpoint(p.id) + '/light', { on: !on, ...(p.job_transport==='cloud'?{cloud:true}:{}) })
      await mutate('printers', (list: Printer[] = []) => list.map(item => item.id === p.id ? updated : item))
    } catch (e) { setError(e) }
    finally { setPending(false) }
  }
  return <>
    <button className={'light ' + (on ? 'lit' : '')} aria-pressed={on} disabled={pending || !allowed} onClick={toggle}
      title={allowed ? on ? '关闭照明' : '打开照明' : '只读或设备不允许操作'}>
      <Icon className={pending ? 'spin' : ''}/>{!p.light ? '照明' : on ? '灯已开' : '灯已关'}
    </button>
    {error != null && <Modal title="灯控未确认" close={() => setError(undefined)}><Problem error={error}/></Modal>}
  </>
}

function JobButton({ p }: { p: Printer }) {
  const { mutate } = useSWRConfig()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<unknown>()
  const [confirm, setConfirm] = useState<{ action: 'pause' | 'resume'; job_ref: string }>()
  const pause = p.gcode_state === 'RUNNING'
  const action = pause ? 'pause' : 'resume'
  const label = pause ? '暂停' : '继续'
  const ready = p.online && !!p.job_ref && (p.age_s ?? 99) <= 10 && p.print_error === 0 && !p.hms?.length
  const Icon = pending ? LoaderCircle : pause ? Pause : Play
  async function send() {
    if (!ready || pending || !confirm || confirm.job_ref !== p.job_ref || confirm.action !== action) return
    setPending(true)
    setConfirm(undefined)
    try {
      await write<Printer>(endpoint(p.id) + '/job', confirm)
    } catch(e) { setError(e) }
    finally { setPending(false); void mutate('printers') }
  }
  return <>
    <button disabled={!ready || pending} onClick={() => setConfirm({ action, job_ref: p.job_ref! })}
      title={ready ? label + '打印' : '请检查设备状态、告警和连接'}>
      <Icon className={pending ? 'spin' : ''}/>{pending ? '确认中' : label}
    </button>
    {confirm && <Modal title={confirm.action === 'pause' ? '暂停打印？' : '继续打印？'} close={() => setConfirm(undefined)}>
      <p>{p.name} · {p.subtask_name}</p>
      <p>{p.job_transport === 'cloud' ? '拓竹云指令 · 本地状态确认' : p.hardware?.authorization_enabled ? '固件已启用授权，操作可能被拒绝' : '局域网指令'} · <a className="link" href={'#cloud/'+p.id}>拓竹云授权</a></p>
      <button className="outline" disabled={!ready || confirm.job_ref !== p.job_ref || confirm.action !== action} onClick={send}>
        {confirm.action === 'pause' ? '确认暂停' : '确认继续'}
      </button>
    </Modal>}
    {error != null && <Modal title="操作未确认" close={() => setError(undefined)}><Problem error={error}/></Modal>}
  </>
}

export function PrinterCard({ p, admin }: { p: Printer; admin: boolean }) {
  const [name, tone] = status(p)
  const base = '#printer/' + p.id + '/'
  const progress = percent(p.mc_percent)
  const [fallback, setFallback] = useState(false)
  return <article className={'printer ' + tone} aria-label={p.name}>
    <div className="printer-body">
      <a className="product" href={base + 'detail'} aria-label={p.name + ' 详情'}>
        {fallback ? <Layers3/> : <img src={'/api/' + endpoint(p.id) + '/image'} alt={p.model} onError={() => setFallback(true)}/>}
      </a>
      <div className="job">
        <div className="split">
          <h2><a href={base + 'detail'}>{p.name}</a></h2>
          <strong className="badge"><i/>{name}</strong>
        </div>
        <div className="inline sub">
          {p.online ? <Wifi/> : <WifiOff/>}{p.online ? p.wifi_signal || '在线' : '未连接'}
          {p.nozzle_diameter && <span>{p.nozzle_diameter} mm 喷嘴</span>}
        </div>
        <div className="split titleline">
          <span title={p.subtask_name}>{p.online ? p.subtask_name || (busy(p) ? '当前任务' : p.gcode_state === 'FINISH' ? '上次任务' : '暂无任务') : '数据不可用'}</span>
          <strong>{p.online && numeric(p.mc_percent) ? progress + '%' : '–'}</strong>
        </div>
        {p.network&&<div className="muted" style={{fontSize:12,overflowWrap:'anywhere'}}>{p.network.verified?'':'待验证 · '}{p.network.ip} {p.network.mac&&' · '+p.network.mac}</div>}
        <progress value={p.online ? progress : 0} max={100} aria-label="打印进度"/>
        <div className="split jobfoot">
          <span className="inline"><Layers3/>{p.online ? round(p.layer_num) + ' / ' + round(p.total_layer_num) : '–'} 层</span>
          <span className="inline"><Clock3/>{p.gcode_state === 'FINISH' && p.online ? '已完成' : busy(p) ? '剩余 ' + duration(p.mc_remaining_time) : '–'}</span>
        </div>
      </div>
    </div>
    <div className="metrics">
      <div><span className="inline"><Thermometer/>喷嘴</span><b>{p.online ? round(p.nozzle_temper) : '–'}°</b><small> / {p.online ? round(p.nozzle_target_temper) : '–'}°</small></div>
      <div><span className="inline"><Waves/>热床</span><b>{p.online ? round(p.bed_temper) : '–'}°</b><small> / {p.online ? round(p.bed_target_temper) : '–'}°</small></div>
      <div><span className="inline"><Fan/>部件风扇</span><b>{p.online ? fan(p.cooling_fan_speed) : '–'}</b></div>
    </div>
    <div className="actions">
      <a href={base + 'camera'}><Video/>相机</a>
      <a href={base + 'files'}><FolderOpen/>文件</a>
      {admin && p.job_ref && (p.gcode_state === 'RUNNING' || p.gcode_state === 'PAUSE')
        ? <JobButton key={p.job_ref} p={p}/> : <Light p={p} admin={admin}/>}
      <a href={base + (admin?'control':'detail')}>{admin?'控制':'详情'}<ChevronRight/></a>
    </div>
  </article>
}

export function Materials({ printers }: { printers: Printer[] }) {
  const [selected, setSelected] = useState<{ printer: string; unit: string; id: string }>()
  const units = printers.flatMap(p => (p.ams?.ams ?? []).map(unit => ({ p, unit })))
  const chosen = units.find(({ p, unit }) => p.id === selected?.printer && unit.id === selected.unit)
  const spool = chosen?.unit.tray?.find(x => x.id === selected?.id)
  return <>
    <h2 className="inline"><Disc3/>耗材仓</h2>
    {units.length === 0 && <div className="empty">暂未检测到 AMS</div>}
    {units.map(({ p, unit }) => <section key={p.id + unit.id} className="materials">
      <div className="split"><strong>{p.model} · AMS {Number(unit.id) + 1}{!p.online ? '（离线）' : ''}</strong>
        <span className="inline"><Droplets/>湿度 {unit.humidity || '–'} 级 {unit.temp && ' / ' + unit.temp + '°C'}</span>
      </div>
      <div className="spools">
        {(unit.tray ?? []).map(s => {
          const active = p.online && Number(p.ams?.tray_now) === Number(unit.id) * 4 + Number(s.id)
          const slot = String.fromCharCode(65 + Number(unit.id)) + (Number(s.id) + 1)
          return <button key={s.id} className={active ? 'engaged' : ''} onClick={() => setSelected({ printer: p.id, unit: unit.id, id: s.id })}>
            <span className="reel" style={{ '--filament': filamentColor(s.tray_color) } as CSSProperties}/>
            <b>{s.tray_type || '未识别'}</b><span>{slot}{active && ' · 使用中'}</span>
          </button>
        })}
      </div>
    </section>)}
    {chosen && spool && <Modal title={chosen.p.model + ' · 料槽 ' + (Number(spool.id) + 1)} close={() => setSelected(undefined)}>
      <div className="split setting">材质<strong>{spool.tray_type || '未识别'}</strong></div>
      <div className="split setting">颜色<strong>{filamentColor(spool.tray_color) || '未知'}</strong></div>
      <div className="split setting">剩余<strong>{numeric(spool.remain) && spool.remain >= 0 ? spool.remain + '%' : '未知'}</strong></div>
      {spool.nozzle_temp_min && <div className="split setting">喷嘴温度<strong>{spool.nozzle_temp_min} ~ {spool.nozzle_temp_max} °C</strong></div>}
    </Modal>}
  </>
}

export function LogRows({ logs }: { logs: Log[] }) {
  return <div className="logs">{logs.map(log => <div key={log.id} className={'log ' + log.level}>
    <span>{log.printer_id.toUpperCase()}</span>
    <span>{log.message}</span>
    <time>{dateTime(log.ts)}</time>
  </div>)}{!logs.length && <div className="empty">暂无事件</div>}</div>
}

export function Overview({ printers, admin, logs, refresh }: { printers: Printer[]; admin: boolean; logs: Log[]; refresh: () => Promise<unknown> }) {
  const [filter, setFilter] = useState('all')
  const [refreshing, setRefreshing] = useState(false)
  const visible = printers.filter(p => filter === 'all' || (filter === 'busy' ? busy(p) : p.online && !busy(p)))
  const online = printers.filter(p => p.online).length
  return <>
    <div className="split title">
      <div className="row"><h1>设备总览</h1><span className="inline count"><i/>{online} / {printers.length} 在线</span></div>
      <div className="row">
        <Segments label="设备筛选" options={[[ 'all','全部'], ['busy','工作中'], ['ready','空闲']]} value={filter} onChange={setFilter}/>
        <IconButton icon={RefreshCw} label="刷新" className={refreshing ? 'spin' : ''} disabled={refreshing} onClick={async () => {
          setRefreshing(true); try { await refresh() } finally { setRefreshing(false) }
        }}/>
      </div>
    </div>
    <div className="printer-grid">
      {visible.map(p => <PrinterCard key={p.id} p={p} admin={admin}/>)}
    </div>
    {!visible.length && <div className="empty">没有符合条件的设备</div>}
    <div className="lower">
      <section><Materials printers={visible}/></section>
      <section>
        <div className="split"><h2>最近事件</h2><a href="#events" className="inline link">全部事件<ArrowUpRight/></a></div>
        <LogRows logs={logs.slice(0, 5)}/>
      </section>
    </div>
  </>
}
