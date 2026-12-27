export type Session = { authenticated: boolean; role: 'admin' | 'viewer' | null }
export type Level = 'info' | 'warning' | 'error'
export type Log = {
  id: number
  ts: number
  printer_id: string
  kind: string
  level: Level
  message: string
}
export type Rule = {
  id: string
  name: string
  description: string
  category: string
  enabled: boolean
  level: Level
  threshold: number | null
  min: number | null
  max: number | null
  unit: string | null
}
export type PrinterFile = { name: string; size: number | null; directory: boolean; modified: string | null }
export type Stats = {
  hours: number
  samples: number
  online_minutes: number
  printing_minutes: number
  paused_minutes: number
  utilization_pct: number | null
  completed: number
  failed: number
  alerts: number
  max_bed_temp: number | null
  max_nozzle_temp: number | null
  avg_wifi_dbm: number | null
}
export type Reading = {
  online: boolean
  gcode_state?: string
  mc_percent?: number
  mc_remaining_time?: number
  layer_num?: number
  total_layer_num?: number
  nozzle_temper?: number
  nozzle_target_temper?: number
  bed_temper?: number
  bed_target_temper?: number
  wifi_signal?: string
}
export type Sample = Reading & { ts: number }
export type Spool = { id: string; tray_type?: string; tray_color?: string; tray_weight?: string; remain?: number; nozzle_temp_min?: string; nozzle_temp_max?: string }
export type Printer = Reading & {
  job_ref?: string | null
  job_transport?: 'lan' | 'cloud'
  network?: {ip:string;mac:string|null;verified:boolean}
  id: string
  name: string
  model: string
  age_s: number | null
  firmware: string | null
  light: 'on' | 'off' | null
  can_control: boolean
  ams?: {
    tray_now?: string
    ams?: { id: string; humidity?: string; temp?: string; tray: Spool[] }[]
  }
  vt_tray?: Spool
  subtask_name?: string
  print_type?: string
  nozzle_diameter?: string
  spd_mag?: number
  spd_lvl?: number
  cooling_fan_speed?: string
  heatbreak_fan_speed?: string
  big_fan1_speed?: string
  big_fan2_speed?: string
  print_error?: number
  hms?: unknown[]
  sdcard?: boolean
  modules?: Record<string,string>
  hardware?: Record<string,boolean>
  ipcam?: { resolution?: string; timelapse?: string; ipcam_record?: string }
  nozzle_type?: string
  queue_total?: number
}

const states: Record<string, [string, string]> = {
  RUNNING: ['打印中', 'green'], PAUSE: ['已暂停', 'amber'], PAUSED: ['已暂停', 'amber'],
  FAILED: ['打印失败', 'red'], FINISH: ['已完成', 'blue'], PREPARE: ['准备中', 'green'],
  IDLE: ['空闲', 'muted'], OFFLINE: ['离线', 'muted'], SLICING: ['切片中', 'green'],
}
export const status = (p: Reading) => !p.online ? states.OFFLINE : states[p.gcode_state ?? ''] ?? ['待确认', 'muted']
export const busy = (p: Reading) => p.online && !['FINISH', 'IDLE', 'FAILED'].includes(p.gcode_state ?? '')
export const numeric = (x: unknown): x is number => typeof x === 'number' && Number.isFinite(x)
export const round = (x?: number | null) => numeric(x) ? Math.round(x) : '–'
export const percent = (x?: number | null) => numeric(x) ? Math.min(100, Math.max(0, Math.round(x))) : 0
export const fan = (x?: string) => x != null && Number.isFinite(+x) ? percent(+x * 100 / 15) + '%' : '–'
export const clock = (msec: number, seconds = false) => new Date(msec).toLocaleTimeString('zh-CN', {
  hour: '2-digit', minute: '2-digit', ...(seconds && { second: '2-digit' }), hourCycle: 'h23',
})
export const dateTime = (sec: number) => new Date(sec * 1000).toLocaleString('zh-CN', {
  month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})
export function duration(mins?: number | null) {
  if (!numeric(mins) || mins < 0) return '–'
  const minutes = Math.round(mins)
  const hours = Math.floor(minutes / 60)
  return (hours ? hours + ' 小时 ' : '') + (hours && !(minutes % 60) ? '' : minutes % 60 + ' 分').trim()
}
export function size(bytes: number | null) {
  if (!numeric(bytes) || bytes < 0) return '–'
  if (bytes < 1024) return bytes + ' B'
  const n = Math.min(3, Math.floor(Math.log2(bytes) / 10))
  return (bytes / 1024 ** n).toFixed(1) + [' B', ' KB', ' MB', ' GB'][n]
}
export function filamentColor(hex?: string) {
  return hex && /^[a-f\d]{6}([a-f\d]{2})?$/i.test(hex) ? '#' + hex.slice(0, 6) : undefined
}
export function estimate(grams: number, price: number, minutes: number, watts: number, tariff: number) {
  const material = grams * price / 1000
  const energy = watts * minutes / 60000
  const electricity = energy * tariff
  return { material, energy, electricity, total: material + electricity }
}
