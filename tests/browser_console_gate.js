// Run against an idle existing service; never create/delete jobs or change settings.
async page=>{
  const errors=[],checks=[];
  page.on('pageerror',error=>errors.push(String(error)));
  const check=(value,message)=>{if(!value)throw new Error(message);checks.push(message);};
  const shot=name=>page.screenshot({path:`output/playwright/ui-polish-20261209/${name}.png`});
  await page.evaluate(()=>sessionStorage.removeItem('tilelab-token'));
  await page.reload();
  await page.setViewportSize({width:1440,height:1000});
  await page.locator('#login-form button').click();
  await page.waitForFunction(()=>snapshot?.user==='alice'&&!document.getElementById('login').open);
  check(await page.locator('#admin').evaluate(e=>e.hidden&&!e.open),'ordinary user cannot open admin content');
  await page.locator('[data-admin-target]').click();
  check(await page.locator('#username').inputValue()==='admin','console entry leads to admin login');
  await page.locator('#login-form button').click();
  await page.waitForFunction(()=>snapshot?.admin&&document.getElementById('admin').open);
  const actual=await page.evaluate(()=>({ipc:snapshot.ipc,workers:snapshot.worker_count,timeout:snapshot.timeout,group:snapshot.group_tiles,wait:snapshot.commit_wait_ms,policy:snapshot.policy,delay:snapshot.delay,cache:snapshot.fs.cache,aging:snapshot.aging_ms,speculative:snapshot.speculative,jobs:snapshot.jobs.map(j=>({id:j.id,status:j.status,width:j.width,height:j.height}))}));
  check(await page.locator('[role=tabpanel]:visible').count()===1,'only one console panel visible');
  check(await page.locator('#online-settings').isVisible(),'online tuning is initial view');
  await shot('online-desktop');
  await page.locator('#tab-online').focus();await page.keyboard.press('ArrowRight');
  check(await page.locator('#tab-startup').evaluate(e=>e===document.activeElement&&e.getAttribute('aria-selected')==='true'),'arrow key changes active tab and focus');
  check(!await page.locator('#launch-advanced').evaluate(e=>e.open),'advanced settings initially folded');
  check(!await page.locator('#command-preview').evaluate(e=>e.open),'command preview initially folded');
  const basic=['ipc','workers','timeout','group','wait','speculative'];
  for(const id of basic)check(await page.locator('#launch-'+id).isVisible(),'basic setting accessible: '+id);
  await shot('startup-desktop');
  await page.locator('#launch-advanced summary').click();
  const advanced=['policy','aging','delay','cache','port','size','disk','web'];
  for(const id of advanced)check(await page.locator('#launch-'+id).isVisible(),'advanced setting accessible: '+id);
  await page.locator('#launch-ipc').selectOption('shm');await page.locator('#launch-workers').fill('2');
  await page.locator('#launch-timeout').fill('2400');await page.locator('#launch-group').fill('3');
  await page.locator('#launch-wait').fill('7');await page.locator('#launch-speculative').uncheck();
  await page.locator('#launch-policy').selectOption('aging');await page.locator('#launch-aging').fill('90');
  await page.locator('#launch-delay').fill('50');await page.locator('#launch-cache').fill('8');
  await page.locator('#launch-port').fill('18089');await page.locator('#launch-size').fill('16');
  await page.locator('#launch-disk').fill('tmp/ui-options-launcher/disk.img');
  await page.locator('#launch-web').fill("tmp/ui-options-launcher/web assets's");
  await page.waitForFunction(()=>document.getElementById('launch-command').value.includes('-Workers 2'));
  const powershell=await page.locator('#launch-command').inputValue();
  check(powershell.includes('-Ipc shm')&&powershell.includes('-Timeout 2400')&&powershell.includes('-GroupTiles 3')&&powershell.includes('-CommitWait 7')&&powershell.includes('-NoSpeculative')&&powershell.includes("web assets''s"),'full PowerShell command and quoting retained');
  await page.locator('#tab-diagnostics').click();await page.locator('#tab-startup').click();
  await page.waitForFunction(()=>document.getElementById('current-workers').textContent===snapshot.worker_count+' 个');
  check(await page.locator('#launch-workers').inputValue()==='2','tab switch and polling preserve draft');
  check(await page.evaluate(a=>snapshot.ipc===a.ipc&&snapshot.worker_count===a.workers&&snapshot.timeout===a.timeout,actual),'draft never changes actual runtime');
  await page.locator('#launch-timeout').fill('150');
  check(await page.locator('#copy-launch').isDisabled(),'invalid timeout prevents copy');
  await page.locator('#launch-timeout').fill('2400');
  await page.locator('#launch-port').fill('0');await page.locator('#launch-advanced summary').click();
  await page.evaluate(()=>document.getElementById('runtime-settings').reportValidity());
  check(await page.locator('#launch-advanced').evaluate(e=>e.open),'invalid folded field expands before native focus');
  await page.locator('#launch-port').fill('18089');
  await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async value=>{window.__copiedLaunch=value;}}}));
  await page.locator('#copy-launch').click();
  check(await page.evaluate(()=>window.__copiedLaunch)===powershell,'copy passes complete command to clipboard adapter');
  await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async()=>{throw new Error('clipboard permission denied');}}}));
  await page.locator('#copy-launch').click();
  check(await page.locator('#command-preview').evaluate(e=>e.open),'clipboard refusal opens command preview');
  check(await page.locator('#launch-command').evaluate(e=>e===document.activeElement&&e.selectionStart===0&&e.selectionEnd===e.value.length),'clipboard fallback focuses and selects complete command');
  await page.locator('#command-preview summary').click();
  await page.locator('#launch-shell').selectOption('linux');
  const linux=await page.locator('#launch-command').inputValue();
  check(linux.includes('--workers 2')&&linux.includes('--ipc shm')&&linux.includes("'\\''")&&!linux.includes('--speculative'),'Linux command and quoting retained');
  await page.locator('#runtime-reset').click();
  check(await page.locator('#launch-workers').inputValue()===String(actual.workers),'read current restores actual runtime values');
  await page.locator('#launch-shell').selectOption('powershell');
  await page.locator('#launch-advanced summary').click();
  await page.locator('#tab-disk').click();await page.locator('#fsck').click();
  await page.waitForFunction(()=>document.getElementById('fs-report').textContent.includes('"ok": true'));
  check(await page.locator('#fs-result').evaluate(e=>e.open),'fsck opens its result');
  await page.locator('#xray').click();await page.waitForFunction(()=>diskState?.files.length>0);
  const option=await page.locator('#disk-file option').evaluateAll(items=>items.find(x=>x.textContent.endsWith('/final.bmp'))?.value);
  check(option!==undefined,'final image discoverable in disk selector');await page.locator('#disk-file').selectOption(option);
  const highlight=await page.evaluate(()=>{
    const inode=diskState.files[Number(document.getElementById('disk-file').value)].inode,ctx=document.getElementById('disk').getContext('2d');
    let count=0,wrong=0;diskState.blocks.forEach((b,i)=>{if(b[1]!==inode)return;count++;const p=ctx.getImageData((i%256)*4+2,Math.floor(i/256)*4+2,1,1).data;if(p[0]!==228||p[1]!==172||p[2]!==40)wrong++;});return{count,wrong};
  });
  check(highlight.count>0&&highlight.wrong===0,'selected inode still paints gold physical blocks');
  await page.locator('#fs-result summary').click();await shot('disk-desktop');
  await page.locator('#tab-diagnostics').click();
  check(await page.locator('#runtime-diagnostics dd').count()===9,'all nine runtime counters retained');
  check(await page.locator('#counter-dirty').innerText()!=='—','diagnostic values populated from real state');
  await shot('diagnostics-desktop');
  const layouts=[];
  for(const width of [1440,1024,768,390,360]){
    await page.setViewportSize({width,height:900});
    for(const id of ['tab-online','tab-startup','tab-disk','tab-diagnostics']){
      await page.locator('#'+id).click();
      const layout=await page.evaluate(()=>{const d=document.getElementById('admin').getBoundingClientRect(),p=document.querySelector('.console-panels');return{pageWidth:document.documentElement.scrollWidth,viewport:innerWidth,dialogLeft:d.left,dialogRight:d.right,panelWidth:p.clientWidth,panelScroll:p.scrollWidth};});
      check(layout.pageWidth<=width&&layout.dialogLeft>=0&&layout.dialogRight<=width+1&&layout.panelScroll<=layout.panelWidth+1,`console fits viewport ${width}: ${id}`);
      layouts.push({width,panel:id,...layout});
      if(width===390&&id==='tab-startup')await shot('startup-mobile');
    }
    await page.keyboard.press('Escape');
    check(await page.locator('#admin').evaluate(e=>!e.open)&&!await page.locator('body').evaluate(e=>e.classList.contains('console-open')),'Escape restores page scrolling '+width);
    const pageWidth=await page.evaluate(()=>document.documentElement.scrollWidth);
    check(pageWidth<=width,'workspace fits viewport '+width);
    await page.locator('[data-admin-target]').click();
  }
  await page.setViewportSize({width:1440,height:1000});
  await page.locator('#tab-online').focus();await page.keyboard.press('End');
  check(await page.locator('#tab-diagnostics').evaluate(e=>e===document.activeElement),'End selects last tab');
  await page.keyboard.press('Home');check(await page.locator('#tab-online').evaluate(e=>e===document.activeElement),'Home selects first tab');
  // Native dialogs can hand Tab focus to browser chrome (activeElement=body),
  // while the underlying page remains inert. Never allow a background control.
  for(let i=0;i<12;i++){await page.keyboard.press('Tab');check(await page.evaluate(()=>document.activeElement===document.body||document.getElementById('admin').contains(document.activeElement)),'modal prevents background keyboard focus '+i);}
  await page.keyboard.press('Escape');
  check(await page.locator('[data-admin-target]').evaluate(e=>e===document.activeElement),'closing returns focus to console entry');
  await page.locator('[data-admin-target]').click();await page.mouse.click(4,4);
  check(await page.locator('#admin').evaluate(e=>!e.open),'backdrop closes console');
  const largest=actual.jobs.filter(j=>j.status==='COMPLETED').sort((a,b)=>b.width*b.height-a.width*a.height)[0];
  const canvasClicks=[];
  if(largest){
    await page.locator('#jobs .job').filter({hasText:new RegExp('作业 '+largest.id+' ·')}).click();await page.waitForFunction(()=>!!completedImage);
    for(const width of [1440,390,1600]){
      await page.setViewportSize({width,height:1000});
      const geometry=await page.locator('#image').evaluate(canvas=>{const r=canvas.getBoundingClientRect(),j=currentJob(),t=j.tiles.find(t=>t.id===8)||j.tiles[0];return{width:r.width,height:r.height,intrinsicWidth:j.width,intrinsicHeight:j.height,x:(t.x+t.w/2)/j.width*r.width,y:(t.y+t.h/2)/j.height*r.height,tile:t.id};});
      check(Math.abs(geometry.width/geometry.height-geometry.intrinsicWidth/geometry.intrinsicHeight)<.01,'canvas box preserves image aspect ratio '+width);
      await page.locator('#image').click({position:{x:geometry.x,y:geometry.y}});
      check(await page.locator('#tile-select').inputValue()===String(geometry.tile),'painted tile click opens correct history '+width);
      canvasClicks.push({viewport:width,...geometry});
    }
    await page.setViewportSize({width:1440,height:1000});
  }
  await page.evaluate(()=>window.scrollTo(0,0));await shot('workspace-desktop');
  const hashes=await page.evaluate(async()=>{
    const result={};for(const j of snapshot.jobs.filter(j=>j.status==='COMPLETED')){const bytes=await(await api('/api/result?job='+j.id)).arrayBuffer();result[j.id]=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');}return result;
  });
  const unchanged=await page.evaluate(a=>snapshot.policy===a.policy&&snapshot.delay===a.delay&&snapshot.fs.cache===a.cache&&snapshot.aging_ms===a.aging&&snapshot.worker_count===a.workers&&snapshot.ipc===a.ipc,actual);
  check(unchanged,'formal settings unchanged');
  await page.locator('#account').click();await page.locator('#username').selectOption('alice');await page.locator('#login-form button').click();
  await page.waitForFunction(()=>snapshot?.user==='alice'&&!document.getElementById('login').open);
  check(await page.locator('#admin').evaluate(e=>e.hidden&&!e.open),'role downgrade leaves admin console closed');
  check(errors.length===0,'no page JavaScript errors');
  const result={ok:true,checks,actual,settings_unchanged:unchanged,completed_result_sha256:hashes,highlight,layouts,canvasClicks,powershell,linux,clipboard:'success and denied-permission adapters; command compared with previously executed exact launcher',errors};
  await page.evaluate(value=>{window.__consoleGate=value;},result);return result;
}
