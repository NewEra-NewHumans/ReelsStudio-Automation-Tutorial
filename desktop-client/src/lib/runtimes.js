'use strict';
/** 本地 AI 运行时目录（2026-12-21 核实官方 GitHub Releases）。
 * 只用官方源；SHA256 为官方资产 digest，或下载官方资产后本地计算（DeepFilterNet 官方未提供 digest）。
 * whisper.cpp 官方无 macOS whisper-cli 二进制（只有 XCFramework 库）：Maria 已拍板补齐再发，
 * macOS 版由发版 CI 从官方 v1.9.2 源码（commit 306c88f4d1286aec1bf96e544632897886af5501）
 * 分别构建 arm64/x64 并随 Mac 包内置（extraResources/runtimes/whisper-cli/<arch>/，
 * 附 MIT LICENSE 与 SOURCE 说明），不用第三方预编译包冒充官方；Windows 继续官方包一键下载。
 * llama.cpp 固定 b12999：该版 Win x64 / macOS arm64 / macOS x64 三包齐全
 *（更新的 b13559 已无 macOS x64 包）。 */
const WHISPER_MAC_BUILD={version:'1.9.2',tag:'v1.9.2',
 commit:'306c88f4d1286aec1bf96e544632897886af5501',
 repo:'https://github.com/ggml-org/whisper.cpp',
 note:'macOS 随包内置：发版 CI 从 whisper.cpp 官方 v1.9.2 源码构建（非第三方预编译），MIT 许可随包附带'};
const RUNTIME_CATALOG=[
 {id:'deep-filter',name:'DeepFilterNet deep-filter 降噪运行时',version:'0.5.6',executable:'deep-filter',
  source:'github.com/Rikorose/DeepFilterNet Releases v0.5.6（官方）',license:'MIT OR Apache-2.0（可再分发，保留许可文本）',
  packages:{
   'win32-x64':{file:'deep-filter-0.5.6-x86_64-pc-windows-msvc.exe',size:26912256,sha256:'75e11fa16445f560cb6b021521ddb89e89270d13b83089705d98776f58fd7915',kind:'binary',exe:'deep-filter.exe',
    url:'https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-x86_64-pc-windows-msvc.exe'},
   'darwin-arm64':{file:'deep-filter-0.5.6-aarch64-apple-darwin',size:27877081,sha256:'4601e7f4e4c03e59a4c5b5000216ef3add3e808799cfccd95e14e83ea4611081',kind:'binary',exe:'deep-filter',
    url:'https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-aarch64-apple-darwin'},
   'darwin-x64':{file:'deep-filter-0.5.6-x86_64-apple-darwin',size:29933512,sha256:'d3be84003acb7c23e738ad7f70a158ec779a8d233a82e7fa3e717d112eb5b50f',kind:'binary',exe:'deep-filter',
    url:'https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-x86_64-apple-darwin'},
   'linux-x64':{file:'deep-filter-0.5.6-x86_64-unknown-linux-musl',size:36417296,sha256:'70775e251eee44c0f2451a1e833326cf8bcbbe304d3e7cd12851e6fce72ef7da',kind:'binary',exe:'deep-filter',
    url:'https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-x86_64-unknown-linux-musl'},
  }},
 {id:'whisper-cli',name:'whisper.cpp whisper-cli ASR 运行时',version:'1.9.2',executable:'whisper-cli',
  source:'github.com/ggml-org/whisper.cpp v1.9.2（官方；Windows 官方包，macOS 官方源码 CI 构建随包内置）',license:'MIT（可再分发，保留许可文本）',
  packages:{
   'win32-x64':{file:'whisper-bin-x64.zip',size:8194445,sha256:'49dcc16de826f20bd53d44f947a1ae49dfa81f86cad67a64d80820cb192d674a',kind:'zip',exe:'whisper-cli.exe',
    url:'https://github.com/ggml-org/whisper.cpp/releases/download/v1.9.2/whisper-bin-x64.zip'},
   'linux-x64':{file:'whisper-bin-ubuntu-x64.tar.gz',size:9497583,sha256:'46811a3ecf584307480a220b9ef5ff81b7b22dc41577cbc274ce3afc61f753b1',kind:'tar.gz',exe:'whisper-cli',
    url:'https://github.com/ggml-org/whisper.cpp/releases/download/v1.9.2/whisper-bin-ubuntu-x64.tar.gz'},
  },
  bundled:{
   'darwin-arm64':{exe:'whisper-cli',arch:'arm64',note:WHISPER_MAC_BUILD.note},
   'darwin-x64':{exe:'whisper-cli',arch:'x64',note:WHISPER_MAC_BUILD.note},
  }},
 {id:'llama-cli',name:'llama.cpp llama-cli 本地 LLM 运行时',version:'b12999',executable:'llama-cli',
  source:'github.com/ggml-org/llama.cpp Releases b12999（官方，固定此版因三平台齐全）',license:'MIT（可再分发，保留许可文本；包内含 LICENSE）',
  packages:{
   'win32-x64':{file:'llama-b12999-bin-win-cpu-x64.zip',size:25604899,sha256:'0daf4c7e0001f6ed7081d75460b7dac935936756cc9041daa7f7d224ef94ef25',kind:'zip',exe:'llama-cli.exe',
    url:'https://github.com/ggml-org/llama.cpp/releases/download/b12999/llama-b12999-bin-win-cpu-x64.zip'},
   'darwin-arm64':{file:'llama-b12999-bin-macos-arm64.tar.gz',size:17070694,sha256:'15f79fa2a8f1e88c6f4ab19be99bcf185d43038391e7343afc720bb951c61049',kind:'tar.gz',exe:'llama-cli',
    url:'https://github.com/ggml-org/llama.cpp/releases/download/b12999/llama-b12999-bin-macos-arm64.tar.gz'},
   'darwin-x64':{file:'llama-b12999-bin-macos-x64.tar.gz',size:12786797,sha256:'55e49237ec441fa3594b1cd4d47da9ee531ab181d29ccafcc36dba4c01fbfb4f',kind:'tar.gz',exe:'llama-cli',
    url:'https://github.com/ggml-org/llama.cpp/releases/download/b12999/llama-b12999-bin-macos-x64.tar.gz'},
   'linux-x64':{file:'llama-b12999-bin-ubuntu-x64.tar.gz',size:23776081,sha256:'16a3ec3b6a6ebde4360a359456e5fe138f0ec92b5cc9b0d6e930092404a6e6a4',kind:'tar.gz',exe:'llama-cli',
    url:'https://github.com/ggml-org/llama.cpp/releases/download/b12999/llama-b12999-bin-ubuntu-x64.tar.gz'},
  }},
];
function platformKey(platform,arch){return `${platform}-${arch}`;}
function selectRuntime(id,platform,arch){
 const rt=RUNTIME_CATALOG.find(r=>r.id===id);
 if(!rt)throw new Error('未知运行时：'+id);
 const key=platformKey(platform,arch);
 const pkg=rt.packages[key]||null;
 const bundled=(rt.bundled&&rt.bundled[key])||null;
 return {runtime:rt,key,pkg,bundled,
  unavailableNote:(pkg||bundled)?null:((rt.unavailable&&rt.unavailable[key])||`官方无 ${key} 包，待确认；可离线导入本地运行时包。`)};
}
/** 离线导入包校验：文件名必须与当前平台官方包一致，或为含目标可执行文件的 zip/tar.gz/裸二进制，
 * 且 SHA256 与官方目录一致才自动接受；不一致时须用户明确确认（confirmUnverified）并记录来源未核实。 */
function checkImportPackage(id,platform,arch,fileName,sha256,{confirmUnverified=false}={}){
 const {runtime,pkg,bundled}=selectRuntime(id,platform,arch);
 const base=String(fileName||'').split(/[\\/]/).pop();
 if(pkg&&base===pkg.file){
   if(String(sha256).toLowerCase()!==pkg.sha256)return {ok:false,reason:'hash-mismatch',message:`导入包 SHA256 与官方 ${runtime.version} ${pkg.file} 不符，已拒绝安装`};
   return {ok:true,verified:true,kind:pkg.kind,exe:pkg.exe,message:'官方包校验通过'};
 }
 if(!confirmUnverified)return {ok:false,reason:'unverified',needsConfirm:true,
   message:`该文件不是当前平台官方包（${pkg?pkg.file:(bundled?'macOS 版已随包内置，无需导入':'官方无此平台包')}），来源未核实。确需安装请明确确认，软件会记录为未核实来源。`};
 const lower=base.toLowerCase();
 const kind=lower.endsWith('.zip')?'zip':(lower.endsWith('.tar.gz')||lower.endsWith('.tgz'))?'tar.gz':'binary';
 const exe=runtime.executable+(platform==='win32'?'.exe':'');
 return {ok:true,verified:false,kind,exe,message:'未核实来源，已按用户确认安装'};
}
module.exports={RUNTIME_CATALOG,WHISPER_MAC_BUILD,platformKey,selectRuntime,checkImportPackage};
