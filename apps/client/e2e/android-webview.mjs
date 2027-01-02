import { _android as android, expect } from '@playwright/test'
import {execFileSync} from 'node:child_process'

export async function attach(pkg,shell){
  // A cold WebView can advertise its socket before the first document exists.
  // Wait for the installed app's own page, without relaunching or importing twice.
  console.log('Activity started; waiting for WebView document')
  const pid=shell('pidof',pkg)
  if(!/^\d+$/.test(pid)) throw Error('Missing app process')
  const adb=(...args)=>execFileSync('adb',args,{timeout:5000,encoding:'utf8'}).trim()
  const port=adb('forward','tcp:0','localabstract:webview_devtools_remote_'+pid)
  if(!/^\d+$/.test(port))throw Error('No WebView debug forward')
  try {
    await expect.poll(async()=>{
      if(shell('pidof',pkg)!==pid)throw Error('App restarted before WebView attach')
      try{
        const response=await fetch('http://127.0.0.1:'+port+'/json/list',{signal:AbortSignal.timeout(1500)})
        const targets=await response.json()
        return targets.some(t=>t.type==='page' && /^https?:\/\/tauri\.localhost(?:\/|$)/.test(t.url) && !!t.webSocketDebuggerUrl)
      }catch{return false}
    },{timeout:40000,intervals:[250,500,1000]}).toBe(true)
  }finally{adb('forward','--remove','tcp:'+port)}
  console.log('WebView document ready; discovering Playwright device')
  const bounded=async (promise,label)=>{
    let timer
    try{
      return await Promise.race([promise,new Promise((_,reject)=>{
        timer=setTimeout(()=>reject(Error(label+' timed out')),20000)
      })])
    }finally{clearTimeout(timer)}
  }
  const [device]=await bounded(android.devices(),'Device discovery')
  device.setDefaultTimeout(20000)
  const view=await device.webView({pkg},{timeout:20000})
  console.log('WebView discovered; opening CDP session')
  const page=await bounded(view.page(),'WebView page attach')
  page.setDefaultTimeout(20000)
  console.log('WebView attached',await page.evaluate(()=>navigator.userAgent))
  return {device,page}
}
