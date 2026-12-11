'use strict';
const $ = id => document.getElementById(id);
const localPreview=location.protocol==='file:';
let token=localPreview?null:sessionStorage.getItem('tilelab-token'), snapshot=null, selected=null, tileId=0, uploadBytes=null;
let authEpoch=0;
let sourceImage=null, tileImages=new Map(), pendingTiles=new Map(), selectionEpoch=0, diskState=null, controlsReady=false;
let completedImage=null, completedRequest=null;
let submitting=false;
const names={gray:'灰度化',invert:'反色',blur:'高斯模糊'}, statuses={RUNNING:'处理中',COMPLETED:'已完成',FAILED:'失败'};
async function api(path,options={}) {
  const epoch=authEpoch;
  const headers=new Headers(options.headers||{});if(token)headers.set('Authorization',`Bearer ${token}`);
  const response=await fetch(path,{...options,headers});
  if(!response.ok){let body;try{body=await response.json();}catch{body={error:`HTTP ${response.status}`};}if(response.status===401&&epoch===authEpoch){authEpoch++;token=null;sessionStorage.removeItem('tilelab-token');showLogin();}throw new Error(body.error);}
  return response;
}
function notice(message){$('notice').textContent=message;}
function showLogin(){if(!$('login').open)$('login').showModal();}
function currentJob(){return snapshot?.jobs.find(j=>j.id===selected);}
function clearImages(){selectionEpoch++;sourceImage?.close();sourceImage=null;completedImage?.close();completedImage=null;completedRequest?.abort();completedRequest=null;for(const im of tileImages.values())im.close();tileImages.clear();for(const c of pendingTiles.values())c.abort();pendingTiles.clear();}
async function selectJob(id){selected=id;tileId=0;clearImages();render();if(currentJob()?.status==='COMPLETED')return;const epoch=selectionEpoch;try{const im=await createImageBitmap(await(await api(`/api/source?job=${id}`)).blob());if(epoch!==selectionEpoch){im.close();return;}sourceImage=im;drawImage();}catch(e){notice(e.message);}}
function element(tag,text,className){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(className)e.className=className;return e;}
function recordTime(value){return value?new Date(value).toLocaleString('zh-CN',{hour12:false}):'历史时刻未知';}
function recordDuration(record){
  if(record.duration_ms!==null&&record.duration_ms!==undefined)return `${record.duration_ms} ms${record.timing_status==='wall_clock_adjusted'?'（系统时钟已调整）':''}`;
  if(record.outcome==='RUNNING')return '执行中';
  if(record.timing_status==='cross_boot')return '跨系统重启，耗时不可比较';
  if(record.timing_status==='legacy_unknown')return '历史耗时未知';
  return '执行中断，实际结束时刻未知';
}
function render(){
  if(!snapshot)return;
  $('connection').textContent=`${snapshot.user} · 已连接`;$('connection').className='online';$('admin').hidden=!snapshot.admin;
  if(!controlsReady){$('policy').value=snapshot.policy;$('delay').value=snapshot.delay;$('delay-value').textContent=snapshot.delay+' ms';$('cache').value=snapshot.fs.cache;$('aging').value=snapshot.aging_ms;controlsReady=true;}
  $('schedule-detail').textContent=`每条泳道对应真实 Linux 工作进程。老化提权派发 ${snapshot.aging_dispatches||0} 次。`;
  $('policy-name').textContent=`策略 ${snapshot.policy} · IPC ${snapshot.ipc}`;
  $('storage').textContent=`磁盘 ${((snapshot.fs.total-snapshot.fs.free)*4096/1048576).toFixed(1)} / ${(snapshot.fs.total*4096/1048576).toFixed(0)} MiB · 缓存命中 ${snapshot.fs.hits} / ${snapshot.fs.hits+snapshot.fs.misses}`;
  $('jobs').replaceChildren();for(const j of [...snapshot.jobs].reverse()){
    const button=element('button',undefined,`job${selected===j.id?' selected':''}`);button.type='button';button.append(element('strong',`作业 ${j.id} · ${names[j.operation]}`),element('small',`${j.owner} · ${j.priority==='high'?'高优先级':'普通'} · ${statuses[j.status]} ${j.done}/${j.total}`));const progress=element('progress');progress.max=j.total;progress.value=j.done;button.append(progress);button.onclick=()=>selectJob(j.id);$('jobs').append(button);
  }
  if(!snapshot.jobs.length)$('jobs').append(element('p','尚无作业，先上传图片或生成示例图。'));
  const j=currentJob();$('download').disabled=j?.status!=='COMPLETED';$('canvas-empty').hidden=!!j;
  const unavailable=!!snapshot.fs.needs_remount;
  $('storage-error').hidden=!unavailable;
  $('delete-job').disabled=unavailable||!j||j.status==='RUNNING'||snapshot.workers.some(w=>w.job===j?.id);
  $('submit').disabled=unavailable||submitting;
  for(const id of ['apply-config','backup','restore','fsck','xray'])$(id).disabled=unavailable;
  if(unavailable){$('connection').textContent=`${snapshot.user} · 存储故障`;$('connection').className='';$('download').disabled=true;}
  $('image-title').textContent=j?`作业 ${j.id} · ${names[j.operation]}`:'图像处理画布';$('image-detail').textContent=j?`${j.width} × ${j.height} · ${j.done}/${j.total} 图块已提交${j.error?' · '+j.error:''}`:'上传图像后，可观察每个图块的实际处理进度。';
  const choices=$('tile-select');if(j&&(choices.options.length!==j.tiles.length||choices.dataset.job!==String(j.id))){choices.replaceChildren(...j.tiles.map(t=>{const o=element('option',`#${t.id} (${t.x},${t.y})`);o.value=t.id;return o;}));choices.dataset.job=j.id;}else if(!j)choices.replaceChildren();choices.value=tileId;
  if(!unavailable)drawImage();renderHistory();renderWorkers();renderQueues();drawTimeline();renderEvents();
  window.dispatchEvent(new CustomEvent('tilelab-state',{detail:snapshot}));
}
function drawImage(){
  const j=currentJob(),canvas=$('image'),ctx=canvas.getContext('2d');if(!j){ctx.clearRect(0,0,canvas.width,canvas.height);return;}
  if(canvas.width!==j.width||canvas.height!==j.height){canvas.width=j.width;canvas.height=j.height;}ctx.fillStyle='#e5ebf3';ctx.fillRect(0,0,j.width,j.height);if(sourceImage)ctx.drawImage(sourceImage,0,0);const epoch=selectionEpoch;
  if(j.status==='COMPLETED'&&!completedImage&&!completedRequest){
    for(const controller of pendingTiles.values())controller.abort();pendingTiles.clear();
    const controller=new AbortController();completedRequest=controller;
    api(`/api/result?job=${j.id}`,{signal:controller.signal}).then(r=>r.blob()).then(blob=>createImageBitmap(blob)).then(bitmap=>{
      if(epoch!==selectionEpoch){bitmap.close();return;}
      completedImage=bitmap;for(const tile of tileImages.values())tile.close();tileImages.clear();drawImage();
    }).catch(e=>{if(e.name!=='AbortError'&&epoch===selectionEpoch)notice(e.message);}).finally(()=>{if(epoch===selectionEpoch)completedRequest=null;});
  }
  if(completedImage)ctx.drawImage(completedImage,0,0);
  for(const t of j.tiles){const im=tileImages.get(t.id);if(im&&!completedImage)ctx.drawImage(im,t.x,t.y,t.w,t.h);else if(j.status!=='COMPLETED'&&t.state==='COMPLETED'&&!pendingTiles.has(t.id)&&pendingTiles.size<6){
    const controller=new AbortController();pendingTiles.set(t.id,controller);api(`/api/tile?job=${j.id}&tile=${t.id}`,{signal:controller.signal}).then(r=>r.blob()).then(blob=>createImageBitmap(blob)).then(bitmap=>{if(epoch===selectionEpoch&&currentJob()?.status!=='COMPLETED'){tileImages.set(t.id,bitmap);drawImage();}else bitmap.close();}).catch(e=>{if(e.name!=='AbortError'&&epoch===selectionEpoch)notice(e.message);}).finally(()=>{if(epoch===selectionEpoch)pendingTiles.delete(t.id);});
  }
    const dense=j.tiles.length>100, selectedTile=t.id===tileId;
    if(t.state!=='COMPLETED'){ctx.fillStyle=t.state==='RUNNING'?'#245bcc55':'#eef3fa99';ctx.fillRect(t.x,t.y,t.w,t.h);}
    ctx.strokeStyle=selectedTile?'#172d4c':t.state==='RUNNING'?'#245bcc':t.state==='COMPLETED'?(dense?'rgba(19,125,103,0.28)':'#137d67'):'#b5c5da';
    ctx.lineWidth=selectedTile?3:1;ctx.strokeRect(t.x+1,t.y+1,t.w-2,t.h-2);
    const active=t.attempts.filter(a=>a.outcome==='RUNNING');
    if(!dense||selectedTile||active.length||t.retries){
      ctx.font=`${Math.max(10,Math.min(14,t.w/8))}px sans-serif`;
      const label=`#${t.id}${active.length?' PID '+active.map(a=>a.pid).join(','):''}`;
      const maxLabelW=Math.max(0,t.w-(t.retries?30:12)), textW=Math.min(maxLabelW,ctx.measureText(label).width);
      if(textW>4){ctx.fillStyle='rgba(255,255,255,0.86)';ctx.fillRect(t.x+4,t.y+4,textW+6,17);ctx.fillStyle='#172d4c';ctx.fillText(label,t.x+7,t.y+17,maxLabelW);}
    }
    if(t.retries){ctx.font=`${Math.max(10,Math.min(14,t.w/8))}px sans-serif`;ctx.fillStyle='#b85c17';ctx.fillRect(t.x+t.w-24,t.y+3,21,18);ctx.fillStyle='white';ctx.fillText(`R${t.retries}`,t.x+t.w-22,t.y+16,19);}
  }
}
function renderHistory(){
  const t=currentJob()?.tiles[tileId],root=$('history');root.replaceChildren();
  if(!t){root.append(element('p','选择图块以查看执行历史。'));return;}
  root.append(element('p',`图块 #${t.id} · ${t.w}×${t.h} · ${t.state} · 重试 ${t.retries} 次`));
  for(const a of t.attempts){
    const entry=element('div',undefined,`attempt ${a.outcome==='COMMITTED'?'committed':a.outcome==='RUNNING'?'':'failed'}`);
    entry.append(element('strong',`Attempt ${a.id} · PID ${a.pid}`),element('p',a.outcome),
      element('p',`派发 ${recordTime(a.start)}`),element('p',a.end?`结束 ${recordTime(a.end)}`:'结束时刻未记录'),element('p',recordDuration(a)));
    if(a.start_boot_id)entry.append(element('p',`系统启动 ${a.start_boot_id.slice(0,8)}`));
    root.append(entry);
  }
  if(!t.attempts.length)root.append(element('p','等待派发。'));
}
function renderWorkers(){const root=$('workers');root.replaceChildren();for(const w of snapshot.workers){const box=element('div',undefined,'worker');box.append(element('strong',`PID ${w.pid}`),element('span',`${w.state}${w.job?` · J${w.job}/T${w.tile}`:''}`));if(snapshot.admin){const kill=element('button','终止','danger');kill.disabled=!!snapshot.fs.needs_remount||w.state!=='BUSY';kill.onclick=async()=>{try{await api(`/api/kill?pid=${w.pid}`,{method:'POST',body:''});notice(`已向 PID ${w.pid} 发送 SIGKILL，等待服务端回收和重派。`);}catch(e){notice(e.message);}};box.append(kill);}root.append(box);}if(!snapshot.workers.length)root.append(element('p','当前没有处理本人作业的工作进程。'));}
function renderQueues(){for(const [priority,id]of[['high','high-queue'],['normal','normal-queue']]){const root=$(id);root.replaceChildren();const queue=snapshot.queue.filter(t=>t.priority===priority);for(const t of queue.slice(0,80))root.append(element('span',`J${t.job}/T${t.tile}`,priority));if(!queue.length)root.append(element('p','队列为空'));if(queue.length>80)root.append(element('span',`还有 ${queue.length-80} 块`));}}
function drawTimeline(){
  const canvas=$('timeline'),ctx=canvas.getContext('2d');let records=[];
  for(const j of snapshot.jobs)for(const t of j.tiles)for(const a of t.attempts){
    if(!a.start)continue;
    const running=a.outcome==='RUNNING'&&a.start_boot_id===snapshot.boot_id;
    const plotEnd=a.end>=a.start?a.end:running?snapshot.now:a.start;
    records.push({...a,plotEnd,job:j.id,tile:t.id,high:j.priority==='high'});
  }
  const active=snapshot.jobs.some(j=>j.status==='RUNNING'),end=active||!records.length?snapshot.now:records.reduce((m,a)=>Math.max(m,a.plotEnd),0)+250;
  const recent=records.filter(a=>a.plotEnd>=Math.max(0,end-20000)&&a.start<=end);
  const minStart=recent.length?recent.reduce((m,a)=>Math.min(m,a.start),end):end-20000;
  const span=recent.length?Math.min(20000,Math.max(3000,end-minStart+300)):20000, start=Math.max(0,end-span);
  records=recent;
  const pids=[...new Set([...snapshot.workers.map(w=>w.pid),...records.map(a=>a.pid)])].slice(-16);
  canvas.height=Math.max(180,45+pids.length*32);ctx.clearRect(0,0,canvas.width,canvas.height);ctx.font='12px sans-serif';
  for(let i=0;i<=4;i++){const x=90+i*220,sec=-(span/1000)*(4-i)/4;ctx.strokeStyle='#e1e8f2';ctx.beginPath();ctx.moveTo(x,25);ctx.lineTo(x,canvas.height);ctx.stroke();ctx.fillStyle='#677e9d';ctx.fillText(i===4?'0s':`${sec.toFixed(1)}s`,x,17);}
  pids.forEach((pid,i)=>{const y=40+i*32;ctx.fillStyle='#566c88';ctx.fillText(`PID ${pid}`,0,y+12);for(const a of records.filter(r=>r.pid===pid)){
    const x=90+Math.max(0,a.start-start)/span*880,w=Math.max(3,(Math.min(end,a.plotEnd)-Math.max(a.start,start))/span*880);
    ctx.fillStyle=a.outcome!=='COMMITTED'&&a.outcome!=='RUNNING'?'#b85c17':a.high?'#c58b25':'#245bcc';ctx.fillRect(x,y,w,20);
    if(w>48){ctx.fillStyle='white';ctx.fillText(`J${a.job}/T${a.tile}`,x+4,y+14,w-6);}
  }});
}
function renderEvents(){const root=$('events');root.replaceChildren();for(const e of snapshot.events.slice(-50).reverse()){const row=element('div',undefined,`event ${/EXIT|REQUEUED|FAILED/.test(e.action)?'failure':''}`);row.append(element('time',recordTime(e.time)),element('span',`${e.action}${e.job?` · J${e.job}/T${e.tile} · A${e.attempt} · PID ${e.pid}`:''}`));root.append(row);}}
async function refresh(){const epoch=authEpoch;try{if(token){const state=await(await api('/api/state')).json();if(epoch!==authEpoch)return;snapshot=state;if(selected&&!currentJob()){selected=null;clearImages();}if(!selected&&snapshot.jobs.length)await selectJob(snapshot.jobs.at(-1).id);render();}}catch(e){if(epoch!==authEpoch)return;$('connection').textContent='连接中断';$('connection').className='';notice(e.message);}finally{setTimeout(refresh,450);}}
$('username').onchange=()=>{$('password').value=$('username').value+'123';};
$('login-form').onsubmit=async event=>{event.preventDefault();try{
  const response=await api('/api/login',{method:'POST',body:new URLSearchParams({user:$('username').value,password:$('password').value})});const result=await response.json();
  const epoch=++authEpoch;token=result.token;sessionStorage.setItem('tilelab-token',token);snapshot=null;selected=null;controlsReady=false;clearImages();
  const state=await(await api('/api/state')).json();if(epoch!==authEpoch)return;snapshot=state;
  if(snapshot.jobs.length)await selectJob(snapshot.jobs.at(-1).id);if(epoch!==authEpoch)return;
  render();$('login').close();$('login-error').textContent='';notice('');
}catch(e){$('login-error').textContent=e.message;}};
$('account').onclick=showLogin;
$('sample').onclick=()=>{const width=769,height=513,pixels=new Uint8Array(width*height*3);for(let y=0;y<height;y++)for(let x=0;x<width;x++){const i=(y*width+x)*3;pixels[i]=Math.floor(x/width*255);pixels[i+1]=Math.floor(y/height*255);pixels[i+2]=(Math.floor(x/32)+Math.floor(y/32))%2?225:35;}uploadBytes=new Blob([`P6\n${width} ${height}\n255\n`,pixels]);$('file-name').textContent=`示例图 ${width} × ${height}，包含跨块边界纹理。`;notice('示例图已准备，可选择算子和优先级后提交。');};
$('file').onchange=async()=>{const file=$('file').files[0];if(!file)return;uploadBytes=null;try{if(/\.(ppm|bmp|png|jpe?g)$/i.test(file.name))uploadBytes=file;else{const im=await createImageBitmap(file);if(im.width>8192||im.height>8192||im.width*im.height>24*1024*1024){im.close();throw new Error('图片超出 8192 边长或 24M 像素限制。');}const canvas=document.createElement('canvas');canvas.width=im.width;canvas.height=im.height;const ctx=canvas.getContext('2d');ctx.drawImage(im,0,0);const rgba=ctx.getImageData(0,0,im.width,im.height).data,rgb=new Uint8Array(im.width*im.height*3);for(let i=0,j=0;i<rgba.length;i+=4){rgb[j++]=rgba[i];rgb[j++]=rgba[i+1];rgb[j++]=rgba[i+2];}uploadBytes=new Blob([`P6\n${im.width} ${im.height}\n255\n`,rgb]);im.close();}$('file-name').textContent=file.name;}catch(e){notice(e.message);}};
$('upload').onsubmit=async event=>{event.preventDefault();if(!uploadBytes){notice('请先选择图片或生成示例图。');return;}const epoch=authEpoch;submitting=true;$('submit').disabled=true;try{
  const result=await(await api(`/api/jobs?op=${$('operation').value}&priority=${$('priority').value}`,{method:'POST',body:uploadBytes})).json();if(epoch!==authEpoch)return;
  const state=await(await api('/api/state')).json();if(epoch!==authEpoch)return;
  snapshot=state;selected=result.job;clearImages();notice(`作业 ${result.job} 已提交。`);await selectJob(result.job);
}catch(e){if(epoch===authEpoch)notice(e.message);}finally{submitting=false;$('submit').disabled=!!snapshot?.fs.needs_remount;}};
$('tile-select').onchange=()=>{tileId=Number($('tile-select').value);drawImage();renderHistory();};
$('image').onclick=event=>{const j=currentJob();if(!j)return;const r=$('image').getBoundingClientRect(),x=(event.clientX-r.left)/r.width*j.width,y=(event.clientY-r.top)/r.height*j.height;const t=j.tiles.find(t=>x>=t.x&&x<t.x+t.w&&y>=t.y&&y<t.y+t.h);if(t){tileId=t.id;$('tile-select').value=tileId;drawImage();renderHistory();}};
$('download').onclick=async()=>{try{const blob=await(await api(`/api/result?job=${selected}`)).blob(),url=URL.createObjectURL(blob),link=element('a');link.href=url;link.download=`job_${selected}.bmp`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){notice(e.message);}};
$('delete-job').onclick=async()=>{
  const j=currentJob();if(!j||!confirm(`删除作业 ${j.id} 的原图、图块、结果和历史？已有备份仍可恢复这些数据。`))return;
  try{await api(`/api/jobs/delete?job=${j.id}`,{method:'POST',body:''});selected=null;clearImages();diskState=null;$('disk').getContext('2d').clearRect(0,0,$('disk').width,$('disk').height);$('disk-file').replaceChildren();$('inode-detail').textContent='';snapshot=await(await api('/api/state')).json();render();notice(`作业 ${j.id} 已删除并回收空间。`);}catch(e){notice(e.message);}
};
$('delay').oninput=()=>{$('delay-value').textContent=$('delay').value+' ms';};
$('apply-config').onclick=async()=>{try{await api(`/api/config?policy=${$('policy').value}&delay=${$('delay').value}&cache=${$('cache').value}&aging_ms=${$('aging').value}`,{method:'POST',body:''});notice('配置已应用，正在运行的图块继续执行。');}catch(e){notice(e.message);}};
for(const id of ['backup','restore'])$(id).onclick=async()=>{try{await api(`/api/${id}`,{method:'POST',body:''});if(id==='restore'){selected=null;clearImages();}notice(id==='backup'?'已创建一致性磁盘备份。':'备份已恢复，历史作业已重新读取。');}catch(e){notice(e.message);}};
$('fsck').onclick=async()=>{try{$('fs-report').textContent=JSON.stringify(await(await api('/api/fs/check')).json(),null,2);}catch(e){notice(e.message);}};
function drawDisk(){
  if(!diskState)return;
  const file=diskState.files[Number($('disk-file').value)],inode=file?.inode;
  const canvas=$('disk'),ctx=canvas.getContext('2d'),cols=256,cell=4;
  canvas.height=Math.ceil(diskState.blocks.length/cols)*cell;
  const colors=['#ffffff','#172d4c','#486a9e','#245bcc','#c7d9f5','#6cbaa6'];let highlighted=0;
  diskState.blocks.forEach((b,i)=>{const x=i%cols*cell,y=Math.floor(i/cols)*cell,chosen=inode!==undefined&&b[1]===inode;
    ctx.fillStyle=chosen?'#e4ac28':colors[b[0]];ctx.fillRect(x,y,cell,cell);
    if(chosen){++highlighted;ctx.strokeStyle='#9c3c16';ctx.lineWidth=1;ctx.strokeRect(x+.5,y+.5,cell-1,cell-1);}
    else if(b[2]){ctx.strokeStyle='#b85c17';ctx.lineWidth=1;ctx.strokeRect(x+.5,y+.5,cell-1,cell-1);}
  });
  $('disk-info').textContent=`${diskState.blocks.length} 个物理块，每块 ${diskState.block_size} B；数据区从块 ${diskState.data_start} 开始。${file?` 已高亮 ${file.path} 的 ${highlighted} 个物理块。`:''}`;
  $('inode-detail').textContent=file?JSON.stringify(file,null,2):'选择文件以高亮其 inode 指向的物理块。';
}
$('xray').onclick=async()=>{try{diskState=await(await api('/api/fs/xray')).json();const overview=element('option','全部文件');overview.value=-1;$('disk-file').replaceChildren(overview,...diskState.files.map((f,i)=>{const o=element('option',f.path);o.value=i;return o;}));drawDisk();}catch(e){notice(e.message);}};
$('disk-file').onchange=drawDisk;
if(localPreview){
  $('connection').textContent='本地页面预览';$('account').disabled=true;
  $('local-preview').oncancel=e=>e.preventDefault();$('local-preview').showModal();
}else{if(!token)showLogin();refresh();}
