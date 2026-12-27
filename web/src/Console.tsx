import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Activity, Bell, BellRing, Blocks, ChartColumn, LayoutGrid, LogOut, Search, Settings2 } from 'lucide-react'
import useSWR from 'swr'
import { usePref } from './api'
import type { Printer, Log } from './domain'
import { Brand } from './main'
import { IconButton, Modal, Problem, Toggle, Wait } from './shared'
import { Overview } from './Overview'
import { PrinterView } from './PrinterView'
import { Audit, Rules, Tools } from './Workspace'
import {lazy,Suspense} from 'react'
import { Evidence } from './Evidence'
import { Cloud } from './Cloud'
import { Archive, ScanEye } from 'lucide-react'

const Library=lazy(()=>import('./Library').then(m=>({default:m.Library})))
const pages = [
  ['home', '设备', LayoutGrid], ['stats', '统计', ChartColumn],
  ['library','资产',Archive],['evidence','现场',ScanEye],
  ['events', '事件', Activity], ['rules', '自动化', BellRing], ['tools', '工具箱', Blocks],
] as const
const route = () => location.hash.slice(1).split('/')
const nav = (link: string) => { location.hash = link }
const alertSupported = 'Notification' in window && window.isSecureContext

export function Console({ admin, theme, logout }: { admin: boolean; theme: ReactNode; logout: () => Promise<void> }) {
  const [[page, id, tab], setPage] = useState(route)
  const [popup, setPopup] = useState<'account' | 'search'>()
  const [error, setError] = useState<unknown>()
  const [q, setQ] = useState('')
  const [alerts, setAlerts] = usePref('notifications', false)
  const [read, setRead] = usePref('last-event-id', 0)
  const { data: logs = [] } = useSWR<Log[]>('events?limit=100', { refreshInterval: 7500 })
  const { data, error: offline, mutate } = useSWR<Printer[]>('printers', { refreshInterval: 2500 })
  const printers = data ?? []
  const selected = printers.find(p => p.id === id)
  const current = page === 'printer' ? 'home' : page || 'home'
  const cursor = useRef<number>(0)
  const latest = logs[0]?.id ?? 0
  const close = () => { setPopup(undefined); setQ(''); setError(undefined) }
  useEffect(() => {
    if (page === 'events' && latest) setRead(latest)
    if (alertSupported && alerts && Notification.permission === 'granted' && cursor.current && latest > cursor.current) {
      const event = logs.find(e => e.id > cursor.current)
      if (event) {
        try {
          const n = new Notification('PrintDock · ' + event.printer_id.toUpperCase(), { body: event.message, tag: 'printdock/' + event.id })
          n.onclick = () => { window.focus(); nav('events'); n.close() }
        } catch { setAlerts(false) }
      }
    }
    cursor.current = latest
  }, [alerts, latest, logs, page, setRead, setAlerts])
  useEffect(() => {
    function change() { setPage(route()); window.scrollTo(0, 0); close() }
    function key(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault(); setPopup('search')
      }
    }
    window.addEventListener('hashchange', change)
    window.addEventListener('keydown', key)
    return () => { window.removeEventListener('hashchange', change); window.removeEventListener('keydown', key) }
  }, [])
  const destinations: [string, string][] = [
    ...pages.map(([url, text]): [string, string] => [url, text]),
    ...printers.flatMap(p => ['概况', '相机', '文件', '统计','控制'].map((label, i): [string, string] =>
      ['printer/' + p.id + '/' + ['detail', 'camera', 'files', 'stats','control'][i], p.name + ' · ' + label])),
  ]
  const results = destinations.filter(([, label]) => label.toLowerCase().includes(q.trim().toLowerCase()))
  return <>
    <header><div className="wrap header">
      <Brand/>
      <nav>{pages.map(([url, text, Icon]) => <a key={url} href={'#' + url} aria-current={current === url ? 'page' : undefined}><Icon/>{text}</a>)}</nav>
      <div className="row tools">
        <IconButton icon={Search} label="快速前往" onClick={() => setPopup('search')}/>
        {theme}
        <IconButton icon={Bell} label="通知" className={latest > read ? 'unread' : ''} onClick={() => nav('events')}/>
        <IconButton icon={Settings2} label="终端设置" onClick={() => setPopup('account')}/>
      </div>
    </div></header>
    <main className="wrap">
      {offline && <Problem error={offline} retry={mutate}/>}
      {!data ? !offline && <Wait/> : page === 'events' ? <Audit printers={printers} admin={admin}/> :
        page==='library'? <Suspense fallback={<Wait/>}><Library printers={printers} admin={admin}/></Suspense> :
        page==='evidence'? <Evidence key={location.hash} printers={printers} admin={admin} id={id} job={tab}/> :
        page==='cloud'?admin?<Cloud printers={printers}/>:<><h1 className="title">拓竹云授权</h1><p>当前仅可查看，请使用管理员口令重新登录。</p><button className="outline" onClick={async()=>{await logout();nav('cloud')}}>切换账号</button></> :
        page === 'rules' ? <Rules admin={admin}/> : page === 'tools' ? <Tools printers={printers}/> :
        page === 'stats' || (page === 'printer' && selected)
          ? <PrinterView key={page + id + tab} printers={printers} active={tab==='control'?selected:selected ?? printers[0]} tab={page === 'stats' ? 'stats' : tab} admin={admin && !offline}/>
          : <Overview printers={printers} admin={admin && !offline} logs={logs} refresh={mutate}/>}
    </main>
    {popup === 'search' && <Modal close={close} title="快速前往">
      <input type="search" placeholder="搜索设备或页面" autoFocus value={q} onChange={e => setQ(e.target.value)}
        onKeyDown={e => { if (e.key === 'Enter' && results.length) { nav(results[0][0]); close() } }}/>
      {results.map(([url, label]) => <a className="option" key={url} href={'#' + url} onClick={close}>{label}</a>)}
      {!results.length && <p className="empty">无匹配结果</p>}
    </Modal>}
    {popup === 'account' && <Modal close={close} title="终端设置">
      <div className="setting split">当前权限<strong>{admin ? '管理员' : '仅查看'}</strong></div>
      <a className="setting link" href="#cloud" onClick={close}>拓竹云授权</a>
      <div className="setting split">浏览器通知{alertSupported ? <Toggle label="浏览器通知" checked={alerts && Notification.permission === 'granted'} onChange={async value => {
        if (value && await Notification.requestPermission() !== 'granted') return setError(new Error('浏览器未授予通知权限'))
        setAlerts(value)
      }}/> : <span className="muted">需要支持通知的 HTTPS 浏览器</span>}</div>
      {error != null && <Problem error={error}/>}
      <button className="outline" onClick={() => logout().catch(setError)}><LogOut/>退出登录</button>
    </Modal>}
  </>
}
