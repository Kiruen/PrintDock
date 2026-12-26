import { filamentColor, numeric } from '../domain'

export type Demand = { material?: string; color?: string; grams?: number; meters?: number }
export type Plate = {
  number: number; machine?: string; nozzle?: number; minutes?: number
  grams?: number; meters?: number; materials: Demand[]; thumbnail?: Blob
}

export function amount(value: unknown) {
  if (typeof value !== 'number' && (typeof value !== 'string' || !value.trim())) return
  const n = Number(value)
  return n >= 0 && n <= 1e6 ? n : undefined
}

function total(values: Array<number | undefined>) {
  return values.length && values.every(numeric) ? values.reduce((a,b) => a + b, 0) : undefined
}

function minutes(text = '') {
  let seconds = 0
  const units: Record<string,number> = { d:86400, h:3600, m:60, s:1 }
  for (const [,n,unit] of text.slice(0,100).matchAll(/(\d+(?:\.\d+)?)\s*([dhms])/gi)) seconds += +n * units[unit.toLowerCase()]
  return seconds ? Math.ceil(seconds / 60) : undefined
}

// A named .png entry may contain arbitrary bytes. Never embed SVG, HTML or a file URL.
export function preview(bytes: Uint8Array) {
  if (bytes.length < 33 || bytes.length > 1024 * 1024) return
  const header = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  if (header.getUint32(0) !== 0x89504e47 || header.getUint32(4) !== 0x0d0a1a0a ||
      header.getUint32(8) !== 13 || header.getUint32(12) !== 0x49484452) return
  const w = header.getUint32(16), h = header.getUint32(20)
  if (!w || !h || w > 2048 || h > 2048) return
  return new Blob([bytes.slice()], { type:'image/png' })
}

function rawThumbnail(text: string) {
  const start = text.indexOf('; thumbnail begin ')
  const stop = text.indexOf('; thumbnail end', start)
  if (start < 0 || stop <= start) return
  const encoded = text.slice(start,stop).split('\n').slice(1).join('').replace(/[;\s]/g,'')
  try { return preview(Uint8Array.from(atob(encoded), ch => ch.charCodeAt(0))) }
  catch { return }
}

function split(value: unknown): string[] {
  return Array.isArray(value) ? value.slice(0,32).map(v => typeof v === 'string' ? v.trim() : '')
    : typeof value === 'string' ? value.split(/[,;]/,32).map(v => v.trim()) : []
}
const material = (v?: string) => v?.slice(0,48).trim() || undefined
const color = (v?: string) => filamentColor(v?.replace(/^#/,''))

export function parseGcode(text: string, number = 1): Plate {
  const values = new Map<string,string>()
  for (const line of text.split('\n')) {
    if (!line.startsWith(';') || line.length > 4096) continue
    const match = /^;\s*([^=:]{1,72})[:=](.+)$/.exec(line)
    if (match) values.set(match[1].trim().toLowerCase(), match[2].trim())
  }
  const get = (...keys:string[]) => keys.map(key => values.get(key)).find(Boolean)
  const types = split(get('filament_type','filament type'))
  const colors = split(get('filament_colour','filament_color','filament colours'))
  const weights = split(get('filament used [g]','filament_used_g')).map(amount)
  const lengths = split(get('filament used [m]','filament used [mm]')).map(v => {
    const n = amount(v)
    return numeric(n) ? n / (get('filament used [m]') ? 1 : 1000) : undefined
  })
  const materials = Array.from({length:Math.max(types.length,colors.length,weights.length,lengths.length)}, (_, i) => ({
    material:material(types[i]), color:color(colors[i]), grams:weights[i], meters:lengths[i],
  })).filter(m => (!weights.length && !lengths.length) || m.grams || m.meters)
  const time = get('total estimated time','estimated printing time (normal mode)','model printing time')
  return {
    number, materials, machine:get('printer_model','printer_settings_id')?.slice(0,128),
    nozzle:amount(split(get('nozzle_diameter'))[0]), thumbnail:rawThumbnail(text),
    minutes:minutes(time?.split(/total estimated time:/i).at(-1)) ?? minutes(get('estimated printing time')),
    grams:amount(get('total filament weight [g]')) ?? total(weights), meters:total(lengths),
  }
}

export function parseSliceInfo(text: string): Map<number,Plate> {
  if (/<!\s*(?:doctype|entity)/i.test(text) || text.includes('\0')) throw Error('切片元数据包含不支持的声明')
  const xml = new DOMParser().parseFromString(text,'application/xml')
  if (xml.querySelector('parsererror') || xml.doctype) throw Error('切片元数据无效')
  const output = new Map<number, Plate>()
  const plates = xml.querySelectorAll('plate')
  if (plates.length > 36) throw Error('分盘数量超出限制')
  for (const plate of plates) {
    const fields = new Map(Array.from(plate.querySelectorAll('metadata'), entry =>
      [entry.getAttribute('key'),entry.getAttribute('value') ?? '']))
    const number = amount(fields.get('index'))
    if (!number || output.has(number)) continue
    const list = plate.querySelectorAll('filament')
    if (list.length > 32) throw Error('耗材数量超出限制')
    const materials = Array.from(list, f => ({
      material:material(f.getAttribute('type') ?? ''), color:color(f.getAttribute('color') ?? ''),
      grams:amount(f.getAttribute('used_g')), meters:amount(f.getAttribute('used_m')),
    }))
    const seconds = amount(fields.get('prediction'))
    output.set(number,{
      number, minutes:seconds ? Math.ceil(seconds / 60) : undefined,
      grams:amount(fields.get('weight')) ?? total(materials.map(m => m.grams)),
      meters:total(materials.map(m => m.meters)), materials,
      machine:(fields.get('printer_model') || fields.get('printer_model_id'))?.slice(0,128),
      nozzle:amount(split(fields.get('nozzle_diameters') || fields.get('nozzle_diameter'))[0]),
    })
  }
  return output
}
