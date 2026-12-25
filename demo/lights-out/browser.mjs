// Run from this directory. One disposable browser, one tab and four stops.
import {spawn} from 'node:child_process'
import {mkdirSync,mkdtempSync,writeFileSync,rmSync} from 'node:fs'
import {resolve} from 'node:path'
import {once} from 'node:events'
import {setTimeout as delay} from 'node:timers/promises'
const [photo,control]=process.argv.slice(2)
const out=resolve('../../build/lights/rehearsal')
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
  driver=spawn('./proof',['lights-out',photo,'--seed',process.argv[4]||'41','--against',control,'--compress'],{stdio:'inherit'})
  await waitForServer()
  await call('Page.navigate',{url:'http://127.0.0.1:27884/'})
  for(const n of [5,4,3,2,1]){
    await waitFor('document.querySelectorAll("nav span:not(.off)").length==='+n+' && document.querySelector("output").textContent!=="Starting"')
    if(n===5)await waitFor('document.querySelector("output").textContent==="Drawing" && document.querySelector("canvas").getContext("2d").getImageData(0,0,1200,880).data.some(x=>x)')
    await snap(n+'-live')
  }
  await waitFor('document.querySelector("output")?.textContent==="Finished" && document.querySelector("#count").textContent==="2,000 / 2,000 lines" && document.querySelectorAll("nav span:not(.off)").length===5')
  await snap('finished')
}finally{
  await call('Browser.close').catch(()=>chrome.kill())
  if(chrome.exitCode===null && !chrome.signalCode)await once(chrome,'exit')
  rmSync(profile,{recursive:true,force:true})
  if(driver && (driver.exitCode??(await once(driver,'exit'))[0])!==0)throw Error('driver failed')
}
async function waitForServer(){
  for(let i=0;i<100;i++){
    try{if((await fetch('http://127.0.0.1:27884/state')).ok)return}catch{}
    await delay(100)
  }
  throw Error('no page')
}
