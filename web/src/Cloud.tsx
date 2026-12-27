import {useState} from 'react'
import {LockKeyhole} from 'lucide-react'
import {write} from './api'
import {Problem} from './shared'
import type {Printer} from './domain'

export function Cloud({printers}:{printers:Printer[]}){
 const [id,D]=useState(printers.find(p=>p.id===location.hash.split('/')[1])?.id??printers[0]?.id??''),[region,R]=useState('cn'),[account,A]=useState(''),[code,C]=useState(''),[msg,M]=useState(''),[error,E]=useState<unknown>(),[pending,B]=useState(false)
 async function submit(action:string){
  B(true);E(undefined);M('')
  try{
   if(action==='send'){await write('cloud/code',{account,region});M('验证码请求已提交')}
   else{await write('cloud/'+id+'/link',action==='link'?{account,region,code}:undefined,action==='link'?'POST':'DELETE');C('');A('');M(action==='link'?'账号和设备绑定已核对，动作权限待实测':'Dock 本地授权已移除')}
  }catch(e){E(e)}finally{B(false)}
 }
 return <><h1 className="title">拓竹云授权</h1>
 {location.protocol!=='https:'?<div className="stack" style={{maxWidth:420}}>
 <p>当前是局域网 HTTP 页面。拓竹账号和验证码只能在 HTTPS 页面提交。</p>
 <a className="primary" href={'/api/cloud/secure?printer='+encodeURIComponent(id)}><LockKeyhole/>前往 HTTPS 授权</a>
 <small>请先连接 Tailscale。首次访问安全地址时需重新登录 PrintDock。</small>
 </div>:
 <div className="stack" style={{maxWidth:480}}>
 <select value={id} onChange={e=>{D(e.target.value);M('')}}>{printers.map(p=><option key={p.id} value={p.id}>{p.name} · {p.job_transport==='cloud'?'云端通道已配置':'局域网'}</option>)}</select>
 <select value={region} onChange={e=>R(e.target.value)}><option value="cn">中国大陆</option><option value="global">国际</option></select>
 <input value={account} placeholder={region==='cn'?'拓竹账号邮箱或手机号':'拓竹账号邮箱'} onChange={e=>A(e.target.value)}/>
 <div className="row"><input placeholder="验证码" type="password" value={code} autoComplete="one-time-code" onChange={e=>C(e.target.value)}/><button className="outline" disabled={!account||pending} onClick={()=>submit('send')}>获取验证码</button></div>
 <small>向拓竹提交账号与验证码，服务器仅保存访问令牌和账号编号。绑定不代表固件允许控制。</small>
 <button disabled={!account||!code||pending} className="primary" onClick={()=>submit('link')}>验证并绑定到 Dock</button>
 {printers.find(p=>p.id===id)?.job_transport==='cloud'&&<button className="outline" disabled={pending} onClick={()=>submit('remove')}>移除 Dock 授权</button>}
 {msg}{error!=null&&<Problem error={error}/>}</div>}</>
}
