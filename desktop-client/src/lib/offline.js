'use strict';
/** v0.2.0 离线双模式核心逻辑（纯函数，可单测）。
 * 硬边界：真正的 Muse 是云端服务，完全不联网不能实时协同，本地模型不冒充 Muse。
 * 隐私硬规则：自媒体原视频/音频/帧/成片等媒体全程仅本地，永不上传 Muse/云端；
 * 交接包默认只含任务说明与用户逐项确认的纯文本表格，媒体一律拦截。 */
const { compareVersions, parseVersion } = require('./version');
const { assertSafeEntryName } = require('./zip');

const MODES = ['offline', 'muse'];
const DEFAULT_MODE = 'offline';
const LINES = ['selfmedia', 'talking', 'prayer'];
/** 目标语种（工作台截图 11 种 + 新增菲律宾语 = 12 种）。subtitleLibraryPending 为截图标注待补。 */
const TARGET_LANGUAGES=[
 {code:'en',label:'英语 (English) (EN)'},{code:'es',label:'西班牙语 (Español) (ES)'},
 {code:'fr',label:'法语 (Français) (FR)'},{code:'hi',label:'印地语 (हिन्दी) (HI)',subtitleLibraryPending:true},
 {code:'km',label:'高棉语 (ខ្មែរ) (KM)',subtitleLibraryPending:true},{code:'lo',label:'老挝语 (ລາວ) (LO)',subtitleLibraryPending:true},
 {code:'my',label:'缅甸语 (မြန်မာ) (MY)'},{code:'ne',label:'尼泊尔语 (नेपाली) (NE)',subtitleLibraryPending:true},
 {code:'pt',label:'葡萄牙语 (Português) (PT)'},{code:'th',label:'泰语 (ไทย) (TH)'},
 {code:'vi',label:'越南语 (Tiếng Việt) (VI)'},{code:'fil',label:'菲律宾语 (Filipino) (FIL)'},
];
/** 语种归一：tl/fil-PH/tl-PH/tagalog/filipino -> fil；其余取主标签小写。 */
function normalizeLanguage(raw){
 const s=String(raw||'').trim().toLowerCase().replace('_','-');
 if(!s)return 'my';
 if(['tl','fil','tl-ph','fil-ph','tagalog','filipino'].includes(s))return 'fil';
 const primary=s.split('-')[0];
 return TARGET_LANGUAGES.some(l=>l.code===primary)?primary:primary;
}
/** ASR/whisper 语言码：菲律宾语 whisper 用 tl。 */
function asrLanguageCode(code){const c=normalizeLanguage(code);return c==='fil'?'tl':c;}
/** 渲染字体/TTS 语种提示：菲律宾语拉丁字母用随包拉丁字体，TTS 语种 fil-PH。 */
function languageRenderProfile(code){
 const c=normalizeLanguage(code);
 if(c==='fil')return {code:c,script:'latin',font:'latin-sans',ttsLang:'fil-PH',linebreak:'tagalog-word',maxChars:32};
 if(c==='my')return {code:c,script:'myanmar',font:'myanmar',ttsLang:'my-MM',linebreak:'burmese',maxChars:23};
 return {code:c,script:'auto',font:'default',ttsLang:c,linebreak:'word',maxChars:32};
}

const MEDIA_EXTS = new Set(['mp4','mov','mkv','avi','webm','m4v','mpg','mpeg','wmv','flv','ts','mts','mp3','wav','m4a','aac','flac','ogg','opus','wma','aiff','png','jpg','jpeg','gif','webp','bmp','tif','tiff','heic','heif','avif']);
const TEXT_EXTS = new Set(['txt','md','tsv','csv','json','srt','vtt','xml','setting','ini','yaml','yml','log']);
const EXEC_EXTS = new Set(['exe','bat','cmd','sh','command','ps1','msi','dmg','pkg','app','scr','lnk','com','vbs','js','mjs','cjs','py','dll','so','dylib','jar']);

function extOf(name){const m=String(name||'').toLowerCase().match(/\.([a-z0-9]+)$/);return m?m[1]:'';}
function isMediaFile(name){return MEDIA_EXTS.has(extOf(name));}
function isTextFile(name){return TEXT_EXTS.has(extOf(name));}
function isExecutableFile(name){return EXEC_EXTS.has(extOf(name));}

/** 交接包条目审查：默认只允许纯文本；媒体/可执行/未知扩展一律拒绝并列明。 */
function auditHandoffEntries(names){
  const allowed=[];const blocked=[];
  for(const raw of names||[]){
    let name;
    try{name=assertSafeEntryName(String(raw).replace(/\/$/,''));}
    catch(e){blocked.push({name:String(raw),reason:e.message});continue;}
    if(isMediaFile(name))blocked.push({name,reason:'媒体文件（视频/音频/图片）禁止进入交接包：自媒体素材仅本地处理，不上传 Muse/云端'});
    else if(isExecutableFile(name))blocked.push({name,reason:'可执行/脚本文件禁止进入交接包'});
    else if(!isTextFile(name))blocked.push({name,reason:'非纯文本文件，默认不进交接包（需人工确认后另行处理）'});
    else allowed.push(name);
  }
  return {allowed,blocked,ok:blocked.length===0};
}

/** 路径脱敏：只保留文件名，抹掉本机目录（用户名等）。 */
function redactLocalPath(p){
  const s=String(p||'');
  const parts=s.split(/[\\/]/).filter(Boolean);
  return parts.length?parts[parts.length-1]:'';
}
function sanitizeTaskForSync(task){
  if(!task||typeof task!=='object')return null;
  return {
    id:String(task.id||''),line:LINES.includes(task.line)?task.line:'selfmedia',
    title:String(task.title||'').slice(0,200),status:String(task.status||''),
    materialNames:Array.isArray(task.materials)?task.materials.map(redactLocalPath):[],
    language:normalizeLanguage(task.language||task.targetLanguage||'my'),
    createdAt:task.createdAt||null,updatedAt:task.updatedAt||null,
  };
}

/** 本地任务 schema 校验（导入/创建共用，输入视为不可信）。 */
function validateLocalTask(input){
  if(!input||typeof input!=='object'||Array.isArray(input))throw new Error('任务数据不合法');
  const line=input.line;
  if(!LINES.includes(line))throw new Error('任务线必须是 selfmedia / talking / prayer');
  const title=String(input.title||'').trim();
  if(!title||title.length>200)throw new Error('任务标题必填且不超过 200 字');
  const script=typeof input.script==='string'?input.script:'';
  if(script.length>200000)throw new Error('文案过长（上限 200000 字）');
  const materials=Array.isArray(input.materials)?input.materials:[];
  if(materials.length>100)throw new Error('素材数量上限 100');
  for(const m of materials){
    if(typeof m!=='string'||!m||m.length>8192)throw new Error('素材路径不合法');
    if(/^\\\\/.test(m))throw new Error('不支持网络共享（UNC）素材路径，请先复制到本机');
    if(/^https?:\/\//i.test(m))throw new Error('素材必须是本机文件，不接受网络地址（媒体不联网）');
  }
  const language=normalizeLanguage(input.language||input.targetLanguage||'my');
  if(!TARGET_LANGUAGES.some(l=>l.code===language))throw new Error('目标语种不支持：'+language+'（可选 '+TARGET_LANGUAGES.map(l=>l.code).join('/')+'）');
  return {line,title,script,materials:materials.slice(),language};
}

/** 交接包清单 schema：kind=handoff|result，files 每项 {name,sha256,size}，且过媒体拦截。 */
function validatePackageManifest(manifest,expectedKind){
  if(!manifest||typeof manifest!=='object'||Array.isArray(manifest))throw new Error('包清单 manifest.json 不合法');
  if(manifest.format!=='reelsstudio-handoff-v1')throw new Error('包格式不识别（应为 reelsstudio-handoff-v1）');
  if(!['handoff','result'].includes(manifest.kind))throw new Error('包类型不合法');
  if(expectedKind&&manifest.kind!==expectedKind)throw new Error(`包类型应为 ${expectedKind}，实际 ${manifest.kind}`);
  if(!Array.isArray(manifest.files)||manifest.files.length>500)throw new Error('包清单 files 不合法');
  const names=[];
  for(const f of manifest.files){
    if(!f||typeof f!=='object')throw new Error('包清单条目不合法');
    const name=assertSafeEntryName(String(f.name||''));
    if(name==='manifest.json')throw new Error('清单不能把自己列为文件');
    if(!/^[0-9a-f]{64}$/i.test(String(f.sha256||'')))throw new Error(`清单缺少有效 SHA256：${name}`);
    if(!Number.isInteger(f.size)||f.size<0)throw new Error(`清单大小不合法：${name}`);
    names.push(name);
  }
  if(new Set(names).size!==names.length)throw new Error('包清单有重复条目');
  const audit=auditHandoffEntries(names);
  if(!audit.ok)throw new Error('包内含禁止文件，已拒绝：'+audit.blocked.map(b=>`${b.name}（${b.reason}）`).join('；'));
  const task=manifest.task?validateLocalTaskLoose(manifest.task):null;
  return {kind:manifest.kind,task,files:manifest.files.map(f=>({name:assertSafeEntryName(f.name),sha256:String(f.sha256).toLowerCase(),size:f.size})),
    note:typeof manifest.note==='string'?manifest.note.slice(0,2000):'',createdAt:manifest.createdAt||null,appVersion:manifest.appVersion||null};
}
function validateLocalTaskLoose(t){
  // 清单里的任务只带说明与脱敏素材名，不带本机完整路径
  if(!t||typeof t!=='object')return null;
  return {id:String(t.id||'').slice(0,64),line:LINES.includes(t.line)?t.line:'selfmedia',
    title:String(t.title||'').slice(0,200),language:normalizeLanguage(t.language||t.targetLanguage||'my'),
    materialNames:Array.isArray(t.materialNames)?t.materialNames.map(redactLocalPath).slice(0,100):[]};
}

/** 更新包清单校验：{format:'reelsstudio-update-v1',version,files:[{name,sha256,size}]} */
function validateUpdateManifest(manifest){
  if(!manifest||typeof manifest!=='object')throw new Error('更新包清单不合法');
  if(manifest.format!=='reelsstudio-update-v1')throw new Error('更新包格式不识别（应为 reelsstudio-update-v1）');
  if(!parseVersion(String(manifest.version||'')))throw new Error('更新包版本号不合法');
  if(!Array.isArray(manifest.files)||!manifest.files.length||manifest.files.length>500)throw new Error('更新包清单 files 不合法');
  for(const f of manifest.files){
    assertSafeEntryName(String(f.name||''));
    if(!/^[0-9a-f]{64}$/i.test(String(f.sha256||'')))throw new Error(`更新清单缺少有效 SHA256：${f.name}`);
  }
  return {version:String(manifest.version).replace(/^v/i,''),files:manifest.files};
}
/** 版本门：只允许更高；同版拒绝；降级须 confirmDowngrade=true。 */
function checkUpdateVersion(current,candidate,{confirmDowngrade=false}={}){
  if(!parseVersion(String(current))||!parseVersion(String(candidate)))throw new Error('版本号无法解析');
  const cmp=compareVersions(String(candidate),String(current));
  if(cmp===0)return {ok:false,reason:'same',message:`更新包版本 ${candidate} 与当前 ${current} 相同，无需更新`};
  if(cmp<0&&!confirmDowngrade)return {ok:false,reason:'downgrade',needsConfirm:true,
    message:`更新包版本 ${candidate} 低于当前 ${current}，降级已拦截；确需降级请明确确认后重试`};
  return {ok:true,reason:cmp<0?'downgrade-confirmed':'upgrade',message:cmp<0?'已确认降级':'可升级'};
}
function parseVersionFromFilename(name){
  const m=String(name||'').match(/(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)/);
  return m?m[1]:null;
}
function parseSha256Sums(text){
  const map=new Map();
  for(const line of String(text||'').split(/\r?\n/)){
    const m=line.trim().match(/^([0-9a-f]{64})\s+\*?(.+)$/i);
    if(m)map.set(m[2].trim().split(/[\\/]/).pop(),m[1].toLowerCase());
  }
  return map;
}

/** 模型目录：官方源+大小+SHA256（2026-12-21 核实，见报告）。runtime 缺失时界面标注待安装。 */
const MODEL_CATALOG=[
 {id:'denoise-deepfilternet3',group:'denoise',name:'DeepFilterNet3 降噪模型（ONNX 包）',
  files:[{name:'DeepFilterNet3_onnx.tar.gz',size:7983136,sha256:'c94d91f70911001c946e0fabb4aa9adc37045f45a03b56008cb0c8244cb63616',
   url:'https://raw.githubusercontent.com/Rikorose/DeepFilterNet/978576aa8400552a4ce9730838c635aa30db5e61/models/DeepFilterNet3_onnx.tar.gz'}],
  source:'github.com/Rikorose/DeepFilterNet（官方仓库 v0.5.6）',hardware:'CPU 即可，内存 2GB+；需 deep-filter 运行时，缺失时用 FFmpeg 本地降噪回退（非 AI，已标注）',
  runtime:'deep-filter（模型管理页一键安装运行时）',license:'MIT OR Apache-2.0'},
 {id:'vad-silero',group:'vad',name:'Silero VAD 语音活动检测',
  files:[{name:'silero-vad/model.onnx',size:2243022,sha256:'a4a068cd6cf1ea8355b84327595838ca748ec29a25bc91fc82e6c299ccdc5808',
   url:'https://huggingface.co/onnx-community/silero-vad/resolve/main/onnx/model.onnx'}],
  source:'huggingface.co/onnx-community/silero-vad（引擎既有清单）',hardware:'CPU 即可；需 Python onnxruntime',
  runtime:'onnxruntime（Python 包）',license:'MIT'},
 {id:'align-mms',group:'align',name:'MMS-300M 强制对齐（缅语 my 在支持列表）',
  files:[
   {name:'mms-fa/model_int8.onnx',size:317341664,sha256:'2eb5c3d2f6db2ef476aa7a7e1e5800145973e9064eb5292b1b9b8ada1207712a',
    url:'https://huggingface.co/onnx-community/mms-300m-1130-forced-aligner-ONNX/resolve/main/onnx/model_int8.onnx'},
   {name:'mms-fa/vocab.json',size:351,sha256:'0ff83fc9d044537f7c72d92db15b04917f1e50cada799957963bca61e4305971',
    url:'https://huggingface.co/onnx-community/mms-300m-1130-forced-aligner-ONNX/resolve/main/vocab.json'}],
  source:'huggingface.co/onnx-community/mms-300m-1130-forced-aligner-ONNX（引擎既有清单）',
  hardware:'CPU 可跑，内存 4GB+ 建议；需 Python onnxruntime',runtime:'onnxruntime（Python 包）',
  license:'CC-BY-NC-4.0（非商用，商用前须确认）',licenseWarning:'⚠️ MMS 模型为 CC-BY-NC-4.0 非商用许可：商用前须确认授权，不要擅自替换模型。'},
 {id:'asr-whisper-small',group:'asr',name:'Whisper small 多语言 ASR（ggml，含缅语 my）',
  files:[{name:'ggml-small.bin',size:487601967,sha256:'1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b',
   url:'https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin'}],
  source:'huggingface.co/ggerganov/whisper.cpp（whisper.cpp 官方模型仓）',
  hardware:'CPU 可跑，内存 2GB+；缅语准确率待真机验证',runtime:'whisper-cli（Windows 一键安装；macOS 官方无 CLI 包，待确认/可导入）',license:'MIT'},
 {id:'llm-qwen25-7b',group:'llm',name:'Qwen2.5-7B-Instruct Q4_K_M 本地 LLM（Stage B）',
  files:[
   {name:'qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf',size:3993201344,sha256:'dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db',
    url:'https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/main/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf'},
   {name:'qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf',size:689872288,sha256:'539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a',
    url:'https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/main/qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf'}],
  source:'huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF（Qwen 官方）',
  hardware:'内存 8GB+ 建议（8GB 显存或统一内存更佳）；纯 CPU 可跑但慢',runtime:'llama-cli（模型管理页一键安装运行时）',license:'Apache-2.0'},
];

/** 联网调用盘点（逐项处置）：offline=纯离线模式是否触发。 */
const NETWORK_INVENTORY=[
 {where:'客户端 updater（GitHub Releases 查版/下载）',kind:'optional-update',offline:'不触发（默认关，可在设置开启）'},
 {where:'客户端模型管理器下载',kind:'optional-model-download',offline:'仅用户点下载时联网一次，之后离线'},
 {where:'客户端打开工作台/绑定令牌 whoami',kind:'muse-sync',offline:'不触发（离线模式拦截）'},
 {where:'引擎 harness 工作台 API（wake/run-chain/update 等）',kind:'muse-sync',offline:'不触发（离线模式不调用）'},
 {where:'Chrome 插件轮询工作台',kind:'muse-sync',offline:'不触发（离线模式不用插件）'},
 {where:'Gemini 音频双检（burmese_asr_check 等）',kind:'removed',offline:'已移除/离线守卫拦截，改本地 ASR+声学核对'},
 {where:'Adobe Podcast Enhance 网页降噪',kind:'removed',offline:'已替换为本地降噪，不再上传音频'},
 {where:'字幕云服务 workers.dev（render/compose/prayer）',kind:'local-replaced',offline:'离线守卫强制 --offline 用随包样式/字体'},
 {where:'combo_packs 云端素材包查询',kind:'local-replaced',offline:'离线守卫拦截，只用本地目录'},
 {where:'MMS/Silero 模型自动下载（burmese_align）',kind:'optional-model-download',offline:'离线任务传 --no-download，缺模型明确报错'},
 {where:'render_engine 远程 JS / 运行时 npm install（M-10）',kind:'local-replaced',offline:'内核随包本地文件，离线守卫拦截 fetch；无 npm install'},
 {where:'Drive 链接（文档/工作表内）',kind:'doc-only',offline:'仅文档文字，软件不自动访问'},
];


/** 联网功能门：总开关 offline 时全部强制关；muse 时看子开关。
 * feature: workbenchSync | museCollab | autoUpdate | modelDownload */
function canUseNetwork(settings,feature){
  const st=settings||{};
  if(st.mode!=='muse')return {ok:false,reason:'offline-mode',message:'当前为离线本地模式，联网功能已停用（不轮询、不报错）'};
  if(feature==='workbenchSync'&&st.workbenchSync!==true)return {ok:false,reason:'sub-off',message:'「工作台同步」子开关未开启'};
  if(feature==='museCollab'&&st.museCollab!==true)return {ok:false,reason:'sub-off',message:'「Muse 协同」子开关未开启'};
  if(feature==='autoUpdate'&&st.onlineUpdateCheck!==true)return {ok:false,reason:'sub-off',message:'「自动检查更新」子开关未开启'};
  return {ok:true,reason:'online',message:'联网协同已开启'};
}
module.exports={canUseNetwork,MODES,DEFAULT_MODE,LINES,TARGET_LANGUAGES,normalizeLanguage,asrLanguageCode,languageRenderProfile,MEDIA_EXTS,TEXT_EXTS,extOf,isMediaFile,isTextFile,isExecutableFile,
 auditHandoffEntries,redactLocalPath,sanitizeTaskForSync,validateLocalTask,validatePackageManifest,
 validateUpdateManifest,checkUpdateVersion,parseVersionFromFilename,parseSha256Sums,MODEL_CATALOG,NETWORK_INVENTORY};
