import { useEffect, useState } from 'react'

export const expireEvent = 'printdock:expired'

export async function response(path: string, options: RequestInit = {}) {
  const res = await fetch('/api/' + path, { cache: 'no-store', ...options })
  if (!res.ok) {
    if (res.status === 401 && path !== 'session') window.dispatchEvent(new Event(expireEvent))
    const { detail } = await res.json().catch(() => ({}))
    throw new Error(typeof detail === 'string' ? detail : '请求失败 (' + res.status + ')')
  }
  return res
}
export async function get<T>(path: string): Promise<T> {
  const res = await response(path)
  return res.json()
}
export async function write<T>(path: string, payload?: object, method = 'POST'): Promise<T> {
  const res = await response(path, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
  return res.status === 204 ? undefined as T : res.json()
}
export const endpoint = (id: string) => 'printers/' + encodeURIComponent(id)
export const message = (error: unknown) => error instanceof TypeError ? '无法连接终端，请检查网络' : error instanceof Error ? error.message : '请求未完成'

export function usePref<T>(key: string, initial: T) {
  const id = 'printdock:' + key
  const [value, set] = useState<T>(() => {
    try {
      const saved = localStorage.getItem(id)
      if (saved) return JSON.parse(saved) as T
    } catch { /* Private browsing or invalid preferences. */ }
    return initial
  })
  useEffect(() => {
    try { localStorage.setItem(id, JSON.stringify(value)) } catch { /* Use memory for this session. */ }
  }, [id, value])
  return [value, set] as const
}
