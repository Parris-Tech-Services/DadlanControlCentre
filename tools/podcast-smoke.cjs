const { chromium }=require('playwright-core'),fs=require('fs'),assert=require('node:assert/strict'),path=require('path')
;(async()=>{
const b=await chromium.launch({executablePath:process.env.CHROMIUM_PATH})
try{
for(const dir of process.argv.slice(2)){
const shell=fs.readFileSync(path.join(dir,fs.existsSync(dir+'/podcasts/career.json')?'index.html':'../src/app/layout.tsx'),'utf8')
const tag=shell.match(/<script\s+src="\/?podcast-launcher-v3.js"[^>]*>/)[0].replace('/>','>')
const p=await b.newPage({viewport:{width:360,height:740}}),errs=[]
p.setDefaultTimeout(12000);p.on('pageerror',e=>errs.push(e.message))
await p.route('**/*',async r=>{
const u=new URL(r.request().url())
if(u.host!=='dock.test')return r.abort()
if(u.pathname==='/')return r.fulfill({contentType:'text/html',body:'<html><body>'+tag+'</script></body></html>'})
if(u.pathname.endsWith('json')){
 await new Promise(resolve=>setTimeout(resolve,400)); const data=JSON.parse(fs.readFileSync(dir+u.pathname))
 assert.equal(new Set(data.map(e=>e.id)).size,25)
 return r.fulfill({json:[null,{},data[0],...data]})
}
return r.fulfill({path:dir+u.pathname})
})
await p.goto('https://dock.test')
await p.locator('#josh-podcast-launcher-v3').waitFor()
assert.equal(await p.locator('iframe[src*="spotify"]').count(),0)
await p.keyboard.press('Tab')
await p.locator('#josh-podcast-launcher-v3').press('Enter')
const link=()=>p.locator('#jpd-open').getAttribute('href')
await p.waitForFunction(()=>document.querySelector('#jpd-iframe')?.hasAttribute('src'))
let a=await link()
assert.match(a,/episode\/[a-zA-Z0-9]{22}$/)
await p.click('#jpd-next')
assert.notEqual(a,await link())
if(tag.includes('career')){
 await p.selectOption('#jpd-topic','faith')
 const id=(await link()).split('/').pop()
 assert(JSON.parse(fs.readFileSync(dir+'/podcasts/faith.json')).some(e=>e.id===id))
}
const before=await link()
assert(await p.evaluate(()=>document.querySelector('#jpd-main').getAttribute('aria-expanded')==='true' && document.body.scrollWidth<=innerWidth))
await p.evaluate(()=>document.body.appendChild(document.createElement('audio')).dispatchEvent(new Event('play')))
assert.equal(await p.getAttribute('#jpd-iframe','src'),null)
await p.reload()
await p.waitForFunction(h=>document.querySelector('#jpd-open')?.href===h,before)
if(tag.includes("career")){
 await p.evaluate(()=>document.body.setAttribute('data-child-only',''))
 await p.waitForFunction(()=>document.querySelector('#josh-podcast-dock').dataset.hidden==='true')
 assert.equal(await p.getAttribute('#jpd-iframe','src'),null)
}
assert.deepEqual(errs,[])
console.log(dir,'PASS')
await p.close()
}
}finally{await b.close()}
})()
