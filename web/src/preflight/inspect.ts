import { busy, filamentColor, numeric, type Printer } from '../domain'
import type { Plate } from './metadata'

export function inspect(plate: Plate, p: Printer) {
  const checks: string[] = []
  if (!p.online) checks.push('设备离线，无法确认耗材和硬件')
  else {
    if (busy(p)) checks.push('设备正在工作')
    if (p.print_error || p.hms?.length) checks.push('存在设备告警，请核实')
    if (p.hardware?.sd_abnormal) checks.push('存储卡异常')
    if (p.hardware?.filament_tangled) checks.push('设备报告缠料')
  }
  const model = plate.machine?.toUpperCase().replace(/^BAMBU LAB\s+/,'').trim()
  const target = model === 'N2S' ? 'A1' : model === 'C12' ? 'P1S' : model?.split(/\s+\d+\.\d+\s*MM/)[0]
  if (!target) checks.push('未标明目标机型')
  else if (target !== p.model.toUpperCase()) checks.push('机型不一致，请核对切片配置')
  if (!plate.nozzle || !Number(p.nozzle_diameter)) checks.push('未确认喷嘴直径')
  else if (plate.nozzle !== Number(p.nozzle_diameter)) checks.push('喷嘴直径不一致')
  if (!plate.materials.length) checks.push('缺少材料明细')
  const racks = p.online ? (p.ams?.ams ?? []).flatMap(unit =>
    (unit.tray ?? []).map(t => ({slot:String.fromCharCode(65 + Number(unit.id)) + (Number(t.id)+1), tray:t}))) : []
  // Reserve exact matches before suggesting same-type replacements. Never assign
  // one physical spool twice, and never infer grams from an unknown percentage.
  const remaining = racks.slice()
  const rows = plate.materials.map(m => ({...m, slot:'', issue:'', supply:''}))
  for (const exact of [true,false]) {
    for (const row of rows) {
      if (row.slot || !row.material) continue
      const index = remaining.findIndex(({tray}) =>
        tray.tray_type?.toLowerCase() === row.material?.toLowerCase() &&
        (!exact || row.color && filamentColor(tray.tray_color)?.toLowerCase() === row.color.toLowerCase()))
      if (index < 0) continue
      const [{slot,tray}] = remaining.splice(index,1)
      row.slot = slot
      if (!exact) row.issue = !row.color || !filamentColor(tray.tray_color) ? '颜色未确认' : '颜色不同'
      const weight = Number(tray.tray_weight)
      if (!numeric(tray.remain) || tray.remain < 0 || tray.remain > 100) row.supply = '余量未知'
      else if (tray.remain === 0) row.supply = '余量不足'
      else if (weight > 0 && weight <= 10000 && numeric(row.grams)) {
        const grams = weight * tray.remain / 100
        row.supply = grams < row.grams ? '预计短缺 ' + Math.ceil(row.grams - grams) + ' g' : '预计余量 ' + Math.floor(grams) + ' g'
      } else row.supply = '剩余 ' + tray.remain + '%，请称重'
    }
  }
  for (const row of rows) if (!row.slot) row.issue = !racks.length ? '无可核实料槽' : !row.material ? '材料未知' : '缺少匹配耗材'
  return {checks,rows}
}
