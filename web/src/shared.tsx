import { useEffect, useRef, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { CircleAlert, LoaderCircle, X, type LucideIcon } from 'lucide-react'
import { message } from './api'

export function IconButton({ icon: Icon, label, className = '', ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { icon: LucideIcon; label: string }) {
  return <button type="button" className={'icon ' + className} aria-label={label} title={label} {...props}><Icon /></button>
}
export function Segments<T extends string | number>({ options, value, onChange, label }: {
  options: [T, string][]; value: T; onChange: (x: T) => void; label: string
}) {
  return <div className="segments" role="group" aria-label={label}>
    {options.map(([id, text]) => <button key={id} aria-pressed={value === id} onClick={() => onChange(id)}>{text}</button>)}
  </div>
}
export function Modal({ title, close, children, wide }: { title: string; close: () => void; children: ReactNode; wide?: boolean }) {
  const el = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = el.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return <dialog ref={el} aria-label={title} className={wide ? 'wide' : ''}
    onCancel={close} onClick={e => { if (e.target === e.currentTarget) close() }}>
    <div className="dialog-inner">
      <div className="split"><h2>{title}</h2><IconButton icon={X} label="关闭" onClick={close}/></div>
      {children}
    </div>
  </dialog>
}
export function Wait() {
  return <div className="empty inline" role="status"><LoaderCircle className="spin"/>正在同步</div>
}
export function Problem({ error, retry }: { error: unknown; retry?: () => unknown }) {
  return <div className="problem inline" role="alert"><CircleAlert/>{message(error)}{retry && <button onClick={() => retry()}>重试</button>}</div>
}
export function Toggle({ checked, onChange, label, disabled }: { checked: boolean; onChange: (val: boolean) => void; label: string; disabled?: boolean }) {
  return <button type="button" disabled={disabled} className="toggle" role="switch" aria-label={label} aria-checked={checked}
    onClick={() => onChange(!checked)}><span/></button>
}
