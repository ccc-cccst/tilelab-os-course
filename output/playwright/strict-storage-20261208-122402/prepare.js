async page => {
  await page.evaluate(() => {
    window.__patchRequests=[];
    const original=window.fetch.bind(window);
    window.fetch=async (path,options) => {
      const record={path:String(path),start:performance.now()};window.__patchRequests.push(record);
      try { const response=await original(path,options);record.status=response.status;return response; }
      catch(error){record.error=error.name;throw error;}
    };
  });
  await page.locator('#username').selectOption('alice');
  await page.locator('#login-form').getByRole('button',{name:'登录',exact:true}).click();
  await page.waitForFunction(() => snapshot?.user==='alice'&&completedImage!==null);
  await page.locator('#account').click();
  await page.locator('#username').selectOption('admin');
  await page.locator('#login-form').getByRole('button',{name:'登录',exact:true}).click();
  await page.waitForFunction(() => snapshot?.user==='admin'&&completedImage!==null);
  return {user:await page.locator('#connection').textContent(),needs_remount:await page.evaluate(()=>snapshot.fs.needs_remount)};
}
