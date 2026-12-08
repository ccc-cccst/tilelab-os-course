async page => {
const pending=page.waitForEvent('download');await page.getByRole('button',{name:'下载结果'}).click();const downloaded=await pending;
await downloaded.saveAs('output/playwright/job_1.bmp');console.log(JSON.stringify({case:'browser-download-saved',pass:true,suggested:downloaded.suggestedFilename()}));
return {case:'browser-download-saved',pass:true,suggested:downloaded.suggestedFilename()};
}
