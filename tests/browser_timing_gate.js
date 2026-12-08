// Run against ui_timing_fixture.py after login via the observed controls.
async page => {
  const assert=(condition,message)=>{if(!condition)throw new Error(message);};
  const errors=[];page.on('pageerror',error=>errors.push(String(error)));
  await page.setViewportSize({width:1440,height:1000});
  await page.waitForFunction(()=>snapshot?.jobs.length===2&&completedImage!==null);
  const result=await page.evaluate(()=>{
    const foreign=snapshot.jobs.find(j=>j.timing_status==='cross_boot');
    selected=foreign.id;tileId=foreign.tiles.find(t=>t.attempts.some(a=>a.outcome==='HOST_REBOOT')).id;
    renderHistory();
    const interruptedText=document.querySelector('#history').textContent;
    const ctx=document.querySelector('#timeline').getContext('2d'),original=ctx.fillRect;
    const marks=[];ctx.fillRect=function(x,y,w,h){marks.push({x,y,w,h,color:this.fillStyle});return original.call(this,x,y,w,h);};
    try{drawTimeline();}finally{ctx.fillRect=original;}
    const interruptedBars=marks.filter(m=>m.color==='#b85c17');
    const legacy=snapshot.jobs.find(j=>j.timing_status==='legacy_unknown');
    selected=legacy.id;tileId=0;renderHistory();
    const legacyText=document.querySelector('#history').textContent;
    // The formatter is also used for same-boot wall-clock corrections.
    const wallAdjusted=recordDuration({duration_ms:812,timing_status:'wall_clock_adjusted'});
    selected=foreign.id;tileId=foreign.tiles.find(t=>t.attempts.some(a=>a.outcome==='HOST_REBOOT')).id;renderHistory();
    return {interruptedText,interruptedBars,legacyText,wallAdjusted,jobs:snapshot.jobs.map(j=>({id:j.id,duration_ms:j.duration_ms,timing_status:j.timing_status}))};
  });
  assert(result.jobs.every(j=>j.duration_ms===null),'unknown duration guessed');
  assert(result.interruptedText.includes('HOST_REBOOT')&&result.interruptedText.includes('执行中断，实际结束时刻未知'),'interrupted history misrepresented');
  assert(result.interruptedBars.length>0&&result.interruptedBars.every(m=>m.w===3),'unknown crash end drawn as running work');
  assert(result.legacyText.includes('历史时刻未知')&&result.legacyText.includes('历史耗时未知'),'legacy values presented as dates or durations');
  assert(result.wallAdjusted==='812 ms（系统时钟已调整）','monotonic duration not displayed after wall adjustment');
  assert(!/-\d+ ms|Invalid Date|NaN/.test(result.interruptedText+result.legacyText),'invalid timing UI');
  await page.locator('#history').scrollIntoViewIfNeeded();
  await page.screenshot({path:'output/playwright/boot-time-fix-20261208/timing-desktop.png',fullPage:true});
  await page.setViewportSize({width:390,height:844});
  const mobile=await page.evaluate(()=>({viewport:innerWidth,width:document.documentElement.scrollWidth}));
  assert(mobile.width<=mobile.viewport,'mobile horizontal overflow');
  await page.screenshot({path:'output/playwright/boot-time-fix-20261208/timing-mobile.png',fullPage:true});
  assert(errors.length===0,'browser runtime errors: '+errors.join('; '));
  return {ok:true,...result,mobile,errors};
}
