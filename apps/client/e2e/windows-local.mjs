// Exercise the installed NSIS package, its real child process and its job lifetime.
import {checkTunPath} from "./windows-tun.mjs"
import { startShadowsocks, checkDatagrams } from './windows-datagrams.mjs'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'
import { chromium } from 'playwright'
import { expect } from '@playwright/test'
import { spawn, execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { randomBytes } from 'node:crypto'
import { createServer, connect } from 'node:net'
import { networkInterfaces } from 'node:os'
import { setTimeout as delay } from 'node:timers/promises'
const run=promisify(execFile)
const host=Object.values(networkInterfaces()).flat().find(n=>n.family==='IPv4' && !n.internal &&
  /^(?:10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.)/.test(n.address))?.address
if(!host) throw Error('Runner has no private interface for the fixture')
const token=randomBytes(24).toString('hex')
let visits=0
const provider=createServer(s=>{
  let buf='',accepted=false
  s.on('error',()=>{})
  s.setTimeout(5000,()=>s.destroy())
  s.on('data',c=>{
    buf+=c.toString('ascii')
    if(buf.length>8192){s.destroy();return}
    if(!accepted && buf.includes('\r\n\r\n')){
      if(!buf.startsWith('CONNECT 192.0.2.90:18081 HTTP/1.1\r\n')){s.destroy();return}
      accepted=true;buf=buf.slice(buf.indexOf('\r\n\r\n')+4);s.write('HTTP/1.1 200 OK\r\n\r\n')
    }
    if(accepted && buf.includes(token)){
      visits++
      s.end('HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: '+token.length+'\r\n\r\n'+token)
    }
  })
})
await new Promise(resolve=>provider.listen(0,host,resolve))
const coreCrash=process.argv[3]==="core-crash"
const crashTun=process.argv[3]==='tun-crash'
const tun=crashTun || process.argv[3]==='tun-ui'
if(tun)process.env.PLOOM_TEST_ROUTE='1'
const routeCount=async()=>Number((await run('powershell.exe',['-NoProfile','-Command',
  "@(Get-NetRoute -DestinationPrefix '192.0.2.90/32' -ErrorAction SilentlyContinue).Count; exit 0"])).stdout.trim())
if(tun)expect(await routeCount()).toBe(0)
const system=coreCrash || process.argv[3]==="system"
const systemSettings=async()=>JSON.parse((await run("powershell.exe",["-NoProfile","-Command",
  "$v=Get-ItemProperty 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings'; ConvertTo-Json -Compress -InputObject @($v.ProxyEnable,$v.ProxyServer)"
])).stdout)
const baseline=system?await systemSettings():null
const exe=process.argv[2]
const datagrams=process.argv[3]==='datagrams'?await startShadowsocks(join(dirname(exe),'engine','sing-box.exe'),host):null
let reality, fixture
if(process.argv[3]==='reality'){
  const script=fileURLToPath(new URL('../../../scripts/engine-lab/reality-provider.py',import.meta.url))
  reality=spawn('python',[script,join(dirname(exe),'engine','sing-box.exe'),host],{stdio:['pipe','pipe','inherit']})
  const lines=createInterface({input:reality.stdout})
  const first=await lines[Symbol.asyncIterator]().next()
  if(first.done)throw Error('REALITY provider did not start')
  fixture=JSON.parse(first.value)
  lines.close()
}
const app=spawn(exe,[],{env:{...process.env,WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS:'--remote-debugging-port=19222 --remote-debugging-address=127.0.0.1'}})
let browser
try {
  for(let i=0;i<60&&!browser;i++){
    if(app.exitCode!==null)throw Error('Installed application exited')
    try{browser=await chromium.connectOverCDP('http://127.0.0.1:19222',{timeout:1000})}catch{await delay(500)}
  }
  if(!browser)throw Error('Missing WebView2')
  const ctx=browser.contexts()[0],page=ctx.pages()[0]??await ctx.waitForEvent('page')
  page.setDefaultTimeout(20000)
  if(process.argv[3]==='tray'){
    await page.getByRole('button',{name:'Settings',exact:true}).click()
    await page.getByLabel('Minimize to tray on close',{exact:true}).selectOption('On')
  }
  await page.getByRole('button',{name:'Subscriptions',exact:true}).click()
  await page.getByLabel('Configurations',{exact:true}).fill(fixture?.uri ?? datagrams?.uri ?? 'http://'+host+':'+provider.address().port+'#fixture')
  await page.getByRole('button',{name:'Preview',exact:true}).click()
  await page.getByRole('button',{name:'Import (1)',exact:true}).click()
  await page.getByRole('button',{name:'Servers',exact:true}).click()
  await page.getByRole('button',{name:'Select',exact:true}).click()
  await expect(page.getByRole('button',{name:'Select',exact:true})).toHaveAttribute('aria-pressed','true')
  await page.getByRole('button',{name:'Home',exact:true}).click()
  await expect(page.getByText(fixture?/fixture · vless/i:datagrams?/fixture · (ss|shadowsocks)/i:/fixture · http/i)).toBeVisible()
  if(tun)await page.getByRole('combobox',{name:'Windows mode'}).selectOption('tun')
  if(system)await page.getByRole('combobox',{name:'Windows mode'}).selectOption('system')
  const connectSelected=async()=>{
  await page.getByRole('button',{name:'Connect',exact:true}).click()
  const confirm=page.getByRole('button',{name:'Confirm',exact:true})
  if(tun){
    await expect(page.getByText(/Ploom downloads Wintun/)).toBeVisible()
    await confirm.click()
  }
  try {await expect(confirm).toBeVisible({timeout:10000})} catch(error){
    console.error('Synthetic profile, native state:',await page.evaluate(async()=>{
      try {return await window.__TAURI_INTERNALS__.invoke('proxy_state')}catch(e){return String(e)}
    }),'UI:',await page.locator('main').innerText());throw error
  }
  await confirm.click()
  }
  await connectSelected()
  if(tun){
    try {
      await expect.poll(routeCount,{timeout:90000,intervals:[1500]}).toBe(1)
    } catch (err) {
      const state=await page.evaluate(async()=> (await window.__TAURI_INTERNALS__.invoke('proxy_state')).state)
      const conflict=await page.getByText('PloomVPN interface already in use.').count()
      console.error('TUN fixture readiness', {state,conflict})
      throw err
    }
    await expect(page.getByRole("heading",{name:/TUN open/})).toBeVisible()
    const {stdout}=await run("curl.exe",["--silent","--fail","--noproxy","*","--max-time","10","http://192.0.2.90:18081/"+token])
    expect(stdout).toBe(token)
    expect(visits).toBe(1)
    if(crashTun)app.kill()
    else await page.getByRole("button",{name:"Disconnect",exact:true}).click()
    await expect.poll(routeCount,{timeout:15000}).toBe(0)
    if(!crashTun)await expect(page.getByRole("heading",{name:"Disconnected"})).toBeVisible()
    if(!crashTun) {
      await page.evaluate(()=>Promise.all([1,2].map(()=>window.__TAURI_INTERNALS__.invoke("tunnel_stop"))))
      expect(await routeCount()).toBe(0)
      await connectSelected()
      await expect.poll(routeCount,{timeout:90000,intervals:[1500]}).toBe(1)
      const again=await run("curl.exe",["--silent","--fail","--noproxy","*","--max-time","10","http://192.0.2.90:18081/"+token])
      expect(again.stdout).toBe(token)
      expect(visits).toBe(2)
      await page.getByRole("button",{name:"Disconnect",exact:true}).click()
      await expect.poll(routeCount,{timeout:15000}).toBe(0)
      await expect(page.getByRole("heading",{name:"Disconnected"})).toBeVisible()
    }
    console.log("TUN provider challenge and route cleanup verified:",process.argv[3])
  }else{
  const heading=page.getByRole('heading',{name:system?/System proxy.*127\.0\.0\.1/:/Local proxy.*127\.0\.0\.1/})
  await expect(heading).toBeVisible()
  const port=Number((await heading.innerText()).split(':').at(-1))
  if(process.argv[3]==='tray'){
    const script=fileURLToPath(new URL('../../../scripts/windows/Test-TrayClose.ps1',import.meta.url))
    await run('powershell.exe',['-NoProfile','-File',script,'-ProcessId',String(app.pid)],{timeout:20000})
  }
  if(process.argv[3]==='tun-path'){
    await checkTunPath(join(dirname(exe),'engine','sing-box.exe'),port,token)
    expect(visits).toBe(1)
  }else if(datagrams){
    await checkDatagrams(port)
  } else if(fixture){
    const reply=await run('curl.exe',['--silent','--fail','--socks5','127.0.0.1:'+port,
      '--noproxy','','--max-time','10','http://127.0.0.1:'+fixture.port+'/'+fixture.token])
    expect(reply.stdout).toBe(fixture.token)
  } else {
  const {stdout}=await run('curl.exe',['--silent','--show-error','--fail','--socks5','127.0.0.1:'+port,
    '--noproxy','','--max-time','8','http://192.0.2.90:18081/'+token])
  expect(stdout).toBe(token);expect(visits).toBe(1)
  }
  if(system){
    expect(await systemSettings()).toEqual([1,'127.0.0.1:'+port])
    const cmd="$r=(New-Object Net.WebClient).DownloadString('http://192.0.2.90:18081/"+token+"'); Write-Output $r"
    expect((await run('powershell.exe',['-NoProfile','-Command',cmd],{timeout:15000})).stdout.trim()).toBe(token)
    expect(visits).toBe(2)
  }
  const cdp=coreCrash ? await ctx.newCDPSession(page) : null
  if(coreCrash){
    await cdp.send('Page.setWebLifecycleState',{state:'frozen'})
    const stopCore=`$cores=@(Get-CimInstance Win32_Process -Filter "Name='sing-box.exe' AND ParentProcessId=${app.pid}"); if ($cores.Count -ne 1) { throw 'Expected exactly one Ploom core' }; Stop-Process -Id $cores[0].ProcessId -Force -ErrorAction Stop`
    await run('powershell.exe',['-NoProfile','-Command',stopCore])
    expect(app.exitCode).toBeNull()
  }else app.kill()
  await expect.poll(()=>new Promise(resolve=>{
    const s=connect(port,'127.0.0.1',()=>{s.destroy();resolve(true)})
    s.on('error',()=>resolve(false))
  })).toBe(false)
  if(system)await expect.poll(systemSettings,{timeout:10000}).toEqual(baseline)
  if(coreCrash){
    await cdp.send('Page.setWebLifecycleState',{state:'active'})
    await expect(page.getByRole('button',{name:'Connect',exact:true})).toBeEnabled({timeout:15000})
    await connectSelected()
    await expect(heading).toBeVisible()
    const reply=await run('powershell.exe',['-NoProfile','-Command',
      "(New-Object Net.WebClient).DownloadString('http://192.0.2.90:18081/"+token+"')"],{timeout:15000})
    expect(reply.stdout.trim()).toBe(token)
    expect(visits).toBe(3)
    await page.getByRole('button',{name:'Disconnect',exact:true}).click()
    await expect.poll(systemSettings,{timeout:10000}).toEqual(baseline)
    console.log('System proxy reconnect after core crash verified')
  }
  }
} finally {
  app.kill();reality?.stdin.end();datagrams?.close();provider.close()
  if(browser)await browser.close().catch(()=>{})
}
