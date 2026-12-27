import {useState} from 'react'
import useSWR from 'swr'
import {Upload,Cloud} from 'lucide-react'
import {defaults,LayoutEditor,StartPlate} from './Plate'
import {get,write,response,usePref} from './api'
import {Problem,Wait,Modal} from './shared'
import type {Printer} from './domain'

import {type Asset,type Index,initial,plateNos} from './catalog'
import {CatalogBrowser} from './CatalogBrowser'
import {Inspection} from './Inspection'
export function Library({admin,printers}:{admin:boolean;printers:Printer[]}){
 const [q,update]=useState(initial),[plate,setPlate]=useState(0),[selected,select]=useState<Asset>(),[busy,B]=useState(false),[err,E]=useState<unknown>()
 const [part,P]=useState(''),[count,C]=useState(2),[material,M]=useState('PETG'),[printer,D]=useState(printers[0]?.id??'p1s')
 const [menu,U]=useState<Asset>(),[layout,L]=useState(defaults),[stars,F]=usePref<string[]>('favorites',[])
 const [result,R]=useState<{asset:string;download:string;name:string}>()
 const {data,error,mutate,isValidating}=useSWR<Index>('library/search?catalog=true&limit=100',{refreshInterval:30000})
 async function run(fn:()=>Promise<void>){B(true);E(undefined);try{await fn()}catch(e){E(e)}finally{B(false)}}
 function open(a:Asset,n=1,preset=defaults,restore=false){U(undefined);run(async()=>{
 const r=restore?a.recipe:undefined
 const detail=await get<Asset>('library/assets/'+(r?.source??a.id))
 const item={...detail,info:data?.assets.find(x=>x.id===detail.id)?.info}
 const hit=r?.part??(q.text?a.matches[0]?.id:undefined)??(detail.parts.length===1?detail.parts[0].id:'')
 const candidate=Number(detail.parts.find(o=>o.id===hit)?.plate)
 select(item);setPlate(plateNos(item).includes(candidate)?candidate:plateNos(item)[0]||0);P(hit);C(r?.copies??n);L(r?.layout??preset);M(r?.material??'PETG');D(r?.printer_id??printers[0]?.id);R(undefined)
 })}
 function copy(value:string){U(undefined);run(async()=>{if(navigator.clipboard)await navigator.clipboard.writeText(value);else window.prompt('复制',value)})}
 function favorite(a:Asset){F(stars.includes(a.id)?stars.filter(x=>x!==a.id):[...stars,a.id])}
 function Q(text:string){update({...initial,text})}
 return <>
 <div className="cat-header title split flex-row"><div><h1>资产库</h1>
 <div className="cat-sync">{Object.entries(data?.sync??{}).map(([k,s])=><span key={k} title={'本轮失败 '+(s.failed??0)+' 项'} data-state={s.status}>{k.toUpperCase()} · {({ok:'同步正常',partial:'部分失败',unavailable:'同步不可用',waiting:'等待空闲'}[s.status]??s.status)}{s.found!=null?' · '+s.found+' 个缓存':''}</span>)}</div></div>
 <div className="row"><a className="outline" href="#cloud"><Cloud/>拓竹云授权</a>
 {admin&&<label className="primary"><Upload/>导入资产<input hidden type="file" accept=".3mf,.stl,.gcode" onChange={e=>{const f=e.target.files?.[0];if(f)run(async()=>{await response('library/import?name='+encodeURIComponent(f.name),{method:'POST',body:f});Q('');await mutate()});e.target.value=''}}/></label>}</div></div>
 {error?<Problem error={error} retry={mutate}/>:!data?<Wait/>:<CatalogBrowser data={data} stars={stars} favorite={favorite} open={open} menu={U} query={q} update={update} refresh={()=>mutate()} loading={isValidating}/>}
 {menu&&<Modal title="资产操作" close={()=>U(undefined)}><div className="stack"><strong>{menu.alias||menu.name}</strong><div className="asset-actions">
 {admin&&menu.origin==='slicer'&&<><button onClick={()=>open(menu)}>发起打印</button><button onClick={()=>open(menu,1,defaults,true)}>复用配方</button></>}
 {admin&&menu.part_count>0&&<>
 <button onClick={()=>open(menu)}>摆盘与调参</button>
 <button onClick={()=>open(menu,2,{...defaults,columns:2})}>一盘两件</button>
 <button onClick={()=>open(menu,4,{...defaults,columns:2})}>四件方阵</button>
 <button onClick={()=>open(menu,1,{...defaults,layer:.12})}>精细表面</button>
 <button onClick={()=>open(menu,1,{...defaults,walls:5,infill:35})}>加厚加强</button>
 <button onClick={()=>open(menu,1,{...defaults,layer:.24,infill:10})}>快速打样</button></>}
 <button onClick={()=>open(menu)}>详情{admin?'与别名':''}</button>
 <button onClick={()=>{F(stars.includes(menu.id)?stars.filter(x=>x!==menu.id):[...stars,menu.id]);U(undefined)}}>{stars.includes(menu.id)?'取消收藏':'收藏'}</button>
 <button onClick={()=>copy(menu.name)}>复制名称</button><button onClick={()=>copy(menu.id)}>复制 SHA-256</button>
 <button onClick={()=>{Q((menu.labels[0]||menu.name.split('.')[0]).slice(0,100));U(undefined)}}>查同名记录</button>
 <button onClick={()=>run(async()=>{const d=await get<Asset>('library/assets/'+menu.id);const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(d,null,2)],{type:'application/json'}));a.download=menu.id+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);U(undefined)})}>导出清单</button>
 {admin&&<a href={'/api/library/files/'+menu.id}>下载原文件</a>}
 {menu.recipe&&<><a href={'#evidence/'+menu.recipe.printer_id}>设备现场</a><a href={'#printer/'+menu.recipe.printer_id+'/camera'}>查看相机</a></>}
 </div></div></Modal>}
 {busy&&<Wait/>}{!selected&&err!=null&&<Problem error={err}/>}
 {selected&&<Modal wide title="资产详情" close={()=>{select(undefined);E(undefined)}}>
 <Inspection a={selected} plate={plate} onPlate={setPlate} star={stars.includes(selected.id)} toggle={()=>favorite(selected)} admin={admin} copy={()=>copy(selected.id)}/>
 {selected.labels?.length>0&&<details className="cat-labels"><summary>切片对象 · {selected.labels.length}</summary>{selected.labels.map((l,i)=><button className="link" key={i} onClick={()=>{Q(l.slice(0,100));select(undefined)}}>{l}</button>)}</details>}
 <div className="stack asset-editor" onChange={e=>{if(!(e.target instanceof HTMLInputElement&&e.target.required))R(undefined)}}>
 {admin&&<form className="row" onSubmit={e=>{e.preventDefault();const alias=String(new FormData(e.currentTarget).get('alias'));run(async()=>{await write('library/assets/'+selected.id+'?alias='+encodeURIComponent(alias),{},'PATCH');await mutate();select(undefined)})}}><input aria-label="资产别名" maxLength={100} name="alias" placeholder="别名" defaultValue={selected.alias}/><button className="outline">保存</button></form>}
 {selected.recipe&&<details><summary>切片配方</summary><pre>{JSON.stringify(selected.recipe,null,2)}</pre></details>}
 {selected.parts.length?<><label>零件与原盘<select value={part} onChange={e=>{P(e.target.value);const n=Number(selected.parts.find(o=>o.id===e.target.value)?.plate);if(plateNos(selected).includes(n))setPlate(n);R(undefined)}}><option value="">选择零件</option>{selected.parts.map(o=><option key={o.id} value={o.id} disabled={o.modifiers}>#{o.id} · 盘 {o.plate} · {o.name}</option>)}</select></label>
 {admin&&<><div className="row flex-row"><select value={printer} onChange={e=>D(e.target.value)}>{printers.map(p=><option key={p.id} value={p.id}>{p.model}</option>)}</select><select value={material} onChange={e=>M(e.target.value)}><option>PLA</option><option>PETG</option></select><label>件数 <input type="number" min={1} max={12} value={count} onChange={e=>C(+e.target.value)}/></label></div>
 <LayoutEditor layout={layout} change={L} count={count}/><small>0.4 mm 喷嘴 · 生成后另行确认打印</small>
 <button className="primary" disabled={!part||busy} onClick={()=>run(async()=>{R(undefined);R(await write('library/plates',{asset:selected.id,part,material,printer,copies:count,layout}));await mutate()})}>{busy?'正在切片':'生成单盘切片'}</button></>}</>:<p>仅切片 · 重新摆盘需要源模型</p>}
 {admin&&selected.origin==="slicer"&&!result&&<StartPlate id={selected.id}/>}
 {result&&<><StartPlate key={result.asset} id={result.asset}/><a className="link" href={result.download}>下载 · {result.name}</a></>}{err!=null&&<Problem error={err}/>}</div></Modal>}
 </>
}
