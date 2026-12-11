'use strict';
(() => {
  const by=id=>document.getElementById(id);
  const policyNames={priority:'静态优先级',fcfs:'FCFS',aging:'优先级老化',fair:'3:1 加权公平'};
  let state=null,formUser=null,pendingTarget=null;
  const write=(id,value)=>{by(id).textContent=value;};
  const number=id=>Number(by('launch-'+id).value);
  const quotePS=value=>"'"+value.replace(/'/g,"''")+"'";
  const quoteSh=value=>"'"+value.replace(/'/g,"'\\''")+"'";

  function buildCommand(){
    const form=by('runtime-settings');
    const invalid=Array.from(form.querySelectorAll('.runtime-fields input')).find(input=>!input.validity.valid);
    let error=invalid?'请检查 '+invalid.closest('label').childNodes[0].textContent.trim()+' 的范围或必填值。':'';
    const disk=by('launch-disk').value.trim(),web=by('launch-web').value.trim();
    if(!error&&(!disk||!web||/[\r\n\0]/.test(disk+web)))error='磁盘与网页路径不能为空，也不能包含换行。';
    if(!error&&number('timeout')<=number('delay')+100)error='超时阈值必须比演示延时大超过 100 ms。';
    const ipc=by('launch-ipc').value,policy=by('launch-policy').value;
    if(!['socket','shm'].includes(ipc)||!Object.hasOwn(policyNames,policy))error='请选择有效的 IPC 和调度策略。';
    write('launch-error',error);by('copy-launch').disabled=!!error;
    write('launch-effective',`当前草稿每批最多提交 ${Math.min(number('group'),number('workers'))||'—'} 个图块（受进程数限制），等待上限 ${number('wait')} ms。`);
    if(error){by('launch-command').value='';return false;}
    const speculative=by('launch-speculative').checked;
    const ps=['.\\start.ps1','-Port',number('port'),'-Disk',quotePS(disk),'-DiskMB',number('size'),'-Web',quotePS(web),'-Ipc',ipc,'-Workers',number('workers'),'-Timeout',number('timeout'),'-GroupTiles',number('group'),'-CommitWait',number('wait'),'-Policy',policy,'-Aging',number('aging'),'-Delay',number('delay'),'-Cache',number('cache')];
    if(!speculative)ps.push('-NoSpeculative');
    const sh=['./build/oslab','--port',number('port'),'--disk',quoteSh(disk.replace(/\\/g,'/')),'--disk-mb',number('size'),'--web',quoteSh(web.replace(/\\/g,'/')),'--ipc',ipc,'--workers',number('workers'),'--timeout',number('timeout'),'--group-tiles',number('group'),'--commit-wait-ms',number('wait'),'--policy',policy,'--aging-ms',number('aging'),'--delay',number('delay'),'--cache',number('cache')];
    if(speculative)sh.push('--speculative');
    const command=(by('launch-shell').value==='linux'?sh:ps).join(' ');
    if(command!==by('launch-command').value)write('launch-message','启动草稿已更改。复制新命令后，先停止当前服务，再执行命令使其生效。');
    by('launch-command').value=command;
    return true;
  }

  function resetForm(){
    if(!state)return;
    const values={ipc:state.ipc,workers:state.worker_count??(state.admin?state.workers.length:4),timeout:state.timeout,group:state.group_tiles,wait:state.commit_wait_ms,policy:state.policy,aging:state.aging_ms,delay:state.delay,cache:state.fs.cache,port:state.port??(Number(location.port)||8080),size:state.fs.total*4096/1048576,disk:state.disk_path??'state/disk.img',web:state.web_root??'web'};
    for(const [id,value]of Object.entries(values))by('launch-'+id).value=value;
    by('launch-speculative').checked=state.speculative??true;
    formUser=state.user;buildCommand();
    write('launch-message','已读取当前配置。修改草稿后，先在服务终端按 Ctrl+C，再执行生成的启动命令；重启后重新登录。');
  }

  function reveal(target){
    const tab=document.querySelector(`[role="tab"][aria-controls="${target}"]`);
    if(!tab)return;
    selectTab(tab);
    if(!by('admin').open)by('admin').showModal();
    document.body.classList.add('console-open');
    tab.focus();
  }
  function selectTab(tab){
    document.querySelectorAll('.console-tabs [role="tab"]').forEach(item=>{
      const active=item===tab;
      item.setAttribute('aria-selected',String(active));item.tabIndex=active?0:-1;
      by(item.getAttribute('aria-controls')).hidden=!active;
    });
    document.querySelector('.console-panels').scrollTop=0;
  }
  function closeConsole(){
    if(by('admin').open)by('admin').close();
  }
  function update(next){
    state=next;
    const workers=state.worker_count??(state.admin?state.workers.length:null);
    write('current-ipc',state.ipc==='shm'?'共享内存 shm':'Socket');
    write('current-workers',workers===null?'后台尚未上报':workers+' 个');
    write('current-timeout',state.timeout+' ms');
    write('current-group',state.group_tiles+' 块上限 / '+state.commit_wait_ms+' ms');
    write('current-speculative',state.speculative===undefined?'后台尚未上报':state.speculative?'开启':'关闭');
    write('current-cache',state.fs.cache+' 块');
    write('runtime-role',`${policyNames[state.policy]} · ${state.admin?'管理员':'普通用户'}`);
    write('runtime-access',state.admin?'修改后点击应用，当前图块继续运行。':'管理员登录后可调整服务设置。');
    write('counter-transactions',state.fs.transactions);
    write('counter-journal',state.fs.journal_records);
    write('counter-sync',state.fs.sync_calls);
    write('counter-batches',state.result_batches+' / '+state.max_result_batch+' 块');
    const total=state.fs.hits+state.fs.misses,rate=total?(state.fs.hits/total*100).toFixed(1)+'%':'尚无读取';
    write('counter-cache',`${state.fs.hits} / ${state.fs.misses}（${rate}）`);
    write('counter-space',state.fs.free+' 块 / '+state.fs.inodes);
    write('counter-reserve',state.fs.reserve+' 块');
    write('counter-dirty',state.fs.cache_dirty+' 块');
    write('counter-free-cache',state.fs.cache_free+' 块');
    if(state.admin&&formUser!==state.user)resetForm();
    if(!state.admin){formUser=null;closeConsole();}
    if(pendingTarget&&state.admin){const target=pendingTarget;pendingTarget=null;requestAnimationFrame(()=>reveal(target));}
  }

  document.querySelectorAll('[data-admin-target]').forEach(button=>button.addEventListener('click',()=>{
    const target=button.dataset.adminTarget;
    if(state?.admin){reveal(target);return;}
    pendingTarget=target;by('username').value='admin';by('password').value='admin123';showLogin();
  }));
  const tabs=Array.from(document.querySelectorAll('.console-tabs [role="tab"]'));
  tabs.forEach(tab=>{
    tab.addEventListener('click',()=>selectTab(tab));
    tab.addEventListener('keydown',event=>{
      let index=tabs.indexOf(tab);
      if(event.key==='ArrowRight')index=(index+1)%tabs.length;
      else if(event.key==='ArrowLeft')index=(index+tabs.length-1)%tabs.length;
      else if(event.key==='Home')index=0;
      else if(event.key==='End')index=tabs.length-1;
      else return;
      event.preventDefault();selectTab(tabs[index]);tabs[index].focus();
    });
  });
  by('console-close').addEventListener('click',closeConsole);
  by('admin').addEventListener('close',()=>{
    document.body.classList.remove('console-open');
    by('console-feedback').hidden=true;by('console-feedback').textContent='';
  });
  by('admin').addEventListener('click',event=>{
    const rect=by('admin').getBoundingClientRect();
    if(event.target===by('admin')&&(event.clientX<rect.left||event.clientX>rect.right||event.clientY<rect.top||event.clientY>rect.bottom))closeConsole();
  });
  by('account').addEventListener('click',closeConsole,true);
  new MutationObserver(()=>{if(by('login').open)closeConsole();}).observe(by('login'),{attributes:true,attributeFilter:['open']});
  new MutationObserver(()=>{
    if(!by('admin').open)return;
    write('console-feedback',by('notice').textContent);
    by('console-feedback').hidden=!by('notice').textContent;
  }).observe(by('notice'),{childList:true,characterData:true,subtree:true});
  by('fsck').addEventListener('click',()=>{by('fs-result').open=true;});
  by('runtime-settings').addEventListener('invalid',event=>{
    const disclosure=event.target.closest('details');if(disclosure)disclosure.open=true;
  },true);
  by('runtime-settings').addEventListener('input',buildCommand);
  by('runtime-settings').addEventListener('change',buildCommand);
  by('runtime-settings').addEventListener('submit',event=>event.preventDefault());
  by('runtime-reset').addEventListener('click',resetForm);
  by('copy-launch').addEventListener('click',async()=>{
    if(!by('runtime-settings').reportValidity()||!buildCommand())return;
    try{
      await navigator.clipboard.writeText(by('launch-command').value);
      write('launch-message','启动命令已复制。先停止当前服务，再在项目 code 目录执行；重启后生效。');
    }catch{
      by('command-preview').open=true;
      by('launch-command').focus();by('launch-command').select();
      write('launch-message','浏览器未允许自动复制，命令已选中，请按 Ctrl+C。');
    }
  });
  window.addEventListener('tilelab-state',event=>update(event.detail));
  if(typeof snapshot!=='undefined'&&snapshot)update(snapshot);
})();
