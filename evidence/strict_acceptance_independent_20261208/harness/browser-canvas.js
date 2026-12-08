async page => {
await page.waitForFunction(() => typeof completedImage !== 'undefined' && completedImage !== null);
const result = await page.evaluate(() => {
  const canvas=document.getElementById('image'),ctx=canvas.getContext('2d'),samples=[];
  for(const x of [40,80,160,200]) for(const y of [40,80,168,208]) {
    const rgb=[0,1,2].map(c=>(x*17+y*29+c*61+20261208+((Math.floor(x/31)^Math.floor(y/29))*13))%256);
    const expected=Math.floor((299*rgb[0]+587*rgb[1]+114*rgb[2]+500)/1000),actual=[...ctx.getImageData(x,y,1,1).data];
    samples.push({x,y,expected,actual,match:actual[0]===expected&&actual[1]===expected&&actual[2]===expected&&actual[3]===255});
  }
  const full=performance.getEntriesByType('resource').filter(e=>new URL(e.name).pathname==='/api/result').map(e=>e.name);
  return {case:'browser-canvas',pass:samples.every(s=>s.match)&&full.length===1,width:canvas.width,height:canvas.height,samples,completed_full_image_requests:full.length};
});
console.log(JSON.stringify(result));
if(!result.pass)throw new Error('canvas/reference/full-image-fetch assertion failed');
return result;
}
