'use strict';
/** 运行时管理：一键下载安装（联网协同模式由 IPC 门控）、离线导入本地包、删除/重装。
 * 安装到 userData/runtimes/<id>/，先解压到临时目录校验可执行文件存在，再整体替换，失败不留半成品。
 * macOS whisper-cli 随包内置（extraResources/runtimes/whisper-cli/<arch>/，CI 从官方源码构建）：
 * 检测优先用内置，下载/导入在内置存在时拒绝，删除只删 userData 副本、绝不碰内置运行时。 */
const fs=require('fs');const path=require('path');const crypto=require('crypto');const https=require('https');
const {RUNTIME_CATALOG,selectRuntime,checkImportPackage}=require('../lib/runtimes');
const {extractArchive,dirSize,findExecutable}=require('../lib/archive');

function sha256File(file){return new Promise((resolve,reject)=>{const h=crypto.createHash('sha256');
 const s=fs.createReadStream(file);s.on('data',d=>h.update(d));s.on('end',()=>resolve(h.digest('hex')));s.on('error',reject);});}
function downloadHttps(url,dest,expectedSize){
 return new Promise((resolve,reject)=>{
  const go=(u,redirects)=>{
   if(redirects>5)return reject(new Error('运行时下载重定向过多'));
   let parsed;try{parsed=new URL(u);}catch(_){return reject(new Error('运行时下载地址不合法'));}
   if(parsed.protocol!=='https:')return reject(new Error('运行时只允许 https 下载'));
   const req=https.get(parsed,{headers:{'User-Agent':'ReelsStudio-Desktop'}},res=>{
    if([301,302,303,307,308].includes(res.statusCode)&&res.headers.location){res.resume();return go(new URL(res.headers.location,parsed).toString(),redirects+1);}
    if(res.statusCode!==200){res.resume();return reject(new Error(`运行时下载失败 HTTP ${res.statusCode}`));}
    fs.mkdirSync(path.dirname(dest),{recursive:true});
    const tmp=dest+'.part';const ws=fs.createWriteStream(tmp);let got=0;
    res.on('data',d=>{got+=d.length;if(expectedSize&&got>expectedSize*1.05)req.destroy(new Error('运行时下载体积异常，已中止'));});
    res.pipe(ws);ws.on('finish',()=>ws.close(()=>{fs.renameSync(tmp,dest);resolve(got);}));
    ws.on('error',reject);res.on('error',reject);
   });
   req.on('error',reject);req.setTimeout(120000,()=>req.destroy(new Error('运行时下载超时')));
  };go(url,0);
 });
}
function createRuntimes(ctx){
 const runtimesDir=path.join(ctx.userDataDir,'runtimes');
 const bundledRuntimesDir=ctx.bundledRuntimesDir||null;
 const platform=ctx.platform||process.platform;const arch=ctx.arch||process.arch;
 function runtimeDir(id){return path.join(runtimesDir,id);}
 function readMeta(id){try{return JSON.parse(fs.readFileSync(path.join(runtimeDir(id),'runtime.json'),'utf8'));}catch(_){return null;}}
 /** 随包内置运行时（仅目录里声明 bundled 的平台，如 macOS whisper-cli）：
  * 严格按当前架构子目录找，架构不符的内置文件不冒充可用。 */
 function bundledExecutablePath(id){
   const sel=selectRuntime(id,platform,arch);
   if(!sel.bundled||!bundledRuntimesDir)return null;
   const exe=sel.bundled.exe||(sel.runtime.executable+(platform==='win32'?'.exe':''));
   const candidates=[path.join(bundledRuntimesDir,id,arch,exe),path.join(bundledRuntimesDir,id,exe)];
   for(const cand of candidates){
     try{if(fs.statSync(cand).isFile())return cand;}catch(_){}
   }
   return null;
 }
 function bundledDir(id){
   const exe=bundledExecutablePath(id);
   return exe?path.dirname(exe):null;
 }
 function userExecutablePath(id){
   const meta=readMeta(id);
   if(meta&&meta.executable&&fs.existsSync(meta.executable))return meta.executable;
   const {runtime}=selectRuntime(id,platform,arch);
   const exe=runtime.executable+(platform==='win32'?'.exe':'');
   return findExecutable(runtimeDir(id),exe);
 }
 function executablePath(id){
   // 内置优先：Mac 包内 whisper 与软件同版本验证过，不被用户导入的未知副本遮蔽
   return bundledExecutablePath(id)||userExecutablePath(id);
 }
 function listRuntimes(){
   return RUNTIME_CATALOG.map(rt=>{
     const sel=selectRuntime(rt.id,platform,arch);const meta=readMeta(rt.id);
     const bundledExe=bundledExecutablePath(rt.id);
     const exe=bundledExe||userExecutablePath(rt.id);
     const dir=bundledExe?path.dirname(bundledExe):runtimeDir(rt.id);
     return {id:rt.id,name:rt.name,version:rt.version,source:rt.source,license:rt.license,
       platformKey:sel.key,package:sel.pkg?{file:sel.pkg.file,size:sel.pkg.size,sha256:sel.pkg.sha256,url:sel.pkg.url}:null,
       bundled:!!bundledExe,bundledNote:sel.bundled?sel.bundled.note:null,
       unavailableNote:bundledExe?null:sel.unavailableNote,installed:!!exe,executable:exe,dir,
       diskSize:fs.existsSync(dir)?dirSize(dir):0,
       installedVersion:bundledExe?rt.version:(meta?meta.version:null),
       verified:bundledExe?true:(meta?meta.verified!==false:null),
       installedAt:bundledExe?null:(meta?meta.installedAt:null)};
   });
 }
 function assertNotBundled(id,action){
   if(bundledExecutablePath(id))throw new Error(`${id} 已随包内置（官方源码 CI 构建），无需${action}；离线可直接使用，模型仍需已下载/导入。`);
 }
 async function installFromFile(id,file,{verified,kind,exe,sourceNote}){
   const sel=selectRuntime(id,platform,arch);
   const tmpDir=path.join(runtimesDir,'.tmp-'+id+'-'+Date.now());
   fs.mkdirSync(tmpDir,{recursive:true});
   try{
     if(kind==='binary'){
       const dest=path.join(tmpDir,exe);fs.copyFileSync(file,dest);
       if(platform!=='win32')try{fs.chmodSync(dest,0o755);}catch(_){}
     }else extractArchive(file,tmpDir,kind);
     const found=findExecutable(tmpDir,exe);
     if(!found)throw new Error(`运行时包内未找到可执行文件 ${exe}，已拒绝安装`);
     if(platform!=='win32')try{fs.chmodSync(found,0o755);}catch(_){}
     const rel=path.relative(tmpDir,found);
     const meta={id,version:sel.runtime.version,platformKey:sel.key,verified:!!verified,
       sourceNote:sourceNote||'',installedAt:new Date().toISOString(),executable:path.join(runtimeDir(id),rel)};
     fs.writeFileSync(path.join(tmpDir,'runtime.json'),JSON.stringify(meta,null,2)+'\n');
     fs.rmSync(runtimeDir(id),{recursive:true,force:true});
     fs.mkdirSync(runtimesDir,{recursive:true});
     fs.renameSync(tmpDir,runtimeDir(id));
     return listRuntimes().find(r=>r.id===id);
   }catch(e){fs.rmSync(tmpDir,{recursive:true,force:true});throw e;}
 }
 async function downloadRuntime(id){
   assertNotBundled(id,'下载安装');
   const sel=selectRuntime(id,platform,arch);
   if(!sel.pkg)throw new Error(sel.unavailableNote||'官方无当前平台运行时包');
   const cacheDir=path.join(runtimesDir,'.cache');fs.mkdirSync(cacheDir,{recursive:true});
   const dest=path.join(cacheDir,sel.pkg.file);
   if(!(fs.existsSync(dest)&&fs.statSync(dest).size===sel.pkg.size&&(await sha256File(dest))===sel.pkg.sha256)){
     ctx.emitLog('model',`开始下载运行时 ${sel.runtime.name} ${sel.runtime.version}（${sel.pkg.file}，仅此次联网）…`);
     await downloadHttps(sel.pkg.url,dest,sel.pkg.size);
     const actual=await sha256File(dest);
     if(actual!==sel.pkg.sha256){try{fs.unlinkSync(dest);}catch(_){}
       throw new Error(`运行时 SHA256 校验失败已删除：${sel.pkg.file}`);}
   }else ctx.emitLog('model',`运行时包已缓存且校验通过：${sel.pkg.file}`);
   const out=await installFromFile(id,dest,{verified:true,kind:sel.pkg.kind,exe:sel.pkg.exe,sourceNote:'官方 Release 下载'});
   ctx.emitLog('model',`运行时安装完成：${sel.runtime.name} -> ${out.executable}`);
   return out;
 }
 async function importRuntime(id,file,{confirmUnverified=false}={}){
   assertNotBundled(id,'导入安装');
   if(!path.isAbsolute(String(file))||!fs.existsSync(file))throw new Error('运行时包文件不存在');
   const sha=await sha256File(file);
   const check=checkImportPackage(id,platform,arch,path.basename(file),sha,{confirmUnverified});
   if(!check.ok)return {ok:false,...check};
   const out=await installFromFile(id,file,{verified:check.verified,kind:check.kind,exe:check.exe,
     sourceNote:check.verified?'离线导入官方包':'离线导入未核实来源（用户确认）'});
   return {ok:true,...check,runtime:out};
 }
 function deleteRuntime(id){
   selectRuntime(id,platform,arch);
   // 只删 userData 里的用户安装副本；随包内置运行时在安装目录内，绝不删除
   const dir=runtimeDir(id);
   if(path.resolve(dir)!==path.join(path.resolve(runtimesDir),id))throw new Error('运行时路径越界');
   fs.rmSync(dir,{recursive:true,force:true});
   return {ok:true,bundled:!!bundledExecutablePath(id)};
 }
 return {listRuntimes,downloadRuntime,importRuntime,deleteRuntime,executablePath,
   bundledExecutablePath,bundledDir,runtimesDir,bundledRuntimesDir};
}
module.exports={createRuntimes,sha256File};
