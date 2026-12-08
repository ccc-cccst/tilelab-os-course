async page => {
await page.locator('#disk-file').selectOption({label:'/jobs/job_1/source.ppm'});
const result=await page.evaluate(()=>{
  const selected=diskState.files[Number(document.getElementById('disk-file').value)],ctx=document.getElementById('disk').getContext('2d');
  let owned=0,gold=0,wrong=[];
  diskState.blocks.forEach((b,i)=>{
    const p=ctx.getImageData(i%256*4+2,Math.floor(i/256)*4+2,1,1).data,isGold=p[0]===228&&p[1]===172&&p[2]===40;
    if(b[1]===selected.inode)owned++;if(isGold)gold++;
    if(isGold!==(b[1]===selected.inode))wrong.push(i);
  });
  return {case:'browser-inode-block-highlight',pass:owned>0&&gold===owned&&wrong.length===0,path:selected.path,inode:selected.inode,owned_blocks:owned,gold_blocks:gold,wrong_blocks:wrong,caption:document.getElementById('disk-info').textContent};
});
console.log(JSON.stringify(result));if(!result.pass)throw new Error('physical block highlight assertion failed');
return result;
}
