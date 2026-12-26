import { expect, it } from 'vitest'
import { busy, duration, estimate, fan, filamentColor, percent, round, size, status } from '../src/domain'

it.each([
  ['PREPARE', true], ['RUNNING', true], ['PAUSE', true], ['PAUSED', true],
  ['IDLE', false], ['FINISH', false], ['FAILED', false], ['unexpected', true],
] as const)('%s is busy: %s', (gcode_state, expected) => {
  expect(busy({online:true, gcode_state})).toBe(expected)
  expect(busy({online:false, gcode_state})).toBe(false)
  expect(status({online:false,gcode_state})).toEqual(['离线','muted'])
})
it.each([[1,1],[-1,0],[0,0],[110,100],[42.9,43],[NaN,0]])('bounds percent %d', (raw, display) => {
  expect(percent(raw)).toBe(display)
})
it.each([['15','100%'],['0','0%'],['8','53%'],['bad','–'],[undefined,'–']])('fan speed %s', (raw, display) => {
  expect(fan(raw)).toBe(display)
})
it.each(['ffffff00','ac6BF200','abcdef'])('parses color %s', raw => {
  expect(filamentColor(raw)).toEqual('#' + raw.slice(0,6))
})
it.each(['#ffffff','0','bad-color','aaaaaa;display:none'])('rejects color %s', raw => {
  expect(filamentColor(raw)).toBeUndefined()
})
it('distinguishes missing and zero samples', () => {
  expect(round(undefined)).toBe('–')
  expect(round(null)).toBe('–')
  expect(round(0)).toBe(0)
  expect(round(12.9)).toBe(13)
})
it('humanizes measurements', () => {
  expect(duration(125)).toBe('2 小时 5 分')
  expect(duration(-1)).toBe('–')
  expect(size(null)).toBe('–')
  expect(size(1024)).toBe('1.0 KB')
  expect(size(1024 ** 3)).toBe('1.0 GB')
})
it('uses grams, minutes and watts', () => {
  expect(estimate(250, 80, 120, 500, .6)).toEqual({ material:20, energy:1, electricity:.6, total:20.6 })
})
