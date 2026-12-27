import {useDeferredValue,useMemo,useState} from 'react'
import * as Popover from '@radix-ui/react-popover'
import {Search, SlidersHorizontal, Star, LayoutGrid,List,Ellipsis,ChevronDown,ChevronLeft,ChevronRight,X, History, Bookmark, RefreshCw, Layers,Archive,ImageOff,Box,Clock3, ListFilter} from 'lucide-react'
import {usePref} from './api'
import {IconButton} from './shared'
import {size} from './domain'
import {type Asset,type Index, type Query, initial, searchIndex,find,refine,kinds,origin,material,dimensions,format} from './catalog'
import './catalog.css'

export function Thumb({a,plate=0,large=false}:{a:Asset;plate?:number;large?:boolean}){
 const [failed,set]=useState(false)
 return failed?<span className="no-pic"><ImageOff/>暂无预览</span>:<img loading={large?'eager':'lazy'} decoding="async" src={'/api/library/assets/'+a.id+'/preview?plate='+plate} alt={a.name+' 预览'} onError={()=>set(true)}/>
}

type Props={data:Index;stars:string[];favorite:(a:Asset)=>void;open:(a:Asset)=>void;menu:(a:Asset)=>void;query:Query;update:(q:Query)=>void;refresh:()=>void;loading:boolean}
export function CatalogBrowser({data,stars,favorite,open,menu,query:q,update,refresh,loading}:Props){
 const [view,V]=usePref('assets-layout','grid'),[sort,S]=usePref('assets-order','match')
 const [recent,H]=usePref<string[]>('asset-history',[]),[saved,B]=usePref<Query[]>('asset-filters',[])
 const [page,P]=useState(0),[jobs,J]=useState(false)
 const index=useMemo(()=>searchIndex(data.assets),[data.assets])
 const text=useDeferredValue(q.text)
 const found=useMemo(()=>find(data.assets,index,text),[data.assets,index,text])
 const result=useMemo(()=>refine(found,q,stars,sort),[found,q,stars,sort])
 const limit=view==='grid'?12:20
 const pages=Math.max(1,Math.ceil(result.length/limit))
 const current=Math.min(page,pages-1)
 const subset=result.slice(current*limit,(current+1)*limit)
 const filters=Object.entries(q.filters).flatMap(([key,vals])=>vals.map(v=>({key,v})))
 const patch=(delta:Partial<Query>)=>{P(0);update({...q,...delta})}
 const toggle=(key:string,v:string)=>{
 const prev=q.filters[key]??[]
 patch({filters:{...q.filters,[key]:prev.includes(v)?prev.filter(x=>x!==v):[...prev,v]}})
 }
 const remember=()=>{const t=q.text.trim();if(t)H([t,...recent.filter(x=>x!==t)].slice(0,8))}
 const bookmarks=(item:Query)=>[item.text,kinds[item.kind],item.star?'收藏':'',...Object.values(item.filters).flat(),item.days?item.days+' 天':''].filter(Boolean).join(' · ')
 const history=data.jobs.filter(j=>!q.text||[j.name,j.material,j.printer].join(' ').toLowerCase().includes(q.text.toLowerCase())||j.name_matches?.some(k=>found.some(a=>a.id===k)))
 const filterPop=(keys:string[],title:string,advanced=false)=><Popover.Root key={title}>
 <Popover.Trigger className="outline" data-active={keys.some(key=>q.filters[key]?.length)||advanced&&q.days>0}>{advanced?<SlidersHorizontal/>:null}{title}<ChevronDown/></Popover.Trigger>
 <Popover.Portal><Popover.Content sideOffset={6} collisionPadding={10} className="catalog-pop">
 {keys.map(key=>{
 const d=dimensions[key]
 const options=[...new Set(data.assets.map(d.read))].sort()
 return <fieldset key={key}><legend>{d.label}</legend>{options.map(v=><label key={v}><input type="checkbox" checked={q.filters[key]?.includes(v)??false} onChange={()=>toggle(key,v)}/>{v}<small>{found.filter(a=>d.read(a)===v).length}</small></label>)}</fieldset>
 })}
 {advanced&&<label>入库时间<select value={q.days} onChange={e=>patch({days:+e.target.value})}>{[0,1,7,30,90].map(d=><option value={d} key={d}>{d?'近 '+d+' 天':'不限'}</option>)}</select></label>}
 <div className="split"><button className="link" onClick={()=>patch({filters:Object.fromEntries(Object.entries(q.filters).filter(([k])=>!keys.includes(k))),days:advanced?0:q.days})}>重置</button>
 <Popover.Close className="primary">查看 {result.length} 项</Popover.Close></div></Popover.Content></Popover.Portal></Popover.Root>
 return <div className="catalog">
 <div className="cat-tabs">
 {Object.entries({'':'全部资产',...kinds}).map(([id,label])=><button key={id} aria-pressed={!jobs&&q.kind===id&&!q.star} onClick={()=>{J(false);patch({kind:id,star:false})}}>{label}<small>{id?found.filter(a=>a.kind===id).length:found.length}</small></button>)}
 <button aria-pressed={q.star&&!jobs} onClick={()=>{J(false);patch({star:!q.star,kind:''})}}><Star/>收藏<small>{stars.length}</small></button>
 <button aria-pressed={jobs} onClick={()=>J(true)}><Clock3/>打印记录<small>{history.length}</small></button></div>
 <div className="cat-search">
 <div className="cat-input"><Search/><input type="search" aria-label="搜索资产" placeholder="搜索文件、别名、零件、盘名或哈希值" value={q.text} onChange={e=>patch({text:e.target.value})} maxLength={100} onKeyDown={e=>{if(e.key==='Enter')remember();if(e.key==='Escape')patch({text:''})}}/>
 {q.text&&<IconButton icon={X} label="清空搜索" onClick={()=>patch({text:''})}/>}
 <Popover.Root><Popover.Trigger asChild><IconButton icon={History} label="最近搜索与已存筛选"/></Popover.Trigger>
 <Popover.Portal><Popover.Content className="catalog-pop" sideOffset={8} collisionPadding={8}>
 <div className="split"><b>最近搜索</b><button className="link" onClick={()=>H([])}>清空</button></div>
 {!recent.length&&<small>暂无搜索记录</small>}
 {recent.map(t=><Popover.Close key={t} onClick={()=>patch({text:t})}><History/>{t}</Popover.Close>)}
 <b>已存筛选</b>{!saved.length&&<small>暂无已存筛选</small>}
 {saved.map((s,i)=><div className="split" key={i}><Popover.Close onClick={()=>{J(false);patch(s)}}>{bookmarks(s)}</Popover.Close><IconButton label="移除筛选方案" icon={X} onClick={()=>B(saved.filter(x=>x!==s))}/></div>)}
 </Popover.Content></Popover.Portal></Popover.Root>
 </div>
 {!jobs&&<>{filterPop(['device'],'打印机')}{filterPop(['format'],'格式')}{filterPop(['material'],'材料')}{filterPop(['source','height','capabilities','size'],'更多筛选',true)}</>}
 </div>
 {!jobs&&bookmarks(q)&&<div className="cat-tags">{filters.map(({key,v})=><button key={key+v} onClick={()=>toggle(key,v)}>{dimensions[key].label} · {v}<X/></button>)}
 {q.days>0&&<button onClick={()=>patch({days:0})}>近 {q.days} 天<X/></button>}
 <button disabled={saved.some(x=>bookmarks(x)===bookmarks(q))} onClick={()=>{remember();B([q,...saved].slice(0,12))}}><Bookmark/>{saved.some(x=>bookmarks(x)===bookmarks(q))?'已保存':'保存筛选'}</button>
 <button className="link" onClick={()=>patch(initial)}>全部清除</button></div>}
 {jobs?<div className="cat-jobs">{history.map(j=><div key={j.id} className="setting split wraptext"><div><b>{j.name}</b><div className="muted">{new Date(j.last*1000).toLocaleString()} · {j.printer.toUpperCase()} · {j.state} · {j.material}</div></div><a className="link" href={'#evidence/'+j.printer+'/'+j.id}>现场</a></div>)}{!history.length&&<p className="empty">没有匹配的打印记录</p>}</div>:<>
 <div className="cat-bar split flex-row"><span className="inline" aria-live="polite"><b>{result.length} 项资产</b><small>{size(result.reduce((n,a)=>n+(a.size||0),0))}</small><IconButton icon={RefreshCw} label="刷新资产" className={loading?'spin':''} onClick={refresh}/></span>
 <div className="row"><label className="inline"><ListFilter/><select aria-label="资产排序" value={sort} onChange={e=>{S(e.target.value);P(0)}}>{Object.entries({match:q.text?'相关度':'最近入库',new:'入库时间降序',old:'最早入库',name:'名称',large:'最大文件',small:'最小文件',parts:'实例最多'}).map(([id,label])=><option key={id} value={id}>{label}</option>)}</select></label>
 <div className="segments"><IconButton icon={LayoutGrid} label="网格视图" aria-pressed={view==='grid'} onClick={()=>{V('grid');P(0)}}/><IconButton icon={List} label="列表视图" aria-pressed={view==='list'} onClick={()=>{V('list');P(0)}}/></div></div></div>
 <div className={'cat-results '+view}>
 {subset.map(a=>{
 const starred=stars.includes(a.id),info=a.info
 const match=text? a.matches.find(m=>(m.name+' '+m.plate_name).toLowerCase().includes(text.toLowerCase())):undefined
 const sub=match?'盘 '+match.plate+' · '+match.name:a.alias?a.name:a.labels?.[0]||a.recipe?.part_name||(a.part_count?a.part_count+' 个实例':a.id.slice(0,10))
 const show=()=>{remember();open(match?{...a,matches:[match]}:{...a,matches:[]})}
 return <article key={a.id} className="cat-item">
 <button className="cat-photo" onClick={show}><Thumb a={a}/><span>{format(a)}</span></button>
 <button className="cat-title" onClick={show} title={a.alias||a.name}><b>{a.alias||a.name}</b><small title={sub}>{sub}</small></button>
 <div className="cat-spec"><span data-kind={a.kind}>{a.kind==='slice'?<Layers/>:<Box/>}{kinds[a.kind]}</span><small>{origin(a)}</small><small>{material(a)}</small></div>
 <div className="cat-time"><small>{info?.duration||size(a.size||0)}</small><small>{a.ts?new Date(a.ts*1000).toLocaleDateString():''}</small></div>
 <div className="cat-tools"><IconButton icon={Star} label={starred?'取消收藏':'收藏资产'} aria-pressed={starred} onClick={()=>favorite(a)}/><IconButton icon={Ellipsis} label="资产操作" onClick={()=>menu(a)}/></div>
 </article>})}</div>
 {!subset.length&&<div className="cat-empty"><Archive/><h2>没有匹配的资产</h2><button className="link" onClick={()=>patch(initial)}>清除搜索与筛选</button></div>}
 {pages>1&&<div className="cat-pages"><IconButton icon={ChevronLeft} label="上一页" disabled={!current} onClick={()=>{P(current-1);window.scrollTo(0,0)}}/>{current+1} / {pages}<IconButton icon={ChevronRight} label="下一页" disabled={current+1===pages} onClick={()=>{P(current+1);window.scrollTo(0,0)}}/></div>}
 </>}
 </div>
}
