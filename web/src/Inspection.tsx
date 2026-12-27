import {useState} from 'react'
import {Star,ZoomIn,ZoomOut,Copy,Download,ChevronLeft,ChevronRight} from 'lucide-react'
import {Thumb} from './CatalogBrowser'
import {type Asset,plateNos,material,format,origin,kinds} from './catalog'
import {size} from './domain'
import {IconButton} from './shared'

export function Inspection({a,star,toggle,admin,copy,onPlate,plate}:{a:Asset;star:boolean;toggle:()=>void;admin:boolean;copy:()=>void;onPlate:(n:number)=>void;plate:number}){
 const [zoom,Z]=useState(false)
 const plates=plateNos(a),index=plates.indexOf(plate),r=a.recipe,i=a.info
 const facts={'来源':origin(a),'文件格式':format(a),'材料':material(a),'文件大小':size(a.size||0),'打印时长':i?.duration||r?.duration,'耗材用量':i?.grams&&i.grams+' g','层高':i?.height&&i.height+' mm','总层数':i?.layers,'墙层数':i?.walls,'填充率':i?.infill,'喷嘴':i?.nozzle&&i.nozzle+' mm','原盘数量':plates.length||undefined,'模型实例':a.parts.length||undefined,'零件尺寸':r?.size_mm?.join(' × '),'入库时间':a.ts?new Date(a.ts*1000).toLocaleString():'–'}
 return <div className="inspect">
 <div className={'inspect-image'+(zoom?' expanded':'')}>
 <div className="inspect-canvas"><Thumb a={a} key={plate} plate={plate} large/></div>
 <div className="split"><small>{{plate:'3MF 原盘预览',path:'挤出路径示意',mesh:'网格投影'}[i?.preview??'']||'资产预览'}</small>
 {plates.length>1&&<div className="inline"><IconButton label="上一盘" icon={ChevronLeft} disabled={index<=0} onClick={()=>onPlate(plates[index-1])}/><select aria-label="预览盘" value={plate} onChange={e=>onPlate(+e.target.value)}>{plates.map(n=><option value={n} key={n}>盘 {n}</option>)}</select><IconButton label="下一盘" icon={ChevronRight} disabled={index+1>=plates.length} onClick={()=>onPlate(plates[index+1])}/></div>}
 <IconButton icon={zoom?ZoomOut:ZoomIn} label={zoom?'缩小':'放大预览'} onClick={()=>Z(!zoom)}/></div></div>
 <div className="inspect-facts"><small>{kinds[a.kind]}</small>
 <h2>{a.alias||a.name}</h2>{a.alias&&<small>{a.name}</small>}
 <div className="row"><button title="复制 SHA-256" className="link" onClick={copy}>{a.id.slice(0,12)}<Copy/></button>
 <IconButton label={star?'取消收藏':'收藏资产'} icon={Star} onClick={toggle} aria-pressed={star}/>
 {admin&&<a className="icon" title="下载原文件" aria-label="下载原文件" href={'/api/library/files/'+a.id}><Download/></a>}</div>
 <dl>{Object.entries(facts).filter(([,v])=>v!=null).map(([name,v])=><div key={name}><dt>{name}</dt><dd>{v}</dd></div>)}</dl>
 </div></div>
}
