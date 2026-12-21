'use strict';
/** 安全解压 zip / tar.gz 到指定目录：拒绝路径穿越、绝对路径、硬链接、指向目录外的符号链接、
 * 设备/特殊文件、超限条目与体积；符号链接仅允许相对目标且解析后仍在目标目录内（llama.cpp dylib 链接需要）。
 * 写入前逐条校验，失败不留下半成品由调用方清理临时目录。 */
const fs=require('fs');const path=require('path');const zlib=require('zlib');
const {readZipBuffer,assertSafeEntryName}=require('./zip');

function destInside(destDir,name){
 const safe=assertSafeEntryName(name);
 const dest=path.join(destDir,safe);
 const root=path.resolve(destDir);
 if(path.resolve(dest)!==root&&!path.resolve(dest).startsWith(root+path.sep))throw new Error('解压路径越界：'+name);
 return dest;
}
function writeEntry(destDir,name,data,mode){
 const dest=destInside(destDir,name);
 fs.mkdirSync(path.dirname(dest),{recursive:true});
 // 父目录链中若有符号链接指向外部，realpath 复核
 const parentReal=fs.realpathSync(path.dirname(dest));
 const rootReal=fs.realpathSync(destDir);
 if(parentReal!==rootReal&&!parentReal.startsWith(rootReal+path.sep))throw new Error('解压路径经符号链接越界：'+name);
 fs.writeFileSync(dest,data);
 if(mode)try{fs.chmodSync(dest,mode&0o777);}catch(_){}
 return dest;
}
function makeSymlink(destDir,name,target){
 if(!target||path.isAbsolute(target)||/^[A-Za-z]:/.test(target))throw new Error('符号链接目标不合法：'+name);
 const dest=destInside(destDir,name);
 const resolved=path.resolve(path.dirname(dest),target);
 const root=path.resolve(destDir);
 if(resolved!==root&&!resolved.startsWith(root+path.sep))throw new Error('符号链接指向目录外，已拒绝：'+name+' -> '+target);
 fs.mkdirSync(path.dirname(dest),{recursive:true});
 try{fs.unlinkSync(dest);}catch(_){}
 fs.symlinkSync(target,dest);
}
function extractZip(file,destDir,{maxEntries=2000,maxTotalBytes=1024*1024*1024}={}){
 const entries=readZipBuffer(fs.readFileSync(file),{maxEntries,maxTotalBytes});
 fs.mkdirSync(destDir,{recursive:true});
 const written=[];
 for(const e of entries){
   if(e.isDir){fs.mkdirSync(destInside(destDir,e.name),{recursive:true});continue;}
   written.push(writeEntry(destDir,e.name,e.data,0o644));
 }
 return written;
}
/** 最小 ustar 解析（支持 GNU 长名 L 与 pax path）。 */
function parseTar(buf,{maxEntries=2000,maxTotalBytes=1024*1024*1024}={}){
 const entries=[];let off=0;let total=0;let longName=null;let paxPath=null;
 const str=(a,b)=>buf.toString('utf8',a,b).replace(/\0.*$/,'');
 const octal=(a,b)=>{const s=str(a,b).trim();return s?parseInt(s,8):0;};
 while(off+512<=buf.length){
   const header=buf.subarray(off,off+512);
   if(header.every(b=>b===0))break;
   const name=str(off,off+100);const mode=octal(off+100,off+108);const size=octal(off+124,off+136);
   const type=String.fromCharCode(header[156]||48);const link=str(off+157,off+257);
   const prefix=str(off+345,off+500);
   const dataStart=off+512;const data=buf.subarray(dataStart,dataStart+size);
   if(data.length!==size)throw new Error('tar 条目截断：'+name);
   off=dataStart+Math.ceil(size/512)*512;
   if(type==='L'){longName=data.toString('utf8').replace(/\0.*$/,'');continue;}
   if(type==='x'||type==='g'){
     const m=data.toString('utf8').match(/\d+ path=([^\n]+)\n/);if(m)paxPath=m[1];continue;
   }
   const full=paxPath||longName||(prefix?prefix+'/'+name:name);
   longName=null;paxPath=null;
   if(entries.length>=maxEntries)throw new Error('tar 条目过多，已拒绝');
   total+=size;if(total>maxTotalBytes)throw new Error('tar 解压总体积超限，已拒绝');
   entries.push({name:full.replace(/\/$/,''),mode,size,type,link,data:Buffer.from(data)});
 }
 return entries;
}
function extractTarGz(file,destDir,opts={}){
 const buf=zlib.gunzipSync(fs.readFileSync(file),{maxOutputLength:(opts.maxTotalBytes||1024*1024*1024)+1024*1024});
 const entries=parseTar(buf,opts);
 fs.mkdirSync(destDir,{recursive:true});
 const written=[];const links=[];
 for(const e of entries){
   if(!e.name||e.name==='.')continue;
   if(e.type==='5'){fs.mkdirSync(destInside(destDir,e.name),{recursive:true});}
   else if(e.type==='0'||e.type==='\0'||e.type==='7'){written.push(writeEntry(destDir,e.name,e.data,e.mode||0o644));}
   else if(e.type==='2'){links.push(e);}
   else throw new Error(`tar 含不允许的条目类型 ${e.type}（硬链接/设备等）：${e.name}`);
 }
 for(const e of links)makeSymlink(destDir,e.name,e.link);
 return written;
}
function extractArchive(file,destDir,kind,opts){
 if(kind==='zip')return extractZip(file,destDir,opts);
 if(kind==='tar.gz')return extractTarGz(file,destDir,opts);
 throw new Error('不支持的运行时包格式：'+kind);
}
function dirSize(dir){
 let total=0;const stack=[dir];
 while(stack.length){const d=stack.pop();let list;try{list=fs.readdirSync(d,{withFileTypes:true});}catch(_){continue;}
   for(const e of list){const p=path.join(d,e.name);
     if(e.isDirectory())stack.push(p);else if(e.isFile()){try{total+=fs.statSync(p).size;}catch(_){}}}}
 return total;
}
function findExecutable(dir,exeName){
 const stack=[dir];const found=[];
 while(stack.length){const d=stack.pop();let list;try{list=fs.readdirSync(d,{withFileTypes:true});}catch(_){continue;}
   for(const e of list){const p=path.join(d,e.name);
     if(e.isDirectory())stack.push(p);
     else if(e.name===exeName&&(e.isFile()||e.isSymbolicLink()))found.push(p);}}
 found.sort((a,b)=>a.length-b.length);
 return found[0]||null;
}
module.exports={extractArchive,extractZip,extractTarGz,parseTar,dirSize,findExecutable,destInside};
