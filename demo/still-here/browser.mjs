// Run from this directory. One disposable browser, one tab and one real click.
import {spawn} from 'node:child_process'
import {mkdirSync,mkdtempSync,writeFileSync,rmSync} from 'node:fs'
import {resolve} from 'node:path'
import {once} from 'node:events'
import {setTimeout as delay} from 'node:timers/promises'
const out=resolve('../../build/still/rehearsal')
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
  const pixels=await js(`(()=>{
    const g=document.querySelector('canvas').getContext('2d')
    return Array.from({length:3072},(_,i)=>{
      const [r,, ,a]=g.getImageData(i%64*20+10,Math.floor(i/64)*20+10,1,1).data
      return a===255?r:null
    })
  })()`)
  const visible=pixels.filter(v=>v!==null).length
  const holes=pixels.filter(v=>v===0).length
  const marked=name==='03-click'||name==='05-returned'
  if((name==='01-filling'?visible===0||visible===3072:visible!==(name==='04-dark'?0:3072))
     ||holes!==Number(marked)||(marked&&pixels[23*64+32]!==0))throw Error('wrong canvas at '+name)
  const {data}=await call('Page.captureScreenshot',{format:'png'})
  writeFileSync(out+'/'+name+'.png',Buffer.from(data,'base64'))
  console.log(name,new Date().toISOString())
}
async function waitFor(expr){
  for(let n=0;n<750;n++){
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
  const card=await js(`(()=>{
    const c=document.createElement('canvas'),g=c.getContext('2d')
    c.width=960;c.height=720
    const paper=g.createLinearGradient(0,0,850,650)
    paper.addColorStop(0,'#fffdf3');paper.addColorStop(1,'#d7cdb5')
    g.fillStyle=paper;g.fillRect(0,0,960,720)
    g.translate(480,360);g.rotate(-0.074)
    g.font='bold 329px "Bradley Hand"';g.textAlign='center'
    g.fillStyle=g.strokeStyle='#141820';g.lineWidth=13;g.lineJoin='round'
    for(const [w,x,y] of [['Still',-20,-41],['here',20,231]]){
      g.strokeText(w,x,y);g.fillText(w,x,y)
    }
    return c.toDataURL().split(',')[1]
  })()`)
  writeFileSync(out+'/paper.png',Buffer.from(card,'base64'))
  driver=spawn('./proof',['still-here',out+'/paper.png'],{stdio:'inherit'})
  await waitForServer()
  await call('Page.navigate',{url:'http://127.0.0.1:27864/'})
  const label='document.querySelector("output")?.textContent'
  await waitFor('parseInt(document.querySelector("strong")?.textContent)>0')
  await snap('01-filling')
  await waitFor(label+'==="Click a dot" && document.querySelector("strong").textContent==="3,072 saved calls"')
  await snap('02-saved')
  const {x,y}=await js('(()=>{let b=document.querySelector("canvas").getBoundingClientRect();return {x:b.x+b.width*32.5/64,y:b.y+b.height*23.5/48}})()')
  for(const type of ['mousePressed','mouseReleased'])await call('Input.dispatchMouseEvent',{type,x,y,button:'left',clickCount:1})
  await waitFor(label+'==="Bug set"')
  await snap('03-click')
  await waitFor(label+'==="Server stopped"')
  await snap('04-dark')
  await waitFor(label+'==="Finished"')
  await snap('05-returned')
}finally{
  await call('Browser.close').catch(()=>chrome.kill())
  if(chrome.exitCode===null && !chrome.signalCode)await once(chrome,'exit')
  rmSync(profile,{recursive:true,force:true})
  if(driver && (driver.exitCode??(await once(driver,'exit'))[0])!==0)throw Error('driver failed')
}
async function waitForServer(){
  for(let i=0;i<100;i++){
    try{if((await fetch('http://127.0.0.1:27864/state')).ok)return}catch{}
    await delay(100)
  }
  throw Error('no page')
}
