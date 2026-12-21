'use strict';
/** 插件目录修复：首次运行把打包 resources/plugin 同步到 userData/plugin 稳定目录。
 * 保留用户配置类文件（bridge/config/settings 类 JSON 不覆盖），其余文件随新版同步；
 * 打开前确保目录与 manifest.json 存在，缺失自动补齐；openPath 失败 fallback 定位父目录。 */
const fs=require('fs');const path=require('path');
const PRESERVE_RE=/(bridge|config|settings|token|secret)/i;
function validateManifest(dir){
 const file=path.join(dir,'manifest.json');
 let manifest;try{manifest=JSON.parse(fs.readFileSync(file,'utf8'));}
 catch(e){return {ok:false,error:'manifest.json 缺失或不是有效 JSON'};}
 if(manifest.manifest_version!==3)return {ok:false,error:'manifest_version 应为 3'};
 if(!manifest.name||!manifest.version)return {ok:false,error:'manifest 缺 name/version'};
 return {ok:true,manifest};
}
function ensurePluginFolder(sourceDir,targetDir){
 fs.mkdirSync(targetDir,{recursive:true});
 const copied=[];const preserved=[];
 const walk=(src,dst,rel)=>{
   for(const e of fs.readdirSync(src,{withFileTypes:true})){
     const s=path.join(src,e.name);const d=path.join(dst,e.name);const r=rel?rel+'/'+e.name:e.name;
     if(e.isDirectory()){fs.mkdirSync(d,{recursive:true});walk(s,d,r);}
     else if(e.isFile()){
       if(fs.existsSync(d)&&PRESERVE_RE.test(e.name)&&e.name!=='manifest.json'){preserved.push(r);continue;}
       const same=fs.existsSync(d)&&fs.statSync(d).size===fs.statSync(s).size&&
         fs.readFileSync(d).equals(fs.readFileSync(s));
       if(!same){fs.copyFileSync(s,d);copied.push(r);}
     }
   }
 };
 if(sourceDir&&fs.existsSync(sourceDir))walk(sourceDir,targetDir,'');
 const check=validateManifest(targetDir);
 return {dir:targetDir,copied,preserved,manifestOk:check.ok,manifestError:check.ok?null:check.error,
   version:check.ok?check.manifest.version:null};
}
async function openFolderWithFallback(shell,dir){
 if(!fs.existsSync(dir))throw new Error(`文件夹不存在：${dir}。请复制路径后在文件管理器中手动打开。`);
 const error=await shell.openPath(dir);
 if(!error)return {ok:true,via:'openPath',path:dir};
 // fallback：在父目录中定位该文件夹
 try{shell.showItemInFolder(dir);return {ok:true,via:'showItemInFolder',path:dir,openError:String(error)};}
 catch(e){throw new Error(`打开插件文件夹失败（${error}）。实际路径：${dir}。请复制该路径，在文件管理器地址栏粘贴打开。`);}
}
module.exports={ensurePluginFolder,validateManifest,openFolderWithFallback,PRESERVE_RE};
