async page=>{
 const check=(x,m)=>{if(!x)throw new Error(m);};const errors=[];page.on('pageerror',e=>errors.push(String(e)));
 await page.waitForFunction(()=>currentJob()?.status==='COMPLETED'&&completedImage!==null);
 await page.route('**/api/jobs?**',async route=>{await new Promise(r=>setTimeout(r,1500));await route.continue();});
 await page.locator('#sample').click();await page.locator('#submit').click();
 await page.evaluate(()=>new Promise(r=>setTimeout(r,700)));
 check(await page.locator('#submit').isDisabled(),'polling re-enabled pending submission');
 await page.waitForFunction(()=>!submitting&&currentJob()?.status==='COMPLETED'&&completedImage!==null);
 await page.unroute('**/api/jobs?**');
 const originalCount=await page.evaluate(()=>snapshot.jobs.length),deletedId=await page.evaluate(()=>selected);
 page.once('dialog',d=>d.dismiss());await page.locator('#delete-job').click();
 check(await page.evaluate(()=>snapshot.jobs.length)===originalCount,'cancelled deletion changed history');
 const before=await page.evaluate(()=>snapshot.fs.free);
 page.once('dialog',d=>d.accept());await page.locator('#delete-job').click();
 await page.waitForFunction(id=>!snapshot.jobs.some(j=>j.id===id),deletedId);
 const after=await page.evaluate(()=>snapshot.fs.free);check(after>before,'disk space not reclaimed');
 await page.setViewportSize({width:390,height:844});
 const mobile=await page.evaluate(()=>({width:document.documentElement.scrollWidth,viewport:innerWidth}));check(mobile.width<=mobile.viewport,'horizontal overflow');
 await page.screenshot({path:'output/playwright/improvements-20261209/deleted.png',fullPage:true});
 check(errors.length===0,'browser errors');const result={ok:true,before,after,mobile,errors,pending_submission_stayed_disabled:true};await page.evaluate(r=>{window.__deleteGate=r;},result);return result;
}
