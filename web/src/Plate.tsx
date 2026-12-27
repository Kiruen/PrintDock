import {useState} from 'react'
import {Printer as Print} from 'lucide-react'
import {write} from './api'
import {Problem} from './shared'
export const defaults={columns:0,rotation:0,gap:8,layer:0.2,walls:null as number|null,infill:null as number|null,supports:false}
type Layout=typeof defaults
export function LayoutEditor({layout:l,change,count}:{layout:Layout;change:(v:Layout)=>void;count:number}){
 const columns=Math.min(count,l.columns)
 return <>
 {columns>0&&count<=12&&<div className="plate-grid" style={{gridTemplateColumns:'repeat('+columns+',1fr)',gap:l.gap/3}} aria-label="相对排布示意">{Array.from({length:count},(_,i)=><span key={i}>{i+1}</span>)}</div>}
 <div className="plate-fields">
 <label>排列<select value={l.columns} onChange={e=>change({...l,columns:+e.target.value})}><option value={0}>Orca 自动</option>{Array.from({length:Math.min(12,count)},(_,i)=><option key={i} value={i+1}>{i+1} 列</option>)}</select></label>
 <label>旋转<select value={l.rotation} onChange={e=>change({...l,rotation:+e.target.value})}>{[0,90,180,270].map(n=><option key={n} value={n}>{n}°</option>)}</select></label>
 <label>层高 mm<select value={l.layer} onChange={e=>change({...l,layer:+e.target.value})}>{[.12,.16,.2,.24].map(n=><option key={n}>{n}</option>)}</select></label>
 {([['gap','间距 mm',5,50],['walls','墙层数',1,20],['infill','填充 %',0,100]] as const).map(([k,title,min,max])=><label key={k}>{title}<input disabled={k==='gap'&&!columns} placeholder="默认" type="number" value={l[k]??''} min={min} max={max} onChange={e=>change({...l,[k]:e.target.value===''&&k!=='gap'?null:+e.target.value})}/></label>)}
 </div>
 <label className="split">启用支撑<input type="checkbox" checked={l.supports} onChange={e=>change({...l,supports:e.target.checked})}/></label>
 </>
}
type Ticket={ticket:string;recipe:{model:string;printer_id:string;part_name:string;material:string;copies:number;duration?:string}}
export function StartPlate({id}:{id:string}){
 const [preview,set]=useState<Ticket>(),[busy,B]=useState(false),[error,E]=useState<unknown>(),[task,T]=useState('')
 async function submit(){
 B(true);E(undefined)
 const url='library/assets/'+id
 try{
 if(!preview)set(await write<Ticket>(url+'/preflight'))
 else{set(undefined);T((await write<{task:string}>(url+'/start',{ticket:preview.ticket,bed_clear:true,spool_ready:true})).task)}
 }catch(e){E(e)}finally{B(false)}
 }
 const r=preview?.recipe
 return <div className="stack">
 {task?<b>设备已进入任务 {task}</b>:r?<form className="stack" onSubmit={e=>{e.preventDefault();submit()}}>
 <strong>{r.model} · {r.printer_id} · {r.part_name} × {r.copies} · {r.duration}</strong>
 <label><input type="checkbox" required/> 现场已确认热床清空、打印板安装到位</label>
 <label><input type="checkbox" required/> 已装外置 {r.material} 耗材，0.4 mm 喷嘴，不使用 AMS</label>
 <button disabled={busy} className="primary">确认开始打印</button></form>:<button className="primary" disabled={busy} onClick={submit}><Print/>{busy?'等待设备':'发起打印 · 预检'}</button>}
 {error!=null&&<><Problem error={error}/><a className="link" href="#cloud">拓竹云授权</a></>}
 </div>
}
