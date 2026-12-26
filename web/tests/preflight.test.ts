import { expect, it } from 'vitest'
import { BlobWriter, TextReader, ZipWriter } from '@zip.js/zip.js'
import { inspect } from '../src/preflight/inspect'
import { amount, parseGcode, preview, type Plate } from '../src/preflight/metadata'
import { parseFile } from '../src/preflight/archive'
import type { Printer } from '../src/domain'

const gcode = [
  '; model printing time: 1h 3m 2s; total estimated time: 1h 9m 52s',
  '; printer_model = Bambu Lab P1S', '; nozzle_diameter = 0.4',
  '; filament used [mm] = 2300.00, 1800', '; filament used [g] = 12.1, 6.5',
  '; filament_type = PETG;PLA', '; filament_colour = #ABCDEF;#FFBBAA',
].join('\n')
it('extracts Bambu G-code duration, machine, nozzle, total and individual material values', () => {
  const data = parseGcode(gcode)
  expect(data).toMatchObject({ minutes:70, machine:'Bambu Lab P1S', nozzle:0.4, grams:18.6, meters:4.1 })
  expect(data.materials).toEqual([
    {material:'PETG',color:'#ABCDEF',grams:12.1,meters:2.3},
    {material:'PLA',color:'#FFBBAA',grams:6.5,meters:1.8},
  ])
})
it('uses one-based plate ids and prioritizes total weight', () => {
  const data = parseGcode(gcode + '\n; total filament weight [g] : 21.2',3)
  expect(data.number).toBe(3)
  expect(data.grams).toBe(21.2)
})
it('recognizes multiple days and incomplete quantities', () => {
  const data = parseGcode('; estimated printing time (normal mode) = 2d 20m 2s\n; filament used [g] = 3, nan')
  expect(data.minutes).toBe(2901)
  expect(data.grams).toBeUndefined()
})
it.each(['', ' ', null, 'Infinity', -1, NaN, 1e10])('rejects invalid amount %s', invalid => {
  expect(amount(invalid)).toBeUndefined()
})
it('rejects inline SVG and HTML thumbnails', () => {
  for (const data of ['<svg xmlns="http://www.w3.org/2000/svg"/>','<html><body>Sample content</body></html>']) {
    expect(preview(new TextEncoder().encode(data))).toBeUndefined()
  }
})
const plate:Plate = {number:1, materials:[{material:'PETG',color:'#010101',grams:200}], machine:'C12',nozzle:0.4}
const printer:Printer = {
  id:'p1s', name:'P1S', model:'P1S', online:true, can_control:true, light:null, firmware:null,age_s:1,
  gcode_state:'IDLE', nozzle_diameter:'0.4', ams:{ams:[{id:'0',tray:[
    {id:'0',tray_type:'PETG',tray_color:'010101FF',remain:10,tray_weight:'1000'},
    {id:'1',tray_type:'PETG',tray_color:'133713FF',remain:-1},
  ]}]},
}
it('reports shortages with known reel weight', () => {
  const result = inspect(plate,printer)
  expect(result.checks).toEqual([])
  expect(result.rows[0]).toMatchObject({slot:'A1',issue:'',supply:'预计短缺 100 g'})
})
it('never double-books a spool and reserves exact matches before substitutions', () => {
  const result = inspect({...plate,materials:[{material:'PETG',color:'#ff2222'},...plate.materials,...plate.materials]},printer)
  expect(result.rows[0]).toMatchObject({slot:'A2',issue:'颜色不同',supply:'余量未知'})
  expect(result.rows[1].slot).toBe('A1')
  expect(result.rows[2].issue).toBe('缺少匹配耗材')
})
it('offline readings never reserve a tray', () => {
  expect(inspect(plate,{...printer,online:false}).rows[0].slot).toBe('')
})
it('checks model, nozzle, job, SD, tangle, and trouble codes independently', () => {
  const result = inspect({...plate,nozzle:0.6,machine:'N2S'}, {...printer,gcode_state:'RUNNING',hms:[{}],hardware:{sd_abnormal:true,filament_tangled:true}})
  expect(result.checks).toHaveLength(6)
})
it('rejects empty, unsliced and oversized files', async () => {
  await expect(parseFile(new File([],'test.gcode'))).rejects.toThrow('128 MB')
  await expect(parseFile(new File(['G1 X100 Y100'],'test.gcode'))).rejects.toThrow('未找到切片统计')
  await expect(parseFile({size:129*1024*1024} as File)).rejects.toThrow('128 MB')
})
it('does not extract zip entries with an excessive expansion ratio', async () => {
  const archive = new ZipWriter(new BlobWriter())
  await archive.add('Metadata/plate_1.gcode',new TextReader('0'.repeat(200000)),{useWebWorkers:false})
  await expect(parseFile(new File([await archive.close()],'test.gcode.3mf'))).rejects.toThrow('超限')
})
it('streams only the prefix for large fallback toolpaths', async () => {
  const archive = new ZipWriter(new BlobWriter())
  await archive.add('Metadata/plate_1.gcode',new TextReader(gcode+'\n'+'G0 X1\n'.repeat(200000)),{level:0,useWebWorkers:false})
  const [result] = await parseFile(new File([await archive.close()],'test.gcode.3mf'))
  expect(result.minutes).toBe(70)
})
