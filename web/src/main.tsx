import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { KeyRound, LogIn, Moon, Sun } from 'lucide-react'
import { SWRConfig } from 'swr'
import { expireEvent, get, usePref, write } from './api'
import type { Session } from './domain'
import { IconButton, Problem, Wait } from './shared'
import { Console } from './Console'
import './style.css'

const token = new URLSearchParams(location.hash.slice(1)).get('token')
if (token !== null) history.replaceState(null, '', location.pathname)
const firstLogin = token ? write<Session>('session', { token }) : get<Session>('session')

export function Brand() {
  return <a className="brand" href="#home"><img src="/mark.svg" width="32" height="32" alt=""/>PrintDock</a>
}

function App() {
  const [session, setSession] = useState<Session>()
  const [error, setError] = useState<unknown>()
  const [loading, setLoading] = useState(true)
  const [dark, setDark] = usePref('dark', matchMedia('(prefers-color-scheme: dark)').matches)
  const theme = <IconButton icon={dark ? Sun : Moon} label={dark ? '浅色模式' : '深色模式'} onClick={() => setDark(!dark)} />
  useEffect(() => { document.documentElement.dataset.theme = dark ? 'dark' : 'light' }, [dark])
  useEffect(() => {
    firstLogin.then(setSession).catch(setError).finally(() => setLoading(false))
    const expire = () => setSession(undefined)
    window.addEventListener(expireEvent, expire)
    return () => window.removeEventListener(expireEvent, expire)
  }, [])
  async function login(value: string) {
    setError(undefined)
    setLoading(true)
    try { setSession(await write<Session>('session', { token: value.trim() })) }
    catch (e) { setError(e) }
    finally { setLoading(false) }
  }
  if (session?.authenticated) return <SWRConfig value={{ fetcher: get, provider: () => new Map(), errorRetryCount: 2, errorRetryInterval: 4000 }}>
    <Console admin={session.role === 'admin'} theme={theme} logout={async () => {
      await write('session', undefined, 'DELETE')
      setSession(undefined)
      location.hash = 'home'
    }}/>
  </SWRConfig>
  return <main className="login">
    <form onSubmit={e => { e.preventDefault(); login(String(new FormData(e.currentTarget).get('key'))) }}>
      <div className="split"><Brand/>{theme}</div>
      <h1>登录打印终端</h1>
      {loading ? <Wait/> : <>
        <label htmlFor="key" className="inline"><KeyRound/>访问密钥</label>
        <input type="password" id="key" name="key" autoComplete="current-password" required autoFocus/>
        {error != null && <Problem error={error}/>}
        <button className="primary" type="submit">登录<LogIn/></button>
      </>}
    </form>
  </main>
}
createRoot(document.getElementById('root')!).render(<App/>)
