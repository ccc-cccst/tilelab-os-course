// Run after the observed login UI and fetch recorder, via playwright-cli run-code --filename.
async page => {
  const assert = (condition, message) => { if (!condition) throw new Error(message); };
  const errors = [];
  page.on('pageerror', error => errors.push(String(error)));
  await page.setViewportSize({width: 1440, height: 1000});
  await page.waitForFunction(() => completedImage !== null && document.querySelector('#image').width === 3840);
  const initial = await page.evaluate(() => ({
    requests: window.__patchRequests.filter(r => /\/api\/(result|tile|source)\?/.test(r.path)),
    pixel: [...document.querySelector('#image').getContext('2d').getImageData(64,64,1,1).data],
    dimensions: [document.querySelector('#image').width, document.querySelector('#image').height]
  }));
  assert(initial.requests.filter(r => r.path === '/api/result?job=1').length === 2, 'each of two logins must fetch the completed 4K result once');
  assert(initial.requests.every(r => r.path === '/api/result?job=1' && r.status === 200), 'completed selection fetched per-tile/source data');
  const channel = c => (64*17 + 64*29 + c*61 + 20261207 + ((Math.floor(64/31)^Math.floor(64/29))*13)) % 256;
  const expected = Math.floor((299*channel(0)+587*channel(1)+114*channel(2)+500)/1000);
  assert(initial.pixel.slice(0,3).every(v => v === expected), '4K bitmap was not painted correctly');
  await page.locator('#admin > summary').click();
  await page.locator('#xray').click();
  await page.waitForFunction(() => document.querySelector('#disk-file').options.length > 1);
  const fileIndex = await page.locator('#disk-file option').evaluateAll(options => options.find(o => /\/final\.bmp$/.test(o.textContent)).value);
  await page.locator('#disk-file').selectOption(fileIndex);
  const highlight = await page.evaluate(() => {
    const file=diskState.files[Number(document.querySelector('#disk-file').value)],canvas=document.querySelector('#disk');
    const pixels=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
    let selected=0,wrong=0,gold=0,freeCached=0;
    diskState.blocks.forEach((block,id)=>{
      const at=((Math.floor(id/256)*4+2)*canvas.width+(id%256*4+2))*4;
      const isGold=pixels[at]===228&&pixels[at+1]===172&&pixels[at+2]===40;
      const chosen=block[1]===file.inode;
      if(chosen)selected++;
      if(isGold)gold++;
      if(chosen!==isGold)wrong++;
      if(block[0]===0&&block[2])freeCached++;
    });
    return {file,selected,gold,wrong,freeCached,info:document.querySelector('#disk-info').textContent};
  });
  assert(highlight.selected > 6000 && highlight.wrong === 0 && highlight.freeCached === 0, 'disk highlight/ownership/cache mismatch');
  await page.locator('#disk').scrollIntoViewIfNeeded();
  await page.screenshot({path:'output/playwright/strict-storage-20261208-122402/patch-disk-desktop.png',fullPage:true});
  await page.locator('#disk-file').selectOption('-1');
  const cleared = await page.evaluate(() => {
    const data=document.querySelector('#disk').getContext('2d').getImageData(0,0,1024,512).data;
    let gold=0;for(let i=0;i<data.length;i+=4)if(data[i]===228&&data[i+1]===172&&data[i+2]===40)gold++;
    return gold;
  });
  assert(cleared === 0, 'overview left selected file highlighted');
  await page.locator('#disk-file').selectOption(fileIndex);
  await page.setViewportSize({width:390,height:844});
  const mobile=await page.evaluate(()=>({viewport:innerWidth,width:document.documentElement.scrollWidth}));
  assert(mobile.width <= mobile.viewport, 'mobile horizontal overflow');
  await page.screenshot({path:'output/playwright/strict-storage-20261208-122402/patch-disk-mobile.png',fullPage:true});
  await page.setViewportSize({width:1440,height:1000});
  // Hold real tile requests until completion to prove the new whole-image path aborts them.
  await page.route('**/api/tile?**',async route=>{
    await new Promise(resolve=>setTimeout(resolve,5000));
    await route.continue().catch(()=>{});
  });
  await page.locator('#sample').click();
  await page.locator('#submit').click();
  await page.waitForFunction(()=>currentJob()?.id===2&&currentJob()?.status==='COMPLETED'&&completedImage!==null,{},{timeout:30000});
  const transition=await page.evaluate(()=>({
    requests:window.__patchRequests.filter(r=>/\/api\/(tile|result)\?job=2(?:&|$)/.test(r.path)),
    pending:pendingTiles.size,loaded:completedImage!==null,dimensions:[completedImage.width,completedImage.height]
  }));
  const resultRequests=transition.requests.filter(r=>r.path==='/api/result?job=2');
  assert(resultRequests.length===1&&resultRequests[0].status===200,'running-to-completed transition did not fetch exactly one result');
  assert(transition.requests.some(r=>r.error==='AbortError'),'in-flight tile requests were not cancelled');
  assert(transition.requests.filter(r=>r.path.startsWith('/api/tile?')).every(r=>r.start < resultRequests[0].start),'new tile request issued after completion');
  assert(transition.pending===0&&transition.loaded,'completion retained pending tiles');
  await page.unroute('**/api/tile?**');
  await page.locator('#image').scrollIntoViewIfNeeded();
  await page.screenshot({path:'output/playwright/strict-storage-20261208-122402/patch-completed-image.png',fullPage:true});
  assert(errors.length===0,'browser runtime errors: '+errors.join('; '));
  return {ok:true,initial,highlight:{...highlight,file:{path:highlight.file.path,inode:highlight.file.inode}},cleared,mobile,transition,errors};
}

