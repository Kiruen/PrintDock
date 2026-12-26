import {useState} from 'react'
import useSWR from 'swr'
import {Download,Upload,Layers3} from 'lucide-react'
import {get,write,response} from './api'
import {Problem,Wait,Modal} from './shared'
import type {Printer} from './domain'

type Part={id:string;plate:string;name:string;plate_name:string;modifiers?:boolean}
type Asset={id:string;name:string;kind:string;origin:string;part_count:number;matches:Part[];labels:string[];alias:string;parts:Part[]}
type Index={assets:Asset[];jobs:{id:number;name:string;printer:string;state:string;last:number}[];sync:Record<string,{status:string;found?:number;failed?:number}>}
export function Library({admin,printers}:{admin:boolean;printers:Printer[]}){
 const [q,Q]=useState(''),[selected,select]=useState<Asset>(),[busy,B]=useState(false),[err,E]=useState<unknown>()
 const [part,P]=useState(''),[count,C]=useState(2),[material,M]=useState('PETG'),[printer,D]=useState(printers[0]?.id??'p1s')
 const [result,R]=useState<{download:string;name:string}>()
 const {data,error,mutate}=useSWR<Index>('library/search?q='+encodeURIComponent(q),{refreshInterval:30000})
 async function run(fn:()=>Promise<void>){B(true);E(undefined);try{await fn()}catch(e){E(e)}finally{B(false)}}
 function open(a:Asset){run(async()=>{const detail=await get<Asset>('library/assets/'+a.id);select(detail);P(a.matches[0]?.id??'');R(undefined)})}
 const labels:Record<string,string>={model:'源模型',slice:'仅切片',project:'模型与切片'}
 return <>
 <div className="title split flex-row"><h1>资产库</h1><div className="row flex-row"><input placeholder="文件、零件、盘名" type="search" value={q} onChange={e=>Q(e.target.value)}/>
 {admin&&<label className="primary"><Upload/>导入<input hidden type="file" accept=".3mf,.stl,.gcode" onChange={e=>{const f=e.target.files?.[0];if(f)run(async()=>{await response('library/import?name='+encodeURIComponent(f.name),{method:'POST',body:f});Q('');await mutate()});e.target.value=''}}/></label>}</div></div>
 {error?<Problem error={error}/>:!data?<Wait/>:<>
 <p className="muted">{Object.entries(data.sync).map(([k,s])=>k.toUpperCase()+' · '+({ok:'同步正常',partial:'部分失败',unavailable:'同步不可用',waiting:'等待空闲'}[s.status]??s.status)+(s.found!=null?' · '+s.found+' 个缓存':'')).join('　')}</p>
 {data.assets.map(a=><div key={a.id} className="setting split wraptext">
 <div><button className="link" onClick={()=>open(a)}><Layers3/>{a.alias||a.name}</button>
 <div className="muted">{labels[a.kind]} · {a.origin} · {a.part_count} 个实例 · {a.id.slice(0,8)}</div>
 {a.labels.slice(0,3).map((n,i)=><small key={i}>{n} </small>)}
 {q&&a.matches.slice(0,3).map(m=><div className="muted" key={m.id}>盘 {m.plate} · {m.name}</div>)}</div>
 {admin&&<a className="icon" title="下载原文件" href={'/api/library/files/'+a.id}><Download/></a>}</div>)}
 {!data.assets.length&&<p className="empty">无匹配资产</p>}
 <h2>打印记录</h2>{data.jobs.map(j=><div key={j.id} className="setting split wraptext"><div>{j.name}<div className="muted">{new Date(j.last*1000).toLocaleString()} · {j.printer} · {j.state}</div></div><a className="link" href={'#evidence/'+j.printer+'/'+j.id}>现场</a></div>)}</>}
 {busy&&<Wait/>}{!selected&&err!=null&&<Problem error={err}/>}
 {selected&&<Modal title="资产详情" close={()=>{select(undefined);E(undefined)}}>
 <div className="stack"><b>{selected.name}</b>
 {admin&&<form className="row" onSubmit={e=>{e.preventDefault();const alias=String(new FormData(e.currentTarget).get('alias'));run(async()=>{await write('library/assets/'+selected.id+'?alias='+encodeURIComponent(alias),{},'PATCH');await mutate();select(undefined)})}}><input name="alias" placeholder="别名" defaultValue={selected.alias}/><button className="outline">保存</button></form>}
 {selected.parts.length?<><label>零件与原盘<select value={part} onChange={e=>{P(e.target.value);R(undefined)}}><option value="">选择零件</option>{selected.parts.map(o=><option key={o.id} value={o.id} disabled={o.modifiers}>#{o.id} · 盘 {o.plate} · {o.name}</option>)}</select></label>
 {admin&&<><div className="row flex-row"><select value={printer} onChange={e=>D(e.target.value)}>{printers.map(p=><option key={p.id} value={p.id}>{p.model}</option>)}</select><select value={material} onChange={e=>M(e.target.value)}><option>PLA</option><option>PETG</option></select><label>件数 <input type="number" min={1} max={12} value={count} onChange={e=>C(+e.target.value)}/></label></div>
 <small>0.4 mm 喷嘴 · 标准 0.20 mm · 仅生成文件</small>
 <button className="primary" disabled={!part||busy} onClick={()=>run(async()=>{R(undefined);R(await write('library/plates',{asset:selected.id,part,material,printer,copies:count}));await mutate()})}>{busy?'正在切片':'生成单盘切片'}</button></>}</>:<p>仅有切片，不能重新排盘。</p>}
 {result&&<a className="link" href={result.download}>下载 · {result.name}</a>}{err!=null&&<Problem error={err}/>}</div></Modal>}
 </>
}
