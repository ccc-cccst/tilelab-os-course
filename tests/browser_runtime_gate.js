async page=>{
 const check=(x,m)=>{if(!x)throw new Error(m);};const errors=[];page.on('pageerror',e=>errors.push(String(e)));
 await page.setViewportSize({width:1440,height:1000});
 await page.locator('#login-form button').click();await page.waitForFunction(()=>snapshot?.user==='alice'&&!document.getElementById('login').open);
 const ordinary=await page.evaluate(()=>({workerCount:document.getElementById('current-workers').textContent,ipc:document.getElementById('current-ipc').textContent,adminHidden:document.getElementById('admin').hidden,hint:document.getElementById('runtime-access').textContent}));
 check(ordinary.workerCount==='4 个'&&ordinary.ipc==='Socket'&&ordinary.adminHidden,'ordinary runtime status incorrect');
 await page.locator('[data-admin-target="runtime-settings"]').click();
 check(await page.locator('#username').inputValue()==='admin','admin entry not discoverable');
 await page.locator('#login-form button').click();await page.waitForFunction(()=>snapshot?.admin&&!document.getElementById('login').open);
 const ids=['ipc','workers','timeout','group','wait','speculative','policy','aging','delay','cache','port','size','disk','web'];
 for(const id of ids)check(await page.locator('#launch-'+id).isVisible(),'hidden setting '+id);
 check(await page.locator('#admin').evaluate(e=>e.open),'admin collapsed by default');
 await page.screenshot({path:'output/playwright/ui-options-20261209/all-settings-desktop.png',fullPage:true});
 await page.locator('#launch-ipc').selectOption('shm');await page.locator('#launch-workers').fill('2');await page.locator('#launch-timeout').fill('2400');
 await page.locator('#launch-group').fill('3');await page.locator('#launch-wait').fill('7');await page.locator('#launch-speculative').uncheck();
 await page.locator('#launch-policy').selectOption('aging');await page.locator('#launch-aging').fill('90');await page.locator('#launch-delay').fill('50');await page.locator('#launch-cache').fill('8');
 await page.locator('#launch-port').fill('18089');await page.locator('#launch-size').fill('16');
 await page.locator('#launch-disk').fill('tmp/ui-options-launcher/disk.img');await page.locator('#launch-web').fill("tmp/ui-options-launcher/web assets's");
 await page.evaluate(()=>new Promise(r=>setTimeout(r,900)));
 const draft=await page.locator('#launch-command').inputValue();
 check(draft.includes('-Workers 2')&&draft.includes('-Timeout 2400')&&draft.includes('-Ipc shm')&&draft.includes('-GroupTiles 3')&&draft.includes('-CommitWait 7')&&draft.includes('-NoSpeculative')&&draft.includes("web assets''s"),'PowerShell command missing selected values');
 check(await page.evaluate(()=>snapshot.worker_count===4&&snapshot.ipc==='socket'),'draft changed live configuration');
 check(await page.locator('#launch-workers').inputValue()==='2','polling overwrote draft');
 await page.locator('#launch-timeout').fill('150');check(await page.locator('#copy-launch').isDisabled(),'invalid watchdog margin accepted');
 await page.locator('#launch-timeout').fill('2400');check(!await page.locator('#copy-launch').isDisabled(),'valid watchdog margin rejected');
 await page.evaluate(()=>{Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async text=>{window.__copiedLaunch=text;}}});});
 await page.locator('#copy-launch').click();check(await page.evaluate(()=>window.__copiedLaunch)===draft,'copy did not receive command');
 await page.locator('#launch-shell').selectOption('linux');const linux=await page.locator('#launch-command').inputValue();
 check(linux.includes('--ipc shm')&&linux.includes('--workers 2')&&!linux.includes('--speculative')&&linux.includes("'\\''"),'Linux quoting/flags invalid');
 await page.locator('#launch-shell').selectOption('powershell');
 const layouts=[];
 for(const width of [1024,390,1440]){
  await page.setViewportSize({width,height:1000});const size=await page.evaluate(()=>({width:document.documentElement.scrollWidth,viewport:innerWidth}));check(size.width<=size.viewport,'horizontal overflow '+width);layouts.push(size);
  if(width===390)await page.screenshot({path:'output/playwright/ui-options-20261209/all-settings-mobile.png',fullPage:true});
 }
 await page.locator('#runtime-reset').click();check(await page.locator('#launch-workers').inputValue()==='4'&&await page.locator('#launch-speculative').isChecked(),'read-current did not reset to actual state');
 await page.locator('#policy').selectOption('fair');await page.locator('#cache').fill('64');await page.locator('#apply-config').click();
 await page.waitForFunction(()=>snapshot.policy==='fair'&&snapshot.fs.cache===64);check(await page.locator('#current-cache').innerText()==='64 块','live status not refreshed');
 await page.locator('[data-admin-target="disk-tools"]').click();await page.locator('#fsck').click();await page.waitForFunction(()=>document.getElementById('fs-report').textContent.includes('"ok": true'));
 await page.locator('#xray').click();await page.waitForFunction(()=>diskState?.files.length>0);
 const result={ok:errors.length===0,ordinary,visible_startup_settings:ids,layouts,powershell:draft,linux,live_apply:{policy:'fair',cache:64},copy_adapter:'mocked platform clipboard; full generated command executed separately',errors};
 await page.evaluate(r=>{window.__runtimeGate=r;},result);return result;
}
