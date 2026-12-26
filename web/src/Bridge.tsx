import { useState } from 'react'
import { Archive, Copy } from 'lucide-react'
import { endpoint, get, write } from './api'
import { Modal, Problem } from './shared'

export function Bridge({ id, admin }: { id: string; admin: boolean }) {
  const [pending, setPending] = useState(false)
  const [result, setResult] = useState('')
  const [error, setError] = useState<unknown>()
  const [summary, setSummary] = useState('')
  const [confirm, setConfirm] = useState(false)
  async function submit(save: boolean) {
    setPending(true); setResult(''); setError(undefined)
    try {
      if (save && admin) {
        const { message } = await write<{message:string}>('bridge/' + encodeURIComponent(id), {})
        setResult(message)
      } else {
        const { text } = await get<{text:string}>(endpoint(id) + '/summary')
        try { await navigator.clipboard.writeText(text); setResult('摘要已复制') }
        catch { setSummary(text) }
      }
    } catch (e) { setError(e) }
    finally { setPending(false) }
  }
  return <div className="bridge">
    <div className="row">
      <button className="outline" disabled={pending} onClick={() => submit(false)}><Copy/>复制摘要</button>
      {admin && <button className="outline" disabled={pending} onClick={() => setConfirm(true)}><Archive/>归档到桌面</button>}
    </div>
    {confirm && <Modal title="归档到桌面？" close={() => setConfirm(false)}>
      <p>将发送 {id.toUpperCase()} 的打印摘要。桌面端可能同时保存当前浏览器上下文及屏幕截图。</p>
      <div className="row confirm">
        <button className="outline" onClick={() => setConfirm(false)}>取消</button>
        <button className="primary" onClick={() => { setConfirm(false); submit(true) }}>确认归档</button>
      </div>
    </Modal>}
    {error != null && <Problem error={error}/>}
    {result && <p role="status">{result}</p>}
    {summary && <Modal title="设备摘要" close={() => setSummary('')}><textarea autoFocus readOnly rows={6} value={summary} onFocus={e => e.target.select()}/></Modal>}
  </div>
}
