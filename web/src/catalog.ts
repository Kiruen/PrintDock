import Fuse from 'fuse.js'
import type {defaults} from './Plate'

export type Part={id:string;plate:string;name:string;plate_name:string;modifiers?:boolean}
export type Asset={recipe?:{source:string;part:string;printer_id:string;copies:number;material:string;layout?:typeof defaults;duration?:string;size_mm?:number[];part_name?:string};id:string;name:string;kind:string;origin:string;part_count:number;matches:Part[];labels:string[];alias:string;parts:Part[];size:number;ts:number;info?:{preview?:string;plates?:number[];material?:string;duration?:string;layers?:string;height?:string;walls?:string;infill?:string;nozzle?:string;grams?:string}}
export type Index={assets:Asset[];jobs:{id:number;name:string;printer:string;state:string;last:number;name_matches?:string[];material?:string}[];sync:Record<string,{status:string;found?:number;failed?:number}>}
export const kinds:Record<string,string>={model:'源模型',slice:'仅切片',project:'模型与切片'}
export const sources:Record<string,string>={slicer:'工作台切片',upload:'手动导入'}
export const origin=(a:Asset)=>sources[a.origin]||a.origin?.toUpperCase()||'未知来源'
export const material=(a:Asset)=>a.info?.material||a.recipe?.material||'未标注'
export const machine=(a:Asset)=>a.recipe?.printer_id?.toUpperCase()||(!sources[a.origin]?origin(a):'未指定')
export const format=(a:Asset)=>a.name.split('.').pop()!.toUpperCase()
export const plateNos=(a:Asset)=>a.info?.plates??[]
export const dimensions:Record<string,{label:string;read:(a:Asset)=>string}>={
 device:{label:'打印机',read:machine},
 source:{label:'来源',read:origin},
 format:{label:'格式',read:format},
 material:{label:'材料',read:material},
 height:{label:'层高',read:a=>a.info?.height?a.info.height+' mm':'未标注'},
 size:{label:'文件大小',read:a=>a.size<1048576?'小于 1 MB':a.size<10485760?'1 至 10 MB':'10 MB 及以上'},
 capabilities:{label:'可用操作',read:a=>a.origin==='slicer'?'可发起打印':a.part_count?'可重新摆盘':'仅查看切片'},
}
export type Query={text:string;kind:string;filters:Record<string,string[]>;days:number;star:boolean}
export const initial:Query={text:'',kind:'',filters:{},days:0,star:false}
export function searchIndex(assets:Asset[]){
 return new Fuse(assets,{keys:[{name:'alias',weight:3},{name:'name',weight:3},'labels','matches.name','matches.plate_name','id','origin','info.material','recipe.part_name','recipe.printer_id'],threshold:.28,ignoreLocation:true,ignoreFieldNorm:true,includeScore:true})
}
export function find(assets:Asset[],index:Fuse<Asset>,text:string){
 const words=text.trim().normalize('NFKC').split(/\s+/).filter(Boolean)
 if(!words.length)return assets
 const scores=new Map(assets.map(a=>[a.id,0]))
 for(const word of words){
 const hits=new Map(index.search(word).map(r=>[r.item.id,r.score??0]))
 for(const [id,n] of scores){if(hits.has(id))scores.set(id,n+hits.get(id)!);else scores.delete(id)}
 }
 return assets.filter(a=>scores.has(a.id)).sort((a,b)=>scores.get(a.id)!-scores.get(b.id)!)
}
export function refine(items:Asset[],q:Query,stars:string[],sort:string){
 const threshold=Date.now()/1000-q.days*86400
 const out=items.filter(a=>(!q.kind||a.kind===q.kind)&&(!q.star||stars.includes(a.id))&&(!q.days||a.ts>=threshold)&&Object.entries(q.filters).every(([key,arr])=>!arr.length||arr.includes(dimensions[key].read(a))))
 const collator=new Intl.Collator('zh-CN',{numeric:true})
 return out.sort((a,b)=>{switch(sort){
 case 'name':return collator.compare(a.alias||a.name,b.alias||b.name)
 case 'small':return a.size-b.size
 case 'large':return b.size-a.size
 case 'old':return a.ts-b.ts
 case 'parts':return b.part_count-a.part_count
 case 'new':return b.ts-a.ts
 default:return 0
 }})
}
