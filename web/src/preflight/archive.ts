import { BlobReader, ZipReader, type FileEntry } from '@zip.js/zip.js/lib/zip-core-native.js'
import { parseGcode, parseSliceInfo, preview, type Plate } from './metadata'

const MB = 1024 * 1024
const EXCESS = '切片文件过大或解压量超限'
const path = /^metadata\/(?:slice_info\.config|plate_\d{1,4}\.(?:gcode|png))$/i

// Check both declared sizes and actual streamed output. G-code only needs a prefix;
// never extract toolpaths to disk, expand embedded archives, or load 3D meshes.
async function extract(entry: FileEntry, limit: number, prefix = false) {
  if (!prefix && entry.uncompressedSize > limit) throw Error(EXCESS)
  const output = new Uint8Array(Math.min(entry.uncompressedSize,limit))
  let seen = 0
  const done = new Error('prefix complete')
  const stream = new WritableStream<Uint8Array>({
    write(chunk) {
      if (seen + chunk.length > entry.uncompressedSize) throw Error(EXCESS)
      const left = limit - seen
      output.set(chunk.subarray(0,left),seen)
      seen += chunk.length
      if (seen > limit) throw prefix ? done : Error(EXCESS)
    },
  })
  try {
    await entry.getData(stream, { useWebWorkers:false, checkSignature:true, checkOverlappingEntry:true })
    if (seen !== entry.uncompressedSize) throw Error('文件不完整')
  } catch (e) {
    if (e !== done) throw e
  }
  return output
}

export async function parseFile(file: File, signal?: AbortSignal): Promise<Plate[]> {
  if (!file.size || file.size > 128 * MB) throw Error('文件须在 1 字节至 128 MB 之间')
  if (/\.gcode$/i.test(file.name)) {
    const head = await file.slice(0, MB).text()
    const tail = file.size > MB ? '\n' + await file.slice(-MB).text() : ''
    const info = parseGcode(head + tail)
    if (!info.minutes && !info.grams && !info.meters && !info.machine) throw Error('未找到切片统计，请导出带注释的 G-code')
    return [info]
  }
  if (!/\.3mf$/i.test(file.name)) throw Error('仅支持 .3mf 或 .gcode 文件')
  const zip = new ZipReader(new BlobReader(file))
  try {
    const files = new Map<string,FileEntry>()
    let count = 0, expanded = 0
    for await (const entry of zip.getEntriesGenerator()) {
      signal?.throwIfAborted()
      expanded += entry.uncompressedSize
      if (++count > 1024 || expanded > 512 * MB || entry.filename.length > 512 ||
        entry.uncompressedSize > 256 * MB || entry.uncompressedSize > 256 * Math.max(1,entry.compressedSize)) throw Error(EXCESS)
      const key = entry.filename.toLowerCase()
      if (entry.directory || !path.test(key)) continue
      if (files.has(key) || entry.encrypted || ![0,8].includes(entry.compressionMethod)) throw Error('切片条目重复、加密或不受支持')
      files.set(key,entry)
    }
    const decoder = new TextDecoder()
    const xml = files.get('metadata/slice_info.config')
    const info = xml ? parseSliceInfo(decoder.decode(await extract(xml,MB))) : new Map<number,Plate>()
    const records:Plate[] = []
    let previews = 0
    for (const [key,entry] of files) {
      signal?.throwIfAborted()
      const match = /plate_(\d+)\.gcode$/.exec(key)
      if (!match) continue
      const number = Number(match[1])
      if (!number || records.length >= 36 || records.some(p => p.number === number)) throw Error('分盘编号无效或数量超限')
      const saved = info.get(number)
      const fallback = !saved?.minutes || !saved.grams || !saved.machine || !saved.nozzle || !saved.materials.length
        ? parseGcode(decoder.decode(await extract(entry,MB,true)), number) : undefined
      const png = files.get(key.replace(/\.gcode$/,'.png'))
      let thumbnail = fallback?.thumbnail
      if (png && png.uncompressedSize <= MB && previews < 12 * MB) thumbnail = preview(await extract(png,MB))
      if (thumbnail) previews += thumbnail.size
      records.push({
        number, thumbnail, machine:saved?.machine || fallback?.machine, nozzle:saved?.nozzle || fallback?.nozzle,
        grams:saved?.grams ?? fallback?.grams, minutes:saved?.minutes || fallback?.minutes,
        meters:saved?.meters ?? fallback?.meters,
        materials:saved?.materials.length ? saved.materials : fallback?.materials ?? [],
      })
    }
    if (!records.length) throw Error('未找到已切片的盘，请先在切片软件导出 G-code 3MF')
    return records.sort((a,b) => a.number-b.number)
  } finally { await zip.close() }
}
