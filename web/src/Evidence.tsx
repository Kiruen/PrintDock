import {useState} from 'react'
import useSWR from 'swr'
import {Settings2,Camera} from 'lucide-react'
import {write} from './api'
import {Problem,Modal,Wait} from './shared'
import type {Printer} from './domain'
import './vault.css'
type Policy={camera:string;enabled:boolean;auto_pause:boolean;layer_frames:boolean;frames:number;threshold:number;interval:number;growth_layers:number}
type Entry={id:number;kind:string;ts:number;layer:number;job:number;available:number;digest:string;metadata:{camera?:string;resolution?:number[];state?:Printer;layer_after?:number;vision?:{score?:number;first_suspect?:number;last_normal?:number}}}
type Data={cameras:string[];records:Entry[];policy:Policy;model_configured:boolean}
const labels:Record<string,string>={manual:'手动留图',alarm:'疑似炒面',suspect:'疑似异常',normal:'低于阈值',unchanged:'画面相同',unrated:'未判定',offline:'离线',restart:'服务启动',transition:'状态切换',fault:'设备异常',camera_gap:'采图失败',action:'处置回执',policy:'策略变更',inference_error:'推理失败',air_watch:'疑似空打',frozen:'画面冻结'}
export function Evidence({printers,admin,id,job}:{printers:Printer[];admin:boolean;id?:string;job?:string}){
 const [device,D]=useState(printers.find(p=>p.id===id)?.id??printers[0]?.id)
 const [layer,L]=useState(''),[cursor,C]=useState(0),[selected,S]=useState<number>(),[settings,P]=useState<Policy>(),[busy,B]=useState(false),[err,E]=useState<unknown>()
 const base='evidence/'+device
 const {data,error,mutate}=useSWR<Data>(base+'?before='+cursor+(layer?'&layer='+encodeURIComponent(layer):'')+(job?'&job='+encodeURIComponent(job):''),{refreshInterval:10000})
 const entry=data?.records.find(r=>r.id===selected)??data?.records.find(r=>r.available)??data?.records[0]
 async function send(policy?:Policy){
  B(true);E(undefined)
  try{await write(base+(policy?'/policy':'/capture'),policy??{},policy?'PUT':'POST');P(undefined);C(0);S(undefined);await mutate()}catch(e){E(e)}finally{B(false)}
 }
 const img='/api/'+base+'/'+entry?.id+'/image'
 return <>
 <div className="title split flex-row"><h1>现场记录</h1><div className="row flex-row">
 {!job&&<select value={device} onChange={e=>{D(e.target.value);C(0);S(undefined)}}>{printers.map(p=><option key={p.id} value={p.id}>{p.model}</option>)}</select>}
 {job&&<a className="link" href="#evidence">任务 #{job} · 查看全部</a>}
 <input style={{width:100}} placeholder="全部层" type="number" min={0} value={layer} onChange={e=>{L(e.target.value);C(0)}}/>
 {admin&&data&&<><button className="outline" onClick={()=>P(data.policy)}><Settings2/>监测策略</button>
 {!job&&<button className="primary" disabled={busy} onClick={()=>send()}><Camera/>留图</button>}</>}</div></div>
 {err!=null&&<Problem error={err}/>}
 {error?<Problem error={error}/>:!data?<Wait/>:<><p className="muted">{data.policy.enabled?'任务中留图 · '+data.policy.interval+' 秒':'监测停用'} · {data.model_configured?'视觉模型已配置':'未配置模型'} · {data.policy.auto_pause?'自动暂停开启':'仅告警'}</p>
 <div className="evidence"><section>{entry?<div className="stack">
 {entry.available?<a href={img} target="_blank" rel="noreferrer"><img src={img} alt={'打印现场 #'+entry.id}/></a>:<div className="empty">{entry.digest?'原图已清理，校验值仍可查':'此记录无留图'}</div>}
 <b>#{entry.id} · {new Date(entry.ts*1000).toLocaleString()} · {labels[entry.kind]??entry.kind}</b>
 <small>{!entry.metadata.camera||entry.metadata.camera==="builtin"?"内置相机":entry.metadata.camera} {entry.metadata.resolution?.join(" × ")}</small><span>{entry.metadata.state?.subtask_name}</span><span>第 {entry.layer??'–'} 层 {entry.metadata.layer_after!=null&&entry.metadata.layer_after!==entry.layer?'至 '+entry.metadata.layer_after+' 层':''} · 喷嘴 {entry.metadata.state?.nozzle_temper?.toFixed(1)??'–'} °C · 炒面分数 {entry.metadata.vision?.score??'–'}</span>
 <details><summary>状态、检测结果与图像校验值</summary><pre>{JSON.stringify(entry,null,2)}</pre></details></div>:<div className="empty">暂无匹配记录</div>}</section>
 <section>{data.records.map(r=><button className="setting split" style={{width:'100%',color:r===entry?'var(--green)':undefined}} key={r.id} onClick={()=>S(r.id)}><time>{new Date(r.ts*1000).toLocaleTimeString()}</time> {labels[r.kind]??r.kind} <span>{r.layer??'–'} 层</span></button>)}
 {cursor>0&&<button className="link" onClick={()=>C(0)}>最新</button>}
 {data.records.length===24&&<button className="link" onClick={()=>C(data.records[23].id)}>更早记录</button>}</section></div></>}
 {settings&&<Modal title="监测策略" close={()=>P(undefined)}><div className="stack">
 <label className="split">分析图源<select value={settings.camera} onChange={e=>P({...settings,camera:e.target.value})}>{data?.cameras.map(k=><option key={k} value={k}>{k==='builtin'?'内置相机':k}</option>)}</select></label>
 {([['enabled','任务中监测'],['layer_frames','层号变化时附加采图'],['auto_pause','连续疑似炒面后尝试暂停']] as const).map(([k,t])=><label className="split" key={k}>{t}<input type="checkbox" checked={settings[k]} onChange={e=>P({...settings,[k]:e.target.checked})}/></label>)}
 {([['interval','间隔（秒）',5,300,1],['frames','连续帧数',2,12,1],['threshold','分数阈值',.5,.999,.01],['growth_layers','空打复核跨度（层）',4,100,1]] as const).map(([k,t,min,max,step])=><label className="split" key={k}>{t}<input type="number" value={settings[k]} min={min} max={max} step={step} onChange={e=>P({...settings,[k]:+e.target.value})}/></label>)}
 <small>可用暂停权限取决于固件，未确认的指令不会自动重试。</small>
 {err!=null&&<Problem error={err}/>}<button className="primary" disabled={busy} onClick={()=>send(settings)}>保存策略</button></div></Modal>}
 </>
}
