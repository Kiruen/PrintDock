import {describe,expect,it} from 'vitest'
import {find,refine,initial,searchIndex,type Asset} from '../src/catalog'
const rows:Asset[]=Array.from({length:60},(_,i)=>({name:'file'+i+'.3mf',origin:i%2?'a1':'p1s',id:String(i),kind:'slice',part_count:0,alias:"",parts:[],size:i,ts:0,info:{material:'PLA'},labels:[],matches:i===59?[{id:'1',plate:'1',name:'球头柱',plate_name:'装配'}]:[]}))
describe('assets',()=>{
 it('looks up parts and metadata beyond the first page',()=>{
 expect(find(rows,searchIndex(rows),'球头柱 PLA').map(a=>a.id)).toEqual(['59'])
 })
 it('intersects filters and collections',()=>{
 expect(refine(rows,{...initial,star:true,filters:{device:['A1'],material:['PLA']}},['58','59'],'name').map(a=>a.id)).toEqual(['59'])
 })
 it('preserves sort order across pages',()=>{
 expect(refine(rows,initial,[],'large')[0].id).toBe('59')
 expect(refine(rows,initial,[],'name')[5].id).toBe('5')
 })
})
