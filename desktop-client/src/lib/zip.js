'use strict';
/** 最小 ZIP 读写（store 写入 / store+deflate 读取），供离线交接包与更新包校验。
 * 安全：拒绝绝对路径、.. 穿越、反斜杠穿越、符号链接条目、超限条目数/解压体积。 */
const fs=require('fs'); const zlib=require('zlib'); const crypto=require('crypto');
const CRC_TABLE=(()=>{const t=[];for(let n=0;n<256;n++){let c=n;for(let k=0;k<8;k++)c=c&1?0xEDB88320^(c>>>1):c>>>1;t[n]=c>>>0;}return t;})();
function crc32(buf){let c=0xFFFFFFFF;for(const b of buf)c=CRC_TABLE[(c^b)&0xFF]^(c>>>8);return (c^0xFFFFFFFF)>>>0;}
function sha256(buf){return crypto.createHash('sha256').update(buf).digest('hex');}
function assertSafeEntryName(name){
  if(typeof name!=='string'||!name||name.length>1024)throw new Error('压缩包条目名不合法');
  if(name.includes('\\')||name.includes('\0'))throw new Error(`压缩包条目含非法字符：${name}`);
  if(name.startsWith('/')||/^[A-Za-z]:/.test(name))throw new Error(`压缩包条目是绝对路径：${name}`);
  const parts=name.split('/').filter(p=>p!==''&&p!=='.');
  if(parts.some(p=>p==='..'))throw new Error(`压缩包条目路径穿越：${name}`);
  return parts.join('/');
}
/** entries: [{name, data:Buffer}] -> Buffer (store, UTF-8 flag) */
function createZip(entries){
  const chunks=[];const central=[];let offset=0;
  for(const e of entries){
    const name=assertSafeEntryName(e.name);const nameBuf=Buffer.from(name,'utf8');
    const data=Buffer.isBuffer(e.data)?e.data:Buffer.from(String(e.data),'utf8');
    const crc=crc32(data);
    const local=Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50,0);local.writeUInt16LE(20,4);local.writeUInt16LE(0x0800,6);
    local.writeUInt16LE(0,8);local.writeUInt16LE(0,10);local.writeUInt16LE(0x21,12);
    local.writeUInt32LE(crc,14);local.writeUInt32LE(data.length,18);local.writeUInt32LE(data.length,22);
    local.writeUInt16LE(nameBuf.length,26);local.writeUInt16LE(0,28);
    chunks.push(local,nameBuf,data);
    const cen=Buffer.alloc(46);
    cen.writeUInt32LE(0x02014b50,0);cen.writeUInt16LE(20,4);cen.writeUInt16LE(20,6);
    cen.writeUInt16LE(0x0800,8);cen.writeUInt16LE(0,10);cen.writeUInt16LE(0,12);cen.writeUInt16LE(0x21,14);
    cen.writeUInt32LE(crc,16);cen.writeUInt32LE(data.length,20);cen.writeUInt32LE(data.length,24);
    cen.writeUInt16LE(nameBuf.length,28);cen.writeUInt32LE(offset,42);
    central.push(cen,nameBuf);offset+=30+nameBuf.length+data.length;
  }
  const cenBuf=Buffer.concat(central);const end=Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50,0);end.writeUInt16LE(entries.length,8);end.writeUInt16LE(entries.length,10);
  end.writeUInt32LE(cenBuf.length,12);end.writeUInt32LE(offset,16);
  return Buffer.concat([...chunks,cenBuf,end]);
}
function readZipBuffer(buf,{maxEntries=2000,maxTotalBytes=2*1024*1024*1024,maxEntryBytes=1024*1024*1024}={}){
  if(!Buffer.isBuffer(buf)||buf.length<22)throw new Error('不是有效的 ZIP 文件');
  let eocd=-1;for(let i=buf.length-22;i>=Math.max(0,buf.length-22-65536);i--){if(buf.readUInt32LE(i)===0x06054b50){eocd=i;break;}}
  if(eocd<0)throw new Error('ZIP 中央目录缺失，文件可能损坏');
  const count=buf.readUInt16LE(eocd+10);const cenSize=buf.readUInt32LE(eocd+12);const cenOff=buf.readUInt32LE(eocd+16);
  if(count>maxEntries)throw new Error(`ZIP 条目过多（${count} > ${maxEntries}），已拒绝`);
  if(cenOff+cenSize>buf.length)throw new Error('ZIP 中央目录越界，文件可能损坏');
  const entries=[];let p=cenOff;let total=0;
  for(let i=0;i<count;i++){
    if(p+46>buf.length||buf.readUInt32LE(p)!==0x02014b50)throw new Error('ZIP 中央目录损坏');
    const method=buf.readUInt16LE(p+10);const crc=buf.readUInt32LE(p+16);
    const compSize=buf.readUInt32LE(p+20);const size=buf.readUInt32LE(p+24);
    const nameLen=buf.readUInt16LE(p+28);const extraLen=buf.readUInt16LE(p+30);const commentLen=buf.readUInt16LE(p+32);
    const extAttrs=buf.readUInt32LE(p+38);const localOff=buf.readUInt32LE(p+42);
    const rawName=buf.toString('utf8',p+46,p+46+nameLen);
    const isDir=rawName.endsWith('/');
    const name=assertSafeEntryName(rawName.replace(/\/$/,'')||'.');
    if(((extAttrs>>>16)&0xF000)===0xA000)throw new Error(`ZIP 含符号链接条目，已拒绝：${rawName}`);
    if(size>maxEntryBytes)throw new Error(`ZIP 条目过大：${rawName}`);
    total+=size;if(total>maxTotalBytes)throw new Error('ZIP 解压总体积超限，已拒绝');
    entries.push({name,rawName,isDir,method,crc,compSize,size,localOff});
    p+=46+nameLen+extraLen+commentLen;
  }
  for(const e of entries){
    if(e.isDir){e.data=Buffer.alloc(0);continue;}
    const lp=e.localOff;
    if(lp+30>buf.length||buf.readUInt32LE(lp)!==0x04034b50)throw new Error(`ZIP 本地头损坏：${e.rawName}`);
    const ln=buf.readUInt16LE(lp+26);const le=buf.readUInt16LE(lp+28);
    const start=lp+30+ln+le;const comp=buf.subarray(start,start+e.compSize);
    if(comp.length!==e.compSize)throw new Error(`ZIP 条目截断：${e.rawName}`);
    let data;
    if(e.method===0)data=Buffer.from(comp);
    else if(e.method===8){try{data=zlib.inflateRawSync(comp,{maxOutputLength:e.size+1});}catch(_){throw new Error(`ZIP 条目解压失败：${e.rawName}`);}}
    else throw new Error(`ZIP 压缩方法不支持（${e.method}）：${e.rawName}`);
    if(data.length!==e.size)throw new Error(`ZIP 条目大小不符：${e.rawName}`);
    if(crc32(data)!==e.crc)throw new Error(`ZIP 条目 CRC 校验失败：${e.rawName}`);
    e.data=data;e.sha256=sha256(data);
  }
  return entries;
}
function readZipFile(file,opts){return readZipBuffer(fs.readFileSync(file),opts);}
module.exports={crc32,sha256,assertSafeEntryName,createZip,readZipBuffer,readZipFile};
