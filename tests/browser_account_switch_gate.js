async page=>{
 const check=(value,message)=>{if(!value)throw new Error(message);};
 const pause=ms=>page.evaluate(ms=>new Promise(r=>setTimeout(r,ms)),ms);
 const login=async user=>{if(!await page.locator('#login').evaluate(e=>e.open))await page.locator('#account').click();await page.locator('#username').selectOption(user);await page.locator('#password').fill(user+'123');await page.locator('#login-form button').click();await page.waitForFunction(user=>snapshot?.user===user&&!document.getElementById('login').open,user);};
 const results=[];
 for(const status of [200,401]){
  await login('bob');let release,held=false,once=true;
  const barrier=new Promise(r=>{release=r;});
  const forbidden=[];let armed=false;
  const listener=r=>{if(armed&&/\/api\/(source|result|tile)\?job=2(?:&|$)/.test(r.url()))forbidden.push(r.url());};
  page.on('request',listener);
  await page.route('**/api/state',async route=>{if(once){once=false;held=true;await barrier;if(status===401){await route.fulfill({status:401,contentType:'application/json',body:JSON.stringify({error:'old test session expired'})});return;}}await route.continue();});
  for(let i=0;i<100&&!held;i++)await pause(20);check(held,'old poll was not held');
  await login('alice');armed=true;release();await pause(1000);
  const view=await page.evaluate(()=>({user:snapshot?.user,login:document.getElementById('login').open,owners:snapshot?.jobs.map(j=>j.owner)}));
  await page.unroute('**/api/state');page.off('request',listener);
  check(view.user==='alice'&&!view.login&&view.owners.every(o=>o==='alice')&&!forbidden.length,'old response changed new account');
  results.push({case:status===200?'delayed old state':'delayed old 401',view,cross_account_image_requests:forbidden.length});
 }
 await login('alice');await page.locator('#sample').click();await page.locator('#operation').selectOption('gray');
 let release,held=false,once=true;const barrier=new Promise(r=>{release=r;});
 await page.route('**/api/jobs?**',async route=>{if(once){once=false;held=true;await barrier;}await route.continue();});
 await page.locator('#submit').click();for(let i=0;i<100&&!held;i++)await pause(20);check(held,'submission was not held');
 await login('bob');release();await page.waitForFunction(()=>!submitting);await pause(700);
 const view=await page.evaluate(()=>({user:snapshot?.user,owners:snapshot?.jobs.map(j=>j.owner),selectedOwner:currentJob()?.owner}));
 await page.unroute('**/api/jobs?**');check(view.user==='bob'&&view.owners.every(o=>o==='bob')&&view.selectedOwner==='bob','old submission selected a foreign job');
 results.push({case:'switch during pending submission',view});
 const result={ok:true,results};await page.evaluate(r=>{window.__accountSwitchGate=r;},result);return result;
}
