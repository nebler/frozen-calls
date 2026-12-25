// Run from this directory. One disposable browser, one tab and one real handoff.
import {spawn} from 'node:child_process'
import {mkdirSync,mkdtempSync,writeFileSync,rmSync} from 'node:fs'
import {resolve} from 'node:path'
import {once} from 'node:events'
import {setTimeout as delay} from 'node:timers/promises'
const [photo,control,style='hatch']=process.argv.slice(2)
const out=resolve('../../build/line/rehearsal')
mkdirSync(out,{recursive:true})
const profile=mkdtempSync(out+'/chrome-')
const chrome=spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
 ['--headless','--disable-gpu','--no-first-run','--disable-background-networking','--disable-sync',
 '--user-data-dir='+profile,'--remote-debugging-pipe','about:blank'],{stdio:['ignore','ignore','ignore','pipe','pipe']})
let id=0, buf='',sessionId,driver
const pending=new Map()
chrome.stdio[4].setEncoding('utf8').on('data',chunk=>{
  buf+=chunk
  while(buf.includes('\0')){
    const i=buf.indexOf('\0'), m=JSON.parse(buf.slice(0,i))
    buf=buf.slice(i+1)
    if(pending.has(m.id)){pending.get(m.id)(m);pending.delete(m.id)}
  }
})
async function call(method,params={}){
  const msg={method,params,id:++id,sessionId}
  const reply=new Promise(r=>pending.set(id,r))
  chrome.stdio[3].write(JSON.stringify(msg)+'\0')
  const m=await Promise.race([reply,delay(8000,null,{ref:false})])
  if(!m||m.error) throw Error(method+JSON.stringify(m?.error))
  return m.result
}
const js=async expression=>(await call('Runtime.evaluate',{expression,returnByValue:true})).result.value
async function snap(name){
  const {data}=await call('Page.captureScreenshot',{format:'png'})
  writeFileSync(out+'/'+name+'.png',Buffer.from(data,'base64'))
  console.log(name,new Date().toISOString())
}
async function waitFor(expr){
  for(let n=0;n<1800;n++){
    if(await js(expr))return
    if(driver?.exitCode!=null)break
    await delay(100)
  }
  throw Error('missed '+expr)
}
try{
  console.log((await call('Browser.getVersion')).product)
  const {targetId}=await call('Target.createTarget',{url:'about:blank'})
  sessionId=(await call('Target.attachToTarget',{targetId,flatten:true})).sessionId
  await call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false})
  driver=spawn('./proof',['one-line',photo,'--seed','88','--against',control,'--style',style],{stdio:'inherit'})
  await waitForServer()
  await call('Page.navigate',{url:'http://127.0.0.1:27874/'})
  const label='document.querySelector("output")?.textContent'
  await waitFor(label+'==="A stopped"')
  await snap(style+'-stopped')
  await waitFor(label+'==="matched" && document.querySelector("#count").textContent==="'+(style==='hatch'?'6,144':'3,072')+' points"')
  if(!await js(`(()=>{
    const g=document.querySelector("canvas").getContext("2d")
    const p=g.getImageData(0,0,1280,960).data
    let a=0,b=0
    for(let i=0;i<p.length;i+=4){
      if(p[i]===20 && p[i+2]===123)a++
      if(p[i]===186 && p[i+2]===32)b++
    }
    return a>100&&b>100
  })()`))throw Error('missing colour')
  await snap(style+'-finished')
}finally{
  await call('Browser.close').catch(()=>chrome.kill())
  if(chrome.exitCode===null && !chrome.signalCode)await once(chrome,'exit')
  rmSync(profile,{recursive:true,force:true})
  if(driver && (driver.exitCode??(await once(driver,'exit'))[0])!==0)throw Error('driver failed')
}
async function waitForServer(){
  for(let i=0;i<100;i++){
    try{if((await fetch('http://127.0.0.1:27874/state')).ok)return}catch{}
    await delay(100)
  }
  throw Error('no page')
}
