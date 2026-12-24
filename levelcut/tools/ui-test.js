// UI test against the dev server:  LevelCut.Tests.exe serve 5055 out   then   node tools/ui-test.js [screenshot folder]
const {chromium}=require('playwright'),fs=require('fs'),assert=require('assert');
(async()=>{
 const shots=process.argv[2];const b=await chromium.launch(),p=await b.newPage({bypassCSP:true,viewport:{width:1440,height:860},deviceScaleFactor:1});
 const errs=[];p.on('pageerror',e=>errs.push(e.message));p.on('console',m=>{if(m.type()==='error'&&!/400|favicon|404/.test(m.text()))errs.push(m.text())});
 const shot=async n=>{if(shots)await p.screenshot({path:`${shots}/${n}.png`})};
 await p.goto('http://127.0.0.1:5055/');await p.waitForFunction('window.ready');await shot('1-start');
 await p.click('#sample');await p.waitForFunction('D');await p.evaluate(async()=>{await api('reset',{});take(await api('sample'));secs=[];act=-1;tabs();cut();setOut({})});await p.waitForTimeout(300);
 const at=async(x,y)=>p.evaluate(([x,y])=>{const r=cv.getBoundingClientRect();return[r.left+X(x-D.origin[0]),r.top+Y(y-D.origin[1])]},[x,y]);
 const E=835200,N=818400,click=async(x,y,o)=>{const q=await at(E+x,N+y);await p.mouse.move(...q);await p.mouse.click(...q,o)};
 await p.click('[data-tool=cut]');await click(50,12);await click(110,88);await p.waitForFunction('sec&&!cutting');await p.waitForTimeout(300);await shot('2-section');
 assert(await p.evaluate('sec.slabs.length')>=2);assert(await p.evaluate('sec.ground.length')>5);assert.match(await p.textContent('#fits'),/^Fits/);
 await click(60,38);await p.waitForSelector('.big');assert.equal(await p.textContent('.big'),'+14.50');
 await click(116,34);await p.waitForFunction("document.querySelector('.big').textContent.includes('No level')");
 await p.fill('#info input','11.5');await p.click('#info button.pri');await p.waitForFunction("document.querySelector('.big').textContent==='+11.50'");await shot('3-set-level');
 await click(64,9+3*Math.sin(1.6));await p.waitForFunction("document.querySelector('#info').textContent.includes('This segment')");await shot('4-segment');
 // bend the line by its middle handle, then undo by double-click
 let q=await at(E+80,N+50),q2=await at(E+95,N+42);await p.mouse.move(...q);await p.mouse.down();await p.mouse.move(...q2,{steps:4});await p.mouse.up();await p.waitForFunction('!cutting&&secs[0].pts.length===6');
 await p.waitForTimeout(200);assert((await p.evaluate('sec.svg')).includes('BEND'));await p.mouse.dblclick(...q2);await p.waitForFunction('!cutting&&secs[0].pts.length===4');
 // layer settings
 await p.click('.ly .nm:has-text("S-SLAB")');await p.fill('.ly.open input[placeholder="0"]','0.4');await p.keyboard.press('Tab');await p.waitForFunction('!cutting&&sec.slabs.some(s=>s[4]===0.4)');
 // number contours
 await p.click('[data-tool=number]');await click(8,12);await click(10,100);await p.fill('#nStart','50');await p.click('#num .pri');await p.waitForFunction("items.some(i=>i.v&&i.v[0]===50)");
 await p.evaluate(async()=>apply(await api('reset',{})));await p.click('.ly .nm:has-text("S-SLAB")');
 // each format
 for(const f of['PDF','DXF','DWG','PNG','SVG','CSV']){await p.click(`#fm button:text-is("${f}")`);await p.evaluate("$('toast').hidden=true");await p.click('#export');await p.waitForFunction("!$('toast').hidden");assert.match(await p.textContent('#toast'),new RegExp('Saved.*'+f.toLowerCase()))}
 await p.fill('#oScale','20');await p.keyboard.press('Tab');await p.waitForFunction("$('fits').className==='bad'");await p.click('#fm button:text-is("PDF")');await p.click('#export');await p.waitForFunction("$('toast').textContent.includes('does not fit')");
 await p.click('#oFit');await p.waitForFunction("$('fits').className===''");await p.click('#preview');await p.waitForTimeout(200);await shot('5-preview');await p.click('#sheet [data-close]');
 const box=await p.locator('#prof').boundingBox();await p.mouse.move(box.x+box.width/2,box.y+box.height/2);await p.waitForFunction("$('read').textContent.includes('Chainage')");
 await p.click('#lang');await p.click('summary');await p.waitForTimeout(300);await shot('6-chinese');await p.click('#lang');
 // reopening remembers the section
 await p.waitForTimeout(700);await p.reload();await p.waitForFunction('window.ready');await p.click('#sample');await p.waitForFunction('D&&secs.length===1&&sec');
 // a dropped file, and a bad one
 const drop=(n,d)=>p.evaluate(([n,d])=>{const t=new DataTransfer();t.items.add(new File([Uint8Array.from(atob(d),c=>c.charCodeAt(0))],n));dispatchEvent(new DragEvent('drop',{dataTransfer:t}))},[n,d]);
 await drop('bad.dwg',Buffer.from('nonsense').toString('base64'));await p.waitForFunction("$('toast').textContent.includes('not a DWG')");
 await drop('平面.dxf',fs.readFileSync(__dirname+'/../LevelCut.Tests/fixtures/shapes.dxf').toString('base64'));await p.waitForFunction("D.name==='平面.dxf'");await p.waitForTimeout(200);await shot('7-shapes');
 assert.deepEqual(errs,[]);console.log('UI ok');await b.close()})().catch(e=>{console.error(e);process.exit(1)});
