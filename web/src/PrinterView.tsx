import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowUp, Download, File, FlipHorizontal, Folder, Maximize, RefreshCw } from 'lucide-react'
import useSWR from 'swr'
import { endpoint, response } from './api'
import { clock, duration, fan, numeric, round, size, type Printer, type PrinterFile, type Stats } from './domain'
import { Light, Materials, PrinterCard } from './Overview'
import { Chart } from './Chart'
import { Bridge } from './Bridge'
import { IconButton, Problem, Segments, Wait } from './shared'

const Control = lazy(()=>import('./Control'))

function Camera({ p, admin }: { p: Printer; admin: boolean }) {
  const [interval, setInterval] = useState(0)
  const [mirror, setMirror] = useState(false)
  const [key, setKey] = useState(0)
  const [shot, setShot] = useState<{ url: string; ts: number; gap?: number }>()
  const [error, setError] = useState<unknown>()
  const [loading, setLoading] = useState(false)
  const screen = useRef<HTMLDivElement>(null)
  useEffect(() => () => { if (shot) URL.revokeObjectURL(shot.url) }, [shot])
  useEffect(() => {
    const controller = new AbortController()
    let timer: number
    let last = 0
    let received=performance.now()
    async function fetchFrame() {
      const start=performance.now()
      if (!document.hidden) {
        setLoading(true)
        try {
          const suffix=interval===1?'?live=1&after='+last:''
          const res = await response(endpoint(p.id) + '/camera'+suffix, { signal: AbortSignal.any([controller.signal,AbortSignal.timeout(12000)]) })
          if(res.status===204){
            if(performance.now()-received>7000)throw Error('相机暂无新帧，正在重连')
          }else{
          const file = await res.blob()
          if (controller.signal.aborted) return
          if (!file.type.startsWith('image/')) throw Error('相机帧不可用')
          const stamp=Number(res.headers.get('X-Frame-Time'))||Date.now()
          setShot({ url: URL.createObjectURL(file), ts: stamp, gap:last?(stamp-last)/1000:undefined })
          last=stamp
          received=performance.now()
          setError(undefined)
          }
        } catch (e) {
          if (controller.signal.aborted) return
          setError(e)
        } finally { if (!controller.signal.aborted) setLoading(false) }
      }
      if (interval && !controller.signal.aborted) timer = window.setTimeout(fetchFrame, Math.max(50,interval * 1000 - (performance.now()-start)))
    }
    if (p.online) fetchFrame()
    else setError(Error('设备离线'))
    return () => { controller.abort(); clearTimeout(timer) }
  }, [p.id, interval, key, p.online])
  return <>
    <div className="row files-tools">
      <Segments label="相机刷新" value={interval} onChange={setInterval} options={[[0,'单帧'], [1,'1 秒'], [3,'3 秒'], [10,'10 秒']]}/>
      <IconButton icon={RefreshCw} label="重新拍摄" className={loading ? 'spin' : ''} onClick={() => setKey(n => n+1)} disabled={loading && p.online}/>
      <IconButton icon={FlipHorizontal} label="水平翻转" aria-pressed={mirror} onClick={() => setMirror(!mirror)}/>
      {document.fullscreenEnabled && <IconButton icon={Maximize} label="全屏" onClick={() => screen.current?.requestFullscreen().catch(setError)}/>}
      {shot && <a href={shot.url} className="icon" title="下载快照" aria-label="下载快照" download={p.id + '-' + shot.ts + '.jpg'}><Download/></a>}
      <Light p={p} admin={admin}/>
    </div>
    {error != null && <Problem error={error} retry={() => setKey(n => n+1)}/>}
    <div className="screen" ref={screen}>
      {shot ? <><img alt={p.name + ' 快照'} src={shot.url} style={{ transform: mirror ? 'scaleX(-1)' : '' }}/>
        <time>{p.model}　{clock(shot.ts, true)}{interval===1&&shot.gap?' · '+shot.gap.toFixed(1)+' 秒/帧':''}</time></> : loading||interval===1 ? <Wait/> : '暂无画面'}
    </div>
  </>
}

function Files({ p }: { p: Printer }) {
  const [folders, setFolders] = useState<string[]>([])
  const [q, setQ] = useState('')
  const [order, setOrder] = useState('name')
  const path = '/' + folders.join('/')
  const { data, error, mutate } = useSWR<PrinterFile[]>(endpoint(p.id) + '/files?folder=' + encodeURIComponent(path), {
    revalidateOnFocus: false, shouldRetryOnError: false,
  })
  const match = data?.filter(f => f.name.toLowerCase().includes(q.toLowerCase())).sort((a,b) =>
    Number(b.directory) - Number(a.directory) || (order === 'size' ? (b.size ?? 0) - (a.size ?? 0)
      : order === 'modified' ? (b.modified ?? '').localeCompare(a.modified ?? '') : a.name.localeCompare(b.name)))
  const change = (next: string[]) => { setFolders(next); setQ('') }
  return <>
    <div className="row files-tools">
      <IconButton icon={ArrowUp} label="上级文件夹" disabled={!folders.length} onClick={() => change(folders.slice(0,-1))}/>
      <strong className="filepath">{path}</strong>
      <input type="search" placeholder="搜索当前目录" value={q} onChange={e => setQ(e.target.value)}/>
      <select aria-label="排序" value={order} onChange={e => setOrder(e.target.value)}>
        <option value="name">名称</option><option value="size">大小</option><option value="modified">修改日期</option>
      </select>
      <IconButton icon={RefreshCw} label="刷新文件" onClick={() => mutate()}/>
    </div>
    {error ? <Problem error={error} retry={mutate}/> : !match ? <Wait/> : !match.length ? <div className="empty">暂无文件</div> :
      match.map(f => <div key={f.name} className="setting file">
        {f.directory ? <button className="link" onClick={() => change([...folders, f.name])}><Folder/>{f.name}</button>
          : <span className="inline"><File/>{f.name}</span>}
        <time>{f.modified}</time><span>{f.directory ? '' : size(f.size)}</span>
      </div>)}
  </>
}

function Statistics({ p }: { p: Printer }) {
  const [hours, setHours] = useState(24)
  const { data, error, mutate } = useSWR<Stats>(endpoint(p.id) + '/stats?hours=' + hours, { refreshInterval: 30000 })
  return <>
    <div className="split flex-row"><h2>运行统计</h2>
      <Segments label="统计周期" options={[[1,'1 小时'], [24,'24 小时'], [168,'7 天'], [720,'30 天']]} value={hours} onChange={setHours}/>
    </div>
    {error ? <Problem error={error} retry={mutate}/> : !data ? <Wait/> : <>
      <dl className="measures">
        {Object.entries({
          '在线时长': duration(data.online_minutes), '打印时长': duration(data.printing_minutes), '暂停时长': duration(data.paused_minutes),
          '利用率': round(data.utilization_pct) + '%', '已完成': data.completed, '失败': data.failed,
          '提醒': data.alerts, '平均信号': round(data.avg_wifi_dbm) + ' dBm', '最高喷嘴温度': round(data.max_nozzle_temp) + '°',
          '最高热床温度': round(data.max_bed_temp) + '°', '采样数': data.samples,
        }).map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
      </dl>
      <Chart p={p} hours={hours}/>
    </>}
  </>
}

const flags: Record<string, string> = {
  homed_x:'X 轴已归零', homed_y:'Y 轴已归零', homed_z:'Z 轴已归零',
  camera_recording:'相机录制中', ams_calibrate_remain:'AMS 余量校准',
  sd_present:'已插入存储卡', sd_abnormal:'存储卡异常', ams_auto_switch:'自动续料',
  prompt_sound:'提示音已启用', tangle_detection_supported:'支持缠料检测',
  filament_tangled:'检测到缠料', motor_calibration_supported:'支持电机校准',
  authorization_enabled:'授权保护已开启', authorization_supported:'支持授权保护',
}

function Hardware({ p }: { p: Printer }) {
  return <>
    <h2>硬件状态{!p.online && <small>　上次记录</small>}</h2>
    {p.network&&<>
      <div className="split setting">局域网 IP<strong>{p.network.ip}</strong></div>
      <div className="split setting">MAC<strong>{p.network.mac || '未获取'}</strong></div>
      <div className="split setting">连接状态<strong>{p.network.verified?'设备证书已验证':'地址待验证 · 自动重连中'}</strong></div>
    </>}
    {Object.entries({
      '固件版本': p.firmware || '–', '任务来源': p.print_type === 'cloud' ? '拓竹云' : p.print_type || '–',
      '打印倍率': round(p.spd_mag) + '%', '热端散热风扇': fan(p.heatbreak_fan_speed),
      '部件风扇': fan(p.cooling_fan_speed), ...(p.model === 'P1S' && { '辅助风扇': fan(p.big_fan1_speed), '机箱风扇': fan(p.big_fan2_speed) }),
      '喷嘴类型': p.nozzle_type || '–', '相机分辨率': p.ipcam?.resolution || '–',
      '队列任务数': round(p.queue_total), '故障码': numeric(p.print_error) ? p.print_error.toString(16).toUpperCase() : '–',
      'HMS 报警': p.hms?.length ?? '–', '上次上报': numeric(p.age_s) ? round(p.age_s) + ' 秒前' : '–',
    }).map(([name,value]) => <div key={name} className="split setting">{name}<strong>{value}</strong></div>)}
    {p.hardware && <details>
      <summary>硬件标志</summary>
      {Object.entries(p.hardware).map(([key,on]) => <div key={key} className="split setting">{flags[key] || key}<strong>{on ? '是' : '否'}</strong></div>)}
    </details>}
    {p.modules && <details>
      <summary>模块固件</summary>
      {Object.entries(p.modules).map(([key,version]) => <div key={key} className="split setting">{key.toUpperCase()}<strong>{version}</strong></div>)}
    </details>}
  </>
}

function Details({ p, admin }: { p: Printer; admin: boolean }) {
  return <>
    <div className="printer-grid">
      <PrinterCard p={p} admin={admin}/>
      <section><Chart p={p} hours={1}/></section>
    </div>
    <Bridge id={p.id} admin={admin}/>
    <div className="lower">
      <section><Hardware p={p}/></section>
      <section><Materials printers={[p]}/></section>
    </div>
  </>
}

export function PrinterView({ printers, active: p, tab = 'detail', admin }: { printers: Printer[]; active?: Printer; tab?: string; admin: boolean }) {
  if (!p) return <div className="empty">暂无设备</div>
  return <>
    <div className="split title">
      <div className="row"><a href="#home" className="icon" aria-label="返回总览"><ArrowLeft/></a>
        <select className="printer-select" aria-label="选择设备" value={p.id} onChange={e => { location.hash = 'printer/' + e.target.value + '/' + tab }}>
          {printers.map(pr => <option key={pr.id} value={pr.id}>{pr.name}</option>)}
        </select>
      </div>
      <Segments label="设备页" value={tab} onChange={t => {location.hash = 'printer/' + p.id + '/' + t}}
        options={[[ 'detail','概况'], ['control','控制'], ['camera','相机'], ['files','文件'], ['stats','统计']]}/>
    </div>
    {tab==='control'?<Suspense fallback={<Wait/>}><Control key={p.id} p={p} admin={admin}/></Suspense>:tab === 'camera' ? <Camera p={p} admin={admin}/> : tab === 'files' ? <Files p={p}/> : tab === 'stats' ? <Statistics p={p}/> : <Details p={p} admin={admin}/>}
  </>
}
