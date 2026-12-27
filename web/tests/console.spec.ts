import { test, expect, type Page } from '@playwright/test'
import { existsSync } from 'node:fs'
import { ZipWriter, TextReader, Uint8ArrayReader, Uint8ArrayWriter } from '@zip.js/zip.js'

const p1s = {
  id:'p1s', model:'P1S', name:'Bambu Lab P1S', online:true, firmware:'00.00.01.00',
  hardware:{sd_present:true, homed_y:true}, modules:{esp32:'01.02.10.11'},
  gcode_state:'RUNNING', light:'on', can_control:false, mc_percent:42, layer_num:86, total_layer_num:205,
  mc_remaining_time:78, print_type:'cloud', subtask_name:'桌面模块化收纳盒_B03.3mf', nozzle_diameter:'0.4',
  nozzle_temper:239, nozzle_target_temper:240, bed_temper:71, bed_target_temper:72, wifi_signal:'-46dBm',
  cooling_fan_speed:'9', age_s:1, ams:{tray_now:'1', ams:[{id:'0',humidity:'4',tray:['9CA3AB','191D21','199E74','F4F4F4'].map((tray_color,i) =>
    ({id:String(i),tray_type:'PETG',tray_color,remain:-1}))}]},
}

async function mock(page: Page, {role = 'admin', loggedIn = true, offline = false, denied = false, job = false} = {}) {
  let authenticated = loggedIn
  const device = {...p1s, ...(job ? {job_ref:'a'.repeat(32),print_error:0,hms:[]} : {})}
  const a1 = {...p1s, id:'a1', model:'A1', name:'Bambu Lab A1', gcode_state:'FINISH', mc_percent:100,
    layer_num:396,total_layer_num:396,light:'off',can_control:true,ams:{},mc_remaining_time:0,subtask_name:'灯座支架 V2.3mf',
    nozzle_temper:25,nozzle_target_temper:0,bed_temper:24,bed_target_temper:0,cooling_fan_speed:'0'}
  const rules = [{id:'done', category:'任务', name:'打印完成', description:'打印完成后记入事件', enabled:true,threshold:null},
    {id:'hot',category:'温度',name:'高温告警',description:'温度超限',enabled:false,threshold:254,min:200,max:300,unit:'°C'}]
  const errors: string[] = []
  page.on('pageerror', e => errors.push(e.message))
  const calls: string[] = []
  await page.route('**/api/**', async route => {
    const req = route.request()
    const {pathname,searchParams} = new URL(req.url())
    const path = pathname.slice(5)
    calls.push(req.method() + ' ' + path)
    if (path === 'session') {
      if (req.method() === 'POST') authenticated = req.postDataJSON().token === 'test-key'
      if (req.method() === 'DELETE') authenticated = false
      if (!authenticated && req.method() === 'POST') return route.fulfill({status:401,json:{detail:'密钥有误'}})
      return route.fulfill({json:{authenticated, role}})
    }
    if (path === 'printers') return route.fulfill({json:[{...device,online:!offline}, a1]})
    if (path === 'printers/p1s/job') {
      const action = device.gcode_state === 'RUNNING' ? 'pause' : 'resume'
      expect(req.postDataJSON()).toEqual({action,job_ref:device.job_ref})
      device.gcode_state = action === 'pause' ? 'PAUSE' : 'RUNNING'
      return route.fulfill({json:device})
    }
    if (path === 'events') return route.fulfill({json:['任务已完成，耗时 2 小时 18 分','热床已达到目标温度','开始打印桌面模块化收纳盒','设备已连接'].map((message,i) =>
      ({id:9-i, ts:1700005000-i*300, printer_id:i===0?'a1':'p1s', kind:'status', level:i===1?'warning':'info', message}))})
    if (path === 'printers/a1/light') {
      if (denied) return route.fulfill({status:409,json:{detail:'设备状态已变化'}})
      a1.light = req.postDataJSON().on ? 'on' : 'off'
      return route.fulfill({json:a1})
    }
    if (path.endsWith('/image') || path.endsWith('/camera')) {
      const model = path.split('/')[1].toUpperCase()
      const local = 'C:/Program Files/Bambu Studio/resources/profiles/BBL/Bambu Lab ' + model + '_cover.png'
      return route.fulfill({path:existsSync(local) ? local : 'public/mark.svg'})
    }
    if (path.endsWith('/files')) return route.fulfill({json:searchParams.get('folder') === '/' ?
      [{name:'cache',directory:true,size:null}] : [{name:'fixture.3mf',directory:false,size:8000}]})
    if (path.endsWith('/stats')) return route.fulfill({json:{samples:300,online_minutes:630,printing_minutes:130,completed:2,utilization_pct:20.6}})
    if (path.endsWith('/history')) return route.fulfill({json:Array.from({length:50},(_,i) =>
      ({ts:1700000000 + i*100, online:true, nozzle_temper:Math.min(i*15,238)+Math.sin(i)*3,bed_temper:Math.min(i*9,72)}))})
    if (path === 'rules') return route.fulfill({json:rules})
    if (path.startsWith('rules/')) {
      const rule = rules.find(r => r.id === path.split('/')[1])!
      Object.assign(rule, req.postDataJSON())
      return route.fulfill({json:rule})
    }
    if (path.startsWith('bridge/')) return route.fulfill({json:{message:'归档成功'}})
    errors.push('Unexpected API: ' + path)
    return route.abort()
  })
  return {calls,errors}
}

test('pause and resume require separate confirmations for the current job',async ({page})=>{
  const {calls}=await mock(page,{job:true})
  await page.goto('/')
  for (const label of ['暂停','继续']) {
    await page.getByRole('button',{name:label,exact:true}).click()
    await page.getByRole('button',{name:'确认'+label}).click()
  }
  await expect(page.getByRole('button',{name:'暂停',exact:true})).toBeVisible()
  expect(calls.filter(c=>c==='POST printers/p1s/job')).toHaveLength(2)
})

for (const width of [320, 390, 768, 1024, 1440]) {
  test('responsive ' + width, async ({page}) => {
    await page.setViewportSize({width, height:900})
    const {calls,errors} = await mock(page)
    await page.goto('/')
    await expect(page.getByRole('article')).toHaveCount(2)
    await expect(page.getByRole('button',{name:'灯已开'})).toBeDisabled()
    await expect(page.getByText('A2 · 使用中')).toBeVisible()
    await page.screenshot({path:'test-results/home-' + width + '.png',fullPage:true})
    expect(calls.some(c => c.includes('/camera') || c.includes('/files') || c.startsWith('POST'))).toBe(false)
    for (const hash of ['home','printer/p1s/detail','stats','rules','events','tools','printer/a1/files']) {
      await page.goto('/#' + hash)
      await page.waitForFunction(() => !document.querySelector('.spin'))
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
      expect(overflow,hash).toBe(0)
    }
    expect(errors).toEqual([])
  })
}
test('sign in, bad token, logout and clear sensitive page', async ({page}) => {
  await mock(page,{loggedIn:false})
  await page.goto('/')
  await page.getByLabel('访问密钥').fill('wrong')
  await page.getByRole('button',{name:'登录'}).click()
  await expect(page.getByRole('alert')).toContainText('密钥有误')
  await page.getByLabel('访问密钥').fill('test-key')
  await page.getByRole('button',{name:'登录'}).click()
  await page.getByLabel('终端设置').click()
  await page.getByText('退出登录').click()
  await expect(page.getByLabel('访问密钥')).toBeVisible()
  await expect(page.getByRole('article')).toHaveCount(0)
})
test('token fragment is consumed exactly once', async ({page}) => {
  const {calls} = await mock(page,{loggedIn:false})
  await page.goto('/#token=test-key')
  await expect(page.getByRole('article')).toHaveCount(2)
  expect(new URL(page.url()).hash).toBe('')
  await page.reload()
  await expect(page.getByRole('article')).toHaveCount(2)
  expect(calls.filter(c => c === 'POST session')).toHaveLength(1)
})
test('admin light checks result both ways', async ({page}) => {
  const {calls} = await mock(page)
  await page.goto('/')
  const light = page.getByRole('article',{name:'Bambu Lab A1'}).locator('.light')
  await light.click()
  await expect(light).toHaveText('灯已开')
  await light.click()
  await expect(light).toHaveText('灯已关')
  expect(calls.filter(c => c.startsWith('POST'))).toEqual(['POST printers/a1/light','POST printers/a1/light'])
})
test('rejected control and offline telemetry', async ({page}) => {
  await mock(page,{offline:true,denied:true})
  await page.goto('/')
  await expect(page.getByText('离线',{exact:true})).toBeVisible()
  await page.getByText('灯已关').click()
  await expect(page.getByRole('alert')).toContainText('设备状态已变化')
  await page.keyboard.press('Escape')
  await expect(page.getByText('灯已关')).toHaveAttribute('aria-pressed','false')
})
test('viewer cannot issue writes', async ({page}) => {
  const {calls} = await mock(page,{role:'viewer'})
  await page.goto('/')
  await expect(page.getByText('灯已关')).toBeDisabled()
  await page.getByText('自动化').click()
  await expect(page.getByRole('switch').first()).toBeDisabled()
  await page.goto('/#printer/p1s/detail')
  await expect(page.getByText('硬件状态')).toBeVisible()
  await expect(page.getByText('归档到桌面')).toHaveCount(0)
  expect(calls.every(c => c.startsWith('GET'))).toBeTruthy()
})
test('alarm changes and threshold validation', async ({page}) => {
  await mock(page)
  await page.goto('/#rules')
  const threshold = page.getByLabel('高温告警阈值')
  await threshold.fill('180')
  expect(await threshold.evaluate(input => (input as HTMLInputElement).validity.rangeUnderflow)).toBeTruthy()
  await threshold.fill('260')
  await page.getByLabel('保存阈值').click()
  await expect(page.getByLabel('保存阈值')).toHaveCount(0)
  await expect(threshold).toHaveValue('260')
  const toggle = page.getByRole('switch',{name:'高温告警'})
  await toggle.click()
  await expect(toggle).toBeChecked()
})
test('one second camera mode keeps polling after empty frames', async ({page})=>{
 await mock(page)
 let count=0
 await page.route('**/camera?live=1*',async route=>{
   count++
   await route.fulfill({status:204})
 })
 await page.goto('/#printer/p1s/camera')
 await page.getByRole('button',{name:'1 秒',exact:true}).click()
 await expect.poll(()=>count).toBeGreaterThanOrEqual(3)
 await expect(page.getByText('相机帧不可用')).toHaveCount(0)
})

test('camera opt in and route cleanup', async ({page}) => {
  const {calls} = await mock(page)
  await page.goto('/#printer/p1s/camera')
  await expect(page.getByLabel('下载快照')).toBeVisible()
  await page.getByRole('button',{name:'3 秒'}).click()
  await expect.poll(() => calls.filter(c => c.endsWith('/camera')).length).toBe(2)
  await page.getByLabel('返回总览').click()
  await expect(page.getByRole('article')).toHaveCount(2)
  await page.waitForTimeout(3200)
  expect(calls.filter(c => c.endsWith('/camera'))).toHaveLength(2)
})
test('search, file browser, summaries and stats', async ({page}) => {
  const {errors} = await mock(page)
  await page.goto('/')
  await page.getByLabel('快速前往').click()
  await page.getByPlaceholder('搜索设备或页面').fill('A1 · 文件')
  await page.keyboard.press('Enter')
  await page.getByText('cache',{exact:true}).click()
  await expect(page.getByText('fixture.3mf')).toBeVisible()
  await page.getByLabel('上级文件夹').click()
  await expect(page.getByText('cache',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'概况'}).click()
  await page.getByText('硬件标志').click()
  await expect(page.getByText('已插入存储卡')).toBeVisible()
  await page.getByText('模块固件').click()
  await expect(page.getByText('01.02.10.11')).toBeVisible()
  await page.getByText('归档到桌面').click()
  await expect(page.getByText(/浏览器上下文/)).toBeVisible()
  await page.getByRole('button',{name:'确认归档'}).click()
  await expect(page.getByText('归档成功')).toBeVisible()
  await page.getByRole('button',{name:'统计'}).click()
  await expect(page.getByText('21%')).toBeVisible()
  await expect(page.getByLabel('温度趋势')).toBeVisible()
  expect(errors).toEqual([])
})

test('local 3MF preflight updates costs per plate, validates thumbnails and never uploads', async ({page}) => {
  const {errors,calls} = await mock(page)
  await page.route('http://127.0.0.1:46721/',async route => {
    const response = await route.fetch()
    await route.fulfill({response,headers:{...response.headers(),
      'Content-Security-Policy':"default-src 'self'; script-src 'self'; worker-src 'none'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'",
    }})
  })
  page.on('worker',() => errors.push('Unexpected worker'))
  const zip = new ZipWriter(new Uint8ArrayWriter(),{useWebWorkers:false})
  const plate = (id:number) => '<plate><metadata key="index" value="'+id+'"/><metadata key="prediction" value="'+id*3600+
    '"/><metadata key="printer_model_id" value="C12"/><metadata key="nozzle_diameters" value="0.4"/><filament type="PETG" color="#191D21" used_g="'+id*35+'" used_m="10.5"/></plate>'
  await zip.add('Metadata/slice_info.config',new TextReader('<config>'+plate(1)+plate(2)+'</config>'))
  await zip.add('Metadata/plate_1.gcode',new TextReader('G0 X10'))
  await zip.add('Metadata/plate_2.gcode',new TextReader('G0 X20'))
  const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIW2P4//8/AwAI/AL+KDv9/QAAAABJRU5ErkJggg==','base64')
  await zip.add('Metadata/plate_1.png',new Uint8ArrayReader(png))
  await zip.add('Metadata/plate_2.png',new TextReader('<svg xmlns="http://www.w3.org/2000/svg"/>'))
  await page.setViewportSize({width:320,height:780})
  await page.goto('/#tools')
  await expect(page).toHaveTitle(/PrintDock/)
  await expect(page.locator('.brand')).toHaveText('PrintDock')
  await page.getByLabel('本地切片').setInputFiles({name:'job.gcode.3mf',mimeType:'application/octet-stream',buffer:Buffer.from(await zip.close())})
  await expect(page.getByText('已代入成本估算')).toBeVisible()
  await expect(page.getByText('A2 · 余量未知')).toBeVisible()
  await expect(page.getByAltText('切片预览')).toBeVisible()
  await expect(page.getByLabel('耗材用量 (g)')).toHaveValue('35')
  await page.getByLabel('选择打印盘').selectOption('1')
  await expect(page.getByAltText('切片预览')).toHaveCount(0)
  await expect(page.getByLabel('耗材用量 (g)')).toHaveValue('70')
  await expect(page.getByLabel('打印时长 (分钟)')).toHaveValue('120')
  await page.getByLabel('预检设备').selectOption('a1')
  await expect(page.getByText(/机型不一致/)).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0)
  expect(calls.every(c => c.startsWith('GET'))).toBeTruthy()
  expect(errors).toEqual([])
})

test('idle controls require an explicit preview and onsite confirmation',async({page})=>{
 await mock(page)
 await page.setViewportSize({width:320,height:820})
 let sent=0
 await page.route('**/api/printers/a1/controls**',route=>{
   const path=route.request().url()
   if(path.endsWith('/execute'))sent++
   return route.fulfill({json:path.endsWith('/execute')?{message:'状态回读已确认',trace:'demo',elapsed_ms:10}:
     path.endsWith('/preview')?{label:'热床温度',group:'温控',ticket:'one'}:
     [{id:'bed',group:'温控',label:'热床温度',limits:[30,90],unit:'°C'},{id:'center',label:'回到中心',group:'定位',limits:[]}]})
 })
 await page.goto('/#printer/a1/control')
 await expect(page.getByText('回到中心')).toBeDisabled()
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(320)
 await page.getByRole('button',{name:'设置热床温度'}).click()
 await page.getByText('确认执行').click()
 expect(sent).toBe(0)
 await page.locator('dialog input[required]').check()
 await page.getByText('确认执行').click()
 await expect(page.getByText(/状态回读已确认/)).toBeVisible()
 expect(sent).toBe(1)
})

test('LAN cloud link preserves the selected printer without requesting credentials',async({page})=>{
 await mock(page)
 await page.goto('/#cloud/a1')
 await expect(page.getByRole('link',{name:'前往 HTTPS 授权'})).toHaveAttribute('href','/api/cloud/secure?printer=a1')
 await expect(page.getByPlaceholder('验证码')).toHaveCount(0)
})
test('viewer can discover cloud login without seeing credentials',async({page})=>{
 await mock(page,{role:'viewer'})
 await page.goto('/#cloud')
 await expect(page.getByText(/当前仅可查看/)).toBeVisible()
})
test('asset facets, search, saved views and mobile detail',async({page})=>{
 await mock(page)
 await page.setViewportSize({width:375,height:790})
 const assets=['p1s','a1'].map((origin,id)=>({origin,name:'asset'+id+'.3mf',id:String(id),size:1024,ts:1,kind:'slice',matches:[],parts:[],labels:[],part_count:0,info:{material:'PETG'}}))
 await page.route('**/api/library/**',route=>{
   const url=route.request().url()
   if(url.includes('/preview'))return route.fulfill({status:404})
   return route.fulfill({json:url.includes('/search')?{assets,jobs:[],sync:{}}:assets[1]})
 })
 await page.goto('/#library')
 await page.getByRole('button',{name:'打印机',exact:true}).click()
 await page.getByRole('checkbox',{name:/A1/}).check()
 await page.getByRole('button',{name:'查看 1 项'}).click()
 await expect(page.locator('.cat-title')).toHaveCount(1)
 await page.getByText('保存筛选').click()
 await page.getByText('全部清除').click()
 await expect(page.locator('.cat-title')).toHaveCount(2)
 await page.getByRole('button',{name:'最近搜索与已存筛选'}).click()
 await page.locator('.catalog-pop').getByText('A1',{exact:true}).click()
 await page.getByRole('button',{name:'列表视图'}).click()
 await page.locator('.cat-title').click()
 await expect(page.getByRole('dialog')).toBeVisible()
 await expect(page.locator('dialog')).toContainText('PETG')
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(375)
})

test('mobile grid preset and guarded print confirmation',async({page})=>{
 await mock(page)
 await page.setViewportSize({width:360,height:780})
 const asset={id:'demo',name:'sample',part_count:1,kind:'model',parts:[{id:'0',name:'example'}],matches:[],labels:[]}
 let started=0
 await page.route('**/api/library/**',route=>{
 const url=route.request().url()
 if(url.endsWith('/start')) started++
 return route.fulfill({json:url.includes('/search')?{assets:[asset],jobs:[],sync:{}}:url.endsWith('/plates')?{asset:'new',name:'new',download:'/file'}:url.endsWith('/preflight')?{ticket:'ticket',recipe:{copies:2,material:'PLA'}}:url.endsWith('/start')?{task:'test'}:asset})
 })
 await page.goto('/#library')
 for(const name of ['资产操作','一盘两件'])await page.getByRole('button',{name}).click()
 await expect(page.locator('.plate-grid span')).toHaveCount(2)
 await page.getByText('生成单盘切片').click()
 await page.getByText('发起打印 · 预检').click()
 await page.getByText('确认开始打印').click()
 expect(started).toBe(0)
 for(const box of await page.locator('input[required]').all())await box.check()
 await page.getByText('确认开始打印').click()
 await expect(page.getByText(/已进入任务/)).toBeVisible()
 expect(started).toBe(1)
})
