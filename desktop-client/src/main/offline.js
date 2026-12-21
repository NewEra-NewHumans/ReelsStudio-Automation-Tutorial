'use strict';
/** v0.2.0 主进程离线模块：本地任务、模型管理、交接包、导入更新包。
 * 隐私硬规则：媒体文件永不进交接包/同步；本地任务素材只存本机路径引用，不复制不上传。 */
const fs=require('fs');const path=require('path');const crypto=require('crypto');const https=require('https');
const {createZip,readZipFile,sha256}=require('../lib/zip');
const offlineLib=require('../lib/offline');
const {atomicWriteFile,runCommand}=require('./util');
const {createRuntimes}=require('./runtimes');

function sha256File(file){return new Promise((resolve,reject)=>{const h=crypto.createHash('sha256');
 const s=fs.createReadStream(file);s.on('data',d=>h.update(d));s.on('end',()=>resolve(h.digest('hex')));s.on('error',reject);});}

function createOffline(ctx){
 // ctx:{userDataDir,engineDir,version,emitLog,checkEnvFn}
 const tasksFile=path.join(ctx.userDataDir,'local-tasks.json');
 const modelsDir=path.join(ctx.userDataDir,'models');
 const handoffDir=path.join(ctx.userDataDir,'handoff');
 const runtimes=createRuntimes({userDataDir:ctx.userDataDir,emitLog:ctx.emitLog,platform:ctx.platform,arch:ctx.arch,
   bundledRuntimesDir:ctx.bundledRuntimesDir});
 function readTasks(){try{const d=JSON.parse(fs.readFileSync(tasksFile,'utf8'));return Array.isArray(d)?d:[];}catch(_){return[];}}
 function writeTasks(list){atomicWriteFile(tasksFile,JSON.stringify(list,null,2)+'\n');}
 function listLocalTasks(){return readTasks();}
 function createLocalTask(input){
   const v=offlineLib.validateLocalTask(input);
   const task={id:'local-'+Date.now().toString(36)+'-'+crypto.randomBytes(3).toString('hex'),
     ...v,status:'draft',createdAt:new Date().toISOString(),updatedAt:new Date().toISOString(),result:null};
   const list=[task,...readTasks()].slice(0,200);writeTasks(list);return task;
 }
 function getTask(id){const t=readTasks().find(x=>x.id===id);if(!t)throw new Error('本地任务不存在');return t;}
 function updateTask(id,patch){const list=readTasks();const i=list.findIndex(x=>x.id===id);
   if(i<0)throw new Error('本地任务不存在');list[i]={...list[i],...patch,updatedAt:new Date().toISOString()};
   writeTasks(list);return list[i];}

 async function runLocalTask(id){
   const task=getTask(id);
   const env=await ctx.checkEnvFn(false);
   if(!env.python.ok)throw new Error('未找到 Python 3，无法运行本地流程。请先安装 Python 3。');
   const workDir=path.join(ctx.userDataDir,'local-tasks',task.id);
   fs.mkdirSync(workDir,{recursive:true});
   const steps=[];
   const runPy=async(label,script,args)=>{
     const scriptPath=path.join(ctx.engineDir,'scripts',script);
     if(!fs.existsSync(scriptPath)){steps.push({label,ok:false,note:'脚本缺失 '+script});return null;}
     ctx.emitLog('local',`本地任务 ${task.id}：${label} …`);
     const r=await runCommand({cmd:env.python.cmd,args:env.python.prefixArgs.concat(['-X','utf8',scriptPath],args),
       cwd:ctx.engineDir,env:offlineEnv(),onLine:l=>ctx.emitLog('local',l)});
     steps.push({label,ok:r.exitCode===0,exitCode:r.exitCode,tail:(r.tail||'').slice(-1500)});
     return r;
   };
   // 文案落本地任务目录（纯文本），供 Stage B/字幕使用
   const scriptFile=path.join(workDir,'script.txt');
   if(task.script)fs.writeFileSync(scriptFile,task.script,'utf8');
   const media=task.materials.filter(m=>fs.existsSync(m));
   const missing=task.materials.filter(m=>!fs.existsSync(m));
   if(missing.length)steps.push({label:'素材检查',ok:false,note:'本机找不到素材（未联网获取）：'+missing.map(offlineLib.redactLocalPath).join('、')});
   if(task.line==='prayer'){
     if(task.script)await runPy('祷告词断行','prayer_line_srt.py',['--script',scriptFile,'--project-dir',workDir]);
     else steps.push({label:'祷告词断行',ok:false,note:'缺文案，未运行'});
   }else{
     // A0 本地降噪（媒体只在本机读写）
     for(const m of media.slice(0,20)){
       if(/\.(mp3|wav|m4a|aac|flac|ogg|mp4|mov|mkv|webm)$/i.test(m)){
         const out=path.join(workDir,path.basename(m).replace(/\.[^.]+$/,'')+'-denoised.wav');
         await runPy('A0 本地降噪 '+offlineLib.redactLocalPath(m),'local_denoise.py',
           ['--input',m,'--out',out,'--model-dir',modelsDir,'--runtime-dir',runtimes.runtimesDir]);
       }
     }
     // Stage B 本地语义填表（本地 LLM 或规则草稿，明确标注）
     if(task.script){
       const cuesFile=path.join(workDir,'cues.json');
       const lines=task.script.split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
       fs.writeFileSync(cuesFile,JSON.stringify(lines.map((text,i)=>({index:i+1,text,start_sec:i*3,end_sec:i*3+3})),null,2),'utf8');
       await runPy('Stage B 本地语义填表','local_stage_b.py',
         ['--cues',cuesFile,'--out-dir',path.join(workDir,'stage-b'),'--video-id',task.id,'--model-dir',modelsDir,
          '--runtime-dir',runtimes.runtimesDir,'--lang',task.language||'my']);
       // 字幕断行（目标语种规则；菲律宾语 Tagalog 按词断行）
       await runPy('字幕断行','burmese_linebreak.py',['--input',scriptFile,'--lang',task.language||'my']);
       // 本地 ASR 核对（有音频素材时；缺运行时明确标注待安装，不联网）
       const audio=media.find(m=>/\.(mp3|wav|m4a|aac|flac|ogg)$/i.test(m));
       if(audio)await runPy('A2 本地 ASR 核对','local_asr_check.py',
         ['--audio',audio,'--script',scriptFile,'--model-dir',modelsDir,'--runtime-dir',runtimes.runtimesDir,
          ...(runtimes.bundledRuntimesDir?['--bundled-runtime-dir',runtimes.bundledRuntimesDir]:[]),
          '--lang',offlineLib.asrLanguageCode(task.language||'my'),'--out-json',path.join(workDir,'asr-check.json')]);
     }else steps.push({label:'Stage B',ok:false,note:'缺文案，未运行'});
   }
   const ok=steps.length>0&&steps.every(s=>s.ok);
   const result={ok,workDir,steps,finishedAt:new Date().toISOString(),
     note:'全部本地处理：媒体未上传 Muse/云端；需人工复核的步骤见 steps。'};
   updateTask(id,{status:ok?'done':'needs-review',result});
   return result;
 }
 function offlineEnv(){
   const env={...process.env,PYTHONUTF8:'1',PYTHONIOENCODING:'utf-8',REELS_OFFLINE:'1',
     BURMESE_ASR_NO_AUTO_GEMINI:'1',HARNESS_NO_SELF_UPDATE:'1',MUSE_NO_AUTO_WATCH:'1'};
   for(const k of ['PYTHONPATH','PYTHONSTARTUP','PYTHONHOME','PYTHONEXECUTABLE','MUSE_HARNESS_TOKEN','GEMINI_API_KEY','GOOGLE_API_KEY'])delete env[k];
   return env;
 }

 // ---------- 模型管理 ----------
 async function listModels(){
   const out=[];
   for(const m of offlineLib.MODEL_CATALOG){
     const files=[];
     for(const f of m.files){
       const p=path.join(modelsDir,f.name);
       let installed=false,sizeOk=false,shaOk=null;
       try{const st=fs.statSync(p);installed=true;sizeOk=st.size===f.size;
         if(sizeOk)shaOk=(await sha256File(p))===f.sha256;}catch(_){}
       files.push({name:f.name,size:f.size,sha256:f.sha256,url:f.url,installed,sizeOk,shaOk});
     }
     out.push({id:m.id,group:m.group,name:m.name,source:m.source,hardware:m.hardware,runtime:m.runtime,
       license:m.license,licenseWarning:m.licenseWarning||null,files,installed:files.every(f=>f.installed&&f.sizeOk&&f.shaOk===true),
       totalSize:m.files.reduce((a,f)=>a+f.size,0)});
   }
   return {modelsDir,models:out,runtimes:runtimes.listRuntimes(),note:'模型与运行时只需联网下载一次（点下载时），之后完全离线；下载后校验 SHA256，不符即删除。离线时可导入本地运行时包。macOS 的 whisper-cli 已随包内置，离线可直接用（模型仍需已下载/导入）。'};
 }
 function downloadHttps(url,dest,expectedSize){
   return new Promise((resolve,reject)=>{
     const go=(u,redirects)=>{
       if(redirects>5)return reject(new Error('模型下载重定向过多'));
       let parsed;try{parsed=new URL(u);}catch(_){return reject(new Error('模型下载地址不合法'));}
       if(parsed.protocol!=='https:')return reject(new Error('模型只允许 https 下载'));
       const req=https.get(parsed,{headers:{'User-Agent':'ReelsStudio-Desktop'}},res=>{
         if([301,302,303,307,308].includes(res.statusCode)&&res.headers.location){
           res.resume();return go(new URL(res.headers.location,parsed).toString(),redirects+1);}
         if(res.statusCode!==200){res.resume();return reject(new Error(`模型下载失败 HTTP ${res.statusCode}`));}
         fs.mkdirSync(path.dirname(dest),{recursive:true});
         const tmp=dest+'.part';const ws=fs.createWriteStream(tmp);let got=0;
         res.on('data',d=>{got+=d.length;if(expectedSize&&got>expectedSize*1.05){req.destroy(new Error('模型下载体积异常，已中止'));}});
         res.pipe(ws);ws.on('finish',()=>ws.close(()=>{fs.renameSync(tmp,dest);resolve(got);}));
         ws.on('error',reject);res.on('error',reject);
       });
       req.on('error',reject);req.setTimeout(60000,()=>req.destroy(new Error('模型下载超时')));
     };go(url,0);
   });
 }
 async function downloadModel(id){
   const m=offlineLib.MODEL_CATALOG.find(x=>x.id===id);
   if(!m)throw new Error('未知模型');
   ctx.emitLog('model',`开始下载模型 ${m.name}（仅此次联网，之后离线）…`);
   for(const f of m.files){
     const dest=path.join(modelsDir,f.name);
     if(fs.existsSync(dest)&&fs.statSync(dest).size===f.size&&(await sha256File(dest))===f.sha256){
       ctx.emitLog('model',`已安装且校验通过，跳过：${f.name}`);continue;}
     await downloadHttps(f.url,dest,f.size);
     const actual=await sha256File(dest);
     if(actual!==f.sha256){try{fs.unlinkSync(dest);}catch(_){}
       throw new Error(`模型 SHA256 校验失败已删除：${f.name}`);}
     ctx.emitLog('model',`下载并校验通过：${f.name}`);
   }
   return listModels();
 }
 function deleteModel(id){
   const m=offlineLib.MODEL_CATALOG.find(x=>x.id===id);if(!m)throw new Error('未知模型');
   for(const f of m.files){const p=path.join(modelsDir,f.name);
     // 只删 modelsDir 内文件
     const real=path.resolve(p);if(!real.startsWith(path.resolve(modelsDir)+path.sep))throw new Error('模型路径越界');
     try{fs.unlinkSync(real);}catch(_){}}
   return {ok:true};
 }

 // ---------- 交接包（媒体拦截） ----------
 function exportHandoff({taskId,includeScript=true,extraTextFiles=[]}={}){
   const task=getTask(taskId);
   const entries=[];
   const readme=[
     '# ReelsStudio 离线交接包','',
     '隐私边界：自媒体素材仅本地处理，不上传 Muse/云端。本包不含任何视频/音频/图片媒体，',
     '只含任务说明与下方列明的纯文本。真正的 Muse 是云端服务，需联网时再交给它处理文本部分。','',
     `- 任务：${task.title}`,`- 线：${task.line}`,`- 目标语种：${task.language||'my'}（language=${task.language||'my'}；工作台服务端下拉若未更新可能不认 fil，本地任务仍可离线跑）`,`- 素材（仅文件名，媒体留在本机）：${task.materials.map(offlineLib.redactLocalPath).join('、')||'无'}`,'',
   ].join('\n');
   entries.push({name:'README-handoff.md',data:Buffer.from(readme,'utf8')});
   if(includeScript&&task.script)entries.push({name:'script.txt',data:Buffer.from(task.script,'utf8')});
   for(const f of extraTextFiles||[]){
     // 用户逐项确认的纯文本文件：仍过媒体拦截
     const base=path.basename(String(f));
     const audit=offlineLib.auditHandoffEntries([base]);
     if(!audit.ok)throw new Error('交接包拦截：'+audit.blocked.map(b=>`${b.name}（${b.reason}）`).join('；'));
     if(!path.isAbsolute(String(f))||!fs.existsSync(f))throw new Error('交接文本文件不存在：'+base);
     entries.push({name:base,data:fs.readFileSync(f)});
   }
   const audit=offlineLib.auditHandoffEntries(entries.map(e=>e.name));
   if(!audit.ok)throw new Error('交接包拦截：'+audit.blocked.map(b=>b.name).join('、'));
   const manifest={format:'reelsstudio-handoff-v1',kind:'handoff',appVersion:ctx.version,
     createdAt:new Date().toISOString(),task:offlineLib.sanitizeTaskForSync(task),
     note:'不含媒体；媒体仅本地处理，不上传 Muse/云端。',
     files:entries.map(e=>({name:e.name,sha256:sha256(e.data),size:e.data.length}))};
   const zip=createZip([{name:'manifest.json',data:Buffer.from(JSON.stringify(manifest,null,2),'utf8')},...entries]);
   fs.mkdirSync(handoffDir,{recursive:true});
   const out=path.join(handoffDir,`handoff-${task.id}.zip`);fs.writeFileSync(out,zip);
   return {ok:true,path:out,contents:entries.map(e=>e.name),manifest};
 }
 function importResultPackage(file){
   if(!path.isAbsolute(String(file))||!fs.existsSync(file))throw new Error('结果包文件不存在');
   const entries=readZipFile(file);
   const manifestEntry=entries.find(e=>e.name==='manifest.json'&&!e.isDir);
   if(!manifestEntry)throw new Error('结果包缺 manifest.json，已拒绝');
   let manifest;try{manifest=JSON.parse(manifestEntry.data.toString('utf8'));}catch(_){throw new Error('结果包 manifest.json 不是有效 JSON');}
   const v=offlineLib.validatePackageManifest(manifest,'result');
   const byName=new Map(entries.filter(e=>!e.isDir).map(e=>[e.name,e]));
   for(const name of byName.keys()){
     if(name!=='manifest.json'&&!v.files.some(f=>f.name===name))throw new Error(`结果包含清单外文件，已拒绝：${name}`);
   }
   for(const f of v.files){
     const e=byName.get(f.name);if(!e)throw new Error(`结果包缺文件：${f.name}`);
     if(e.data.length!==f.size||e.sha256!==f.sha256)throw new Error(`结果包文件校验失败：${f.name}`);
   }
   const stamp=new Date().toISOString().replace(/[:.]/g,'-');
   const destDir=path.join(handoffDir,'imported',stamp);fs.mkdirSync(destDir,{recursive:true});
   for(const f of v.files){
     const dest=path.join(destDir,f.name);
     if(!path.resolve(dest).startsWith(path.resolve(destDir)+path.sep))throw new Error('结果包路径越界');
     fs.mkdirSync(path.dirname(dest),{recursive:true});fs.writeFileSync(dest,byName.get(f.name).data);
   }
   fs.writeFileSync(path.join(destDir,'manifest.json'),manifestEntry.data);
   return {ok:true,dir:destDir,contents:v.files.map(f=>f.name),task:v.task};
 }

 // ---------- 导入更新包（离线） ----------
 async function importUpdatePackage(file,{confirmDowngrade=false}={}){
   if(!path.isAbsolute(String(file))||!fs.existsSync(file))throw new Error('更新包文件不存在');
   const base=path.basename(file);const ext=path.extname(file).toLowerCase();
   let version=null;let verified=[];
   if(ext==='.zip'){
     const entries=readZipFile(file,{maxTotalBytes:4*1024*1024*1024});
     const me=entries.find(e=>e.name==='update-manifest.json'&&!e.isDir);
     if(me){
       let manifest;try{manifest=JSON.parse(me.data.toString('utf8'));}catch(_){throw new Error('更新清单不是有效 JSON');}
       const v=offlineLib.validateUpdateManifest(manifest);version=v.version;
       const byName=new Map(entries.filter(e=>!e.isDir).map(e=>[e.name,e]));
       for(const f of v.files){const e=byName.get(f.name);
         if(!e)throw new Error(`更新包缺文件：${f.name}`);
         if(e.sha256!==String(f.sha256).toLowerCase())throw new Error(`更新包 SHA256 校验失败：${f.name}，已拒绝执行`);
         verified.push(f.name);}
     }else{
       // 无清单的 zip：要求同目录 SHA256SUMS.txt 且含本文件
       version=offlineLib.parseVersionFromFilename(base);
       const sums=path.join(path.dirname(file),'SHA256SUMS.txt');
       if(!fs.existsSync(sums))throw new Error('更新 zip 无 update-manifest.json，且同目录无 SHA256SUMS.txt，无法校验，已拒绝');
       const map=offlineLib.parseSha256Sums(fs.readFileSync(sums,'utf8'));
       const expected=map.get(base);if(!expected)throw new Error('SHA256SUMS.txt 未包含该更新包，已拒绝');
       const actual=await sha256File(file);
       if(actual!==expected)throw new Error('更新包 SHA256 与清单不符，已拒绝执行');
       verified=[base];
     }
   }else if(['.exe','.dmg','.pkg','.msi','.appimage'].includes(ext)){
     version=offlineLib.parseVersionFromFilename(base);
     const sums=path.join(path.dirname(file),'SHA256SUMS.txt');
     if(!fs.existsSync(sums))throw new Error('安装包同目录需放 SHA256SUMS.txt 才能校验，已拒绝');
     const map=offlineLib.parseSha256Sums(fs.readFileSync(sums,'utf8'));
     const expected=map.get(base);if(!expected)throw new Error('SHA256SUMS.txt 未包含该安装包，已拒绝');
     const actual=await sha256File(file);
     if(actual!==expected)throw new Error('安装包 SHA256 与清单不符，已拒绝执行');
     verified=[base];
   }else throw new Error('只支持导入 .zip 更新包或 .exe/.dmg/.pkg/.msi 安装包');
   if(!version)throw new Error('无法从更新包确定版本号，已拒绝');
   const gate=offlineLib.checkUpdateVersion(ctx.version,version,{confirmDowngrade});
   if(!gate.ok)return {ok:false,...gate,version,current:ctx.version,verified,path:file};
   // 校验通过才复制到 updates 目录待手动安装；绝不自动执行
   const updatesDir=path.join(ctx.userDataDir,'updates');fs.mkdirSync(updatesDir,{recursive:true});
   const dest=path.join(updatesDir,base);fs.copyFileSync(file,dest);
   return {ok:true,...gate,version,current:ctx.version,verified,path:dest,
     note:'已通过 SHA256 与版本校验，未自动执行；请手动运行安装包完成更新。'};
 }

 return {listLocalTasks,createLocalTask,runLocalTask,listModels,downloadModel,deleteModel,
   exportHandoff,importResultPackage,importUpdatePackage,offlineEnv,modelsDir,handoffDir,runtimes};
}
module.exports={createOffline,sha256File};
