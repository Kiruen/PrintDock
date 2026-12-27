import {useState} from 'react'
import useSWR, {useSWRConfig} from 'swr'
import {Crosshair, Fan, Home, Move, Spool, Thermometer, ArrowUpLeft, ArrowUpRight, ArrowDownLeft, ArrowDownRight} from 'lucide-react'
import {endpoint, write} from './api'
import {fan, round, type Printer} from './domain'
import {Modal, Problem, Wait} from './shared'
import './control.css'

type Operation={id:string;group:string;label:string;limits:number[];unit:string}
type Preview={ticket:string;label:string;group:string}
type Receipt={message:string;trace:string;elapsed_ms:number;label:string}
const defaults:Record<string,number>={nozzle:200,bed:55,x:128,y:128,z:30,feed:2,retract:2}
const groups=[['定位',Move],['温控',Thermometer],['耗材',Spool],['风扇',Fan]] as const
const icons:Record<string,typeof Home>={home:Home,center:Crosshair,front_left:ArrowDownLeft,front_right:ArrowDownRight,rear_left:ArrowUpLeft,rear_right:ArrowUpRight}
const notices:Record<string,string>={定位:'运动区域已清空，打印板安装正确，手和工具已移开',温控:'已核对材料和目标温度，加热期间会留在现场',耗材:'已确认料路和温度，操作可能自动加热及移动喷头',风扇:'已确认风扇周围无遮挡'}

export default function Control({p, admin}:{p:Printer;admin:boolean}){
 const url=endpoint(p.id)+'/controls'
 const {data,error}=useSWR<Operation[]>(url,{revalidateOnFocus:false,dedupingInterval:60000})
 const {mutate}=useSWRConfig()
 const [values,setValues]=useState(defaults)
 const [preview,setPreview]=useState<Preview>()
 const [result,setResult]=useState<Receipt>()
 const [busy,setBusy]=useState(false)
 const [issue,setIssue]=useState<unknown>()
 const locked=p.hardware?.authorization_enabled&&p.job_transport!=='cloud'
 const ready=admin&&!locked&&p.online&&['FINISH','IDLE'].includes(p.gcode_state??'')
 const homed=['x','y','z'].every(a=>p.hardware?.['homed_'+a])
 async function run(op?:Operation){
   if(busy||!ready)return
   setBusy(true);setIssue(undefined);setResult(undefined)
   try{
     if(op)setPreview(await write<Preview>(url+'/preview',{action:op.id,value:op.limits.length?values[op.id]??50:null}))
     else if(preview){
       setPreview(undefined)
       setResult(await write<Receipt>(url+'/execute',{ticket:preview.ticket,onsite:true}))
     }
   }catch(e){setIssue(e)}
   finally{setBusy(false);if(!op)void mutate('printers')}
 }
 if(error)return <Problem error={error}/>
 if(!data)return <Wait/>
 return <div className="control">
 <div className="split flex-row"><b>{p.name} · {p.job_transport==='cloud'?'云端通道':'局域网'}</b>
 <a className="link" href={'#printer/'+p.id+'/camera'}>现场相机</a></div>
 {!ready&&<p className="muted">{!admin?'仅查看':locked?<a className="link" href={'#cloud/'+p.id}>需要拓竹云授权</a>:'仅限在线空闲设备'}</p>}
 {issue!=null&&<Problem error={issue}/>}
 {busy&&<p role="status">正在核对设备状态…</p>}
 {result&&<p role="status">{result.label} · {result.message} · {result.elapsed_ms} ms · <a href="#events" className="link">#{result.trace}</a></p>}
 <div className="control-grid">{groups.map(([group,Icon])=><section key={group}>
 <h2 className="split"><span className="inline"><Icon/>{group}</span>
 <small>{group==='定位'?(homed?'三轴已归零':'尚未归零'):group==='温控'?'喷嘴 '+round(p.nozzle_temper)+'° / 热床 '+round(p.bed_temper)+'°':group==='风扇'?'部件 '+fan(p.cooling_fan_speed):'AMS · '+(p.ams?.ams?.length??0)}</small></h2>
 <div className="ctrl-buttons">{data.filter(o=>o.group===group).map(o=>{
 const [min,max]=o.limits
 const val=values[o.id]??50
 const disabled=busy||!ready||(group==='定位'&&o.id!=='home'&&!homed)
 const Symbol=icons[o.id]
 if(!o.limits.length)return <button key={o.id} className="outline" disabled={disabled} onClick={()=>run(o)}>{Symbol&&<Symbol/>}{o.label}</button>
 const target=o.id==='bed'?p.bed_target_temper:o.id==='nozzle'?p.nozzle_target_temper:undefined
 return <form className="ctrl-row" key={o.id} onSubmit={e=>{e.preventDefault();run(o)}}>
 <label htmlFor={'ctrl-'+o.id}>{o.label}{target!=null&&<small>目标 {target}°</small>}</label>
 {o.id==='ams'?<select required id="ctrl-ams" value={values.ams??''} onChange={e=>setValues({...values,ams:+e.target.value})}>
 <option value="" disabled>选择料槽</option>
 {p.ams?.ams?.flatMap(u=>u.tray.filter(t=>t.tray_type).map(t=><option key={u.id+'-'+t.id} value={4*Number(u.id)+Number(t.id)}>{Number(u.id)+1} / {Number(t.id)+1} · {t.tray_type}</option>))}</select>:
 <span className="inline"><input aria-label={o.label+'滑块'} type="range" min={min} max={max} value={Number.isFinite(val)?val:min} onChange={e=>setValues({...values,[o.id]:+e.target.value})}/>
 <input id={'ctrl-'+o.id} min={min} max={max} type="number" required value={Number.isFinite(val)?val:''} onChange={e=>setValues({...values,[o.id]:e.target.valueAsNumber})}/>{o.unit}</span>}
 <button className="outline" disabled={disabled} aria-label={'设置'+o.label}>设置</button>
 </form>
 })}</div></section>)}</div>
 {preview&&<Modal title={preview.label} close={()=>setPreview(undefined)}>
 <form className="stack" onSubmit={e=>{e.preventDefault();run()}}>
 <b>{p.name}</b>
 <label><input type="checkbox" required/> 我在现场，{notices[preview.group]}</label>
 <button className="primary" disabled={!ready||busy}>确认执行</button>
 </form></Modal>}
 </div>
}
