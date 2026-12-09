async page=>{
 const check=(x,m)=>{if(!x)throw new Error(m);};
 await page.locator('#sample').click();await page.locator('#submit').click();
 await page.waitForFunction(()=>snapshot?.fs.needs_remount===true);
 const state=await page.evaluate(async()=>({health:(await fetch('/api/health')).status,banner:!document.querySelector('#storage-error').hidden,disabled:['submit','delete-job','apply-config','backup','restore','fsck','xray','download'].every(id=>document.getElementById(id).disabled),text:document.querySelector('#storage-error').textContent}));
 check(state.health===503&&state.banner&&state.disabled,'health state or disabled controls incorrect');
 await page.screenshot({path:'output/playwright/improvements-20261209/storage-failure.png',fullPage:true});return {ok:true,...state};
}
