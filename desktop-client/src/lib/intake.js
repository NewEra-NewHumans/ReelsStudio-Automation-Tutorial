'use strict';

/**
 * 入库记录（intake）组装、汇总清单、文本报告与 RMS 气口（波谷）检测。
 * 字段对齐原本地提取工具的 intake JSON，纯函数、零依赖。
 *
 * buildIntake 入参（尽量宽容，方便主进程直接喂 ffprobe 结果）：
 *   file    源文件绝对路径字符串，或 { path, name, size, segmentIndex } 对象
 *   probe   ffprobe 的 JSON（{ streams, format }），或已整理好的简化对象；可缺省
 *   valleys detectValleysFromPcm 的返回数组，或 { items } / { intervals }；可缺省
 *   outputs 本次产出路径对象（原样挂到记录的 outputs 字段）；可缺省
 *   segmentIndex / now 可选（now 为 ISO 字符串，测试注入用）
 */

const SEQUENCE_WIDTH = 1080;
const SEQUENCE_HEIGHT = 1920;
const BIG_VALLEY_SEC = 0.4;

function round(value, digits) {
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}

function toFiniteNumber(value, fallback = 0) {
  const num = typeof value === 'string' ? Number(value) : value;
  return typeof num === 'number' && Number.isFinite(num) ? num : fallback;
}

function splitPath(fullPath) {
  const text = String(fullPath || '');
  const index = Math.max(text.lastIndexOf('/'), text.lastIndexOf('\\'));
  if (index === -1) return { dir: '', name: text };
  let dir = text.slice(0, index);
  if (!dir || /^[A-Za-z]:$/.test(dir)) dir = text.slice(0, index + 1);
  return { dir, name: text.slice(index + 1) };
}

function extensionOf(name) {
  const index = String(name || '').lastIndexOf('.');
  return index > 0 ? String(name).slice(index + 1).toLowerCase() : '';
}

/** 解析 "30000/1001"、"30:1"、29.97 这类帧率/比例写法，失败返回 null。 */
function parseRatio(raw) {
  if (typeof raw === 'number') return raw > 0 && Number.isFinite(raw) ? raw : null;
  const text = String(raw || '').trim();
  if (!text) return null;
  const fraction = text.match(/^(\d+(?:\.\d+)?)\s*[:/]\s*(\d+(?:\.\d+)?)$/);
  if (fraction) {
    const den = Number(fraction[2]);
    const value = den > 0 ? Number(fraction[1]) / den : NaN;
    return Number.isFinite(value) && value > 0 ? value : null;
  }
  const value = Number(text);
  return Number.isFinite(value) && value > 0 ? value : null;
}

function normalizeRotation(raw) {
  const num = Math.round(toFiniteNumber(raw, 0));
  const mod = ((num % 360) + 360) % 360;
  return [0, 90, 180, 270].includes(mod) ? mod : num;
}

function displayDimensions(width, height, rotation, sar) {
  if (!(width > 0) || !(height > 0)) {
    return { displayWidth: 0, displayHeight: 0, v1ScalePercent: 100 };
  }
  const scaledWidth = Math.max(1, Math.round(width * (parseRatio(sar) || 1)));
  const rotated = rotation === 90 || rotation === 270;
  const displayWidth = rotated ? height : scaledWidth;
  const displayHeight = rotated ? scaledWidth : height;
  return {
    displayWidth,
    displayHeight,
    v1ScalePercent: round((SEQUENCE_HEIGHT / displayHeight) * 100, 4),
  };
}

function parseTimecodeFrame(tcText, nominalFps) {
  const match = String(tcText || '').trim().match(/^(\d{2,}):(\d{2}):(\d{2})[:;](\d{2,3})$/);
  if (!match) return null;
  const fps = Math.max(1, Math.round(nominalFps) || 30);
  return (((Number(match[1]) * 60 + Number(match[2])) * 60 + Number(match[3])) * fps)
    + Number(match[4]);
}

/** 把各种形状的 valleys 入参归一成 items 数组 + 附带电平信息。 */
function normalizeValleys(valleys) {
  const meta = {
    normalizedForDetection: false,
    levelMeanDb: null,
    levelPeakDb: null,
  };
  let rawItems = [];
  if (Array.isArray(valleys)) {
    rawItems = valleys;
    // detectValleysFromPcm 把检测元信息挂在数组属性上。
    meta.normalizedForDetection = Boolean(valleys.normalizedForDetection);
    if (typeof valleys.levelMeanDb === 'number') meta.levelMeanDb = valleys.levelMeanDb;
    if (typeof valleys.levelPeakDb === 'number') meta.levelPeakDb = valleys.levelPeakDb;
  } else if (valleys && typeof valleys === 'object') {
    rawItems = valleys.items || valleys.intervals || [];
    meta.normalizedForDetection = Boolean(
      valleys.normalizedForDetection ?? valleys.normalized_for_detection,
    );
    const mean = valleys.levelMeanDb ?? valleys.level_mean_db;
    const peak = valleys.levelPeakDb ?? valleys.level_peak_db;
    if (typeof mean === 'number') meta.levelMeanDb = mean;
    if (typeof peak === 'number') meta.levelPeakDb = peak;
  }

  const items = (Array.isArray(rawItems) ? rawItems : [])
    .filter((item) => item && typeof item === 'object')
    .map((item, index) => {
      const start = round(Math.max(0, toFiniteNumber(item.start, 0)), 3);
      const end = round(Math.max(start, toFiniteNumber(item.end, start)), 3);
      const duration = round(
        item.duration !== undefined ? Math.max(0, toFiniteNumber(item.duration, end - start)) : end - start,
        3,
      );
      return {
        index: index + 1,
        start,
        end,
        duration,
        category: item.category === '大气口' || item.category === '小气口'
          ? item.category
          : (duration >= BIG_VALLEY_SEC ? '大气口' : '小气口'),
      };
    })
    .sort((a, b) => a.start - b.start)
    .map((item, index) => ({ ...item, index: index + 1 }));

  return { items, ...meta };
}

function inferBitDepth(videoStream) {
  const raw = videoStream && videoStream.bits_per_raw_sample;
  if (raw !== undefined && /^\d+$/.test(String(raw).trim()) && Number(raw) > 0) {
    return Number(raw);
  }
  const pixFmt = String((videoStream && videoStream.pix_fmt) || '').toLowerCase();
  if (/(12le|12be|p12)/.test(pixFmt)) return 12;
  if (/(10le|10be|p010|p10)/.test(pixFmt)) return 10;
  return videoStream ? 8 : null;
}

function profileLevel(videoStream) {
  if (!videoStream) return '';
  const profile = String(videoStream.profile || '').trim();
  const level = Number(videoStream.level);
  let levelText = '';
  if (Number.isFinite(level) && level > 0) {
    if (level >= 100) levelText = `L${(level / 30).toFixed(1)}`;
    else if (level >= 10) levelText = `L${(level / 10).toFixed(1)}`;
    else levelText = `L${level}`;
  }
  return profile && levelText ? `${profile}@${levelText}` : (profile || levelText);
}

/** 入库风险提示：只提示+给自动修正说明，从不阻断、不改原片。 */
function buildWarnings(record) {
  const warnings = [];
  const hasVideo = Boolean(record.video_codec)
    || (record.width > 0 && record.height > 0);

  if (!record.readable) {
    warnings.push({
      code: 'FILE_UNREADABLE',
      level: 'info',
      message: '文件不存在或无法解码，可选：重新提供、转码后入库、或先跳过该段',
    });
    return warnings;
  }
  if (hasVideo && record.frame_rate_mode === 'VFR') {
    warnings.push({
      code: 'VFR_DETECTED',
      level: 'warn',
      message: '素材为可变帧率，直接剪会音画漂移，建议先转恒定帧率',
    });
  }
  const codec = record.video_codec.toLowerCase();
  if (codec === 'hevc' || codec === 'h265' || codec === 'av1') {
    warnings.push({
      code: 'CODEC_COMPAT',
      level: 'warn',
      message: `${codec === 'av1' ? 'AV1' : 'HEVC'} 编码，达芬奇免费版可能无法解码，建议转 H.264 或确认 Studio 版`,
    });
  }
  if (hasVideo && ((record.bit_depth || 8) >= 10 || record.color_space.hdr)) {
    warnings.push({
      code: 'HDR_OR_10BIT',
      level: 'warn',
      message: '10bit/HDR 素材，进 SDR 时间线会色偏，已标记需色彩管理/转码',
    });
  }
  if (hasVideo && record.rotation !== 0) {
    warnings.push({
      code: 'ROTATION_METADATA',
      level: 'warn',
      message: `素材带 ${record.rotation}° 旋转标记，实际显示宽高互换，时间线已按显示尺寸处理`,
      auto_fix: 'display_dimensions_applied',
    });
  }
  const tc = record.start_timecode;
  if ((tc.string && tc.string !== '00:00:00:00' && tc.string !== '00:00:00;00') || tc.frame > 0) {
    warnings.push({
      code: 'NONZERO_START_TC',
      level: 'info',
      message: `原片起始时间码 ${tc.string}，已写入时间线定义`,
      auto_fix: 'timecode_written_to_xml',
    });
  }
  const audio = record.audio;
  if (audio.track_count > 0) {
    if (audio.channels === 1 || (audio.sample_rate > 0 && ![44100, 48000].includes(audio.sample_rate))) {
      const parts = [];
      if (audio.channels === 1) parts.push('单声道');
      if (audio.sample_rate > 0 && ![44100, 48000].includes(audio.sample_rate)) {
        parts.push(`${audio.sample_rate}Hz`);
      }
      warnings.push({
        code: 'AUDIO_SPEC_ABNORMAL',
        level: 'warn',
        message: `音频 ${parts.join('/')}，定义已按实际写，建议统一 48kHz 立体声`,
        auto_fix: 'actual_audio_spec_written',
      });
    }
    if (audio.level_mean_db !== null && audio.level_mean_db < -40) {
      warnings.push({
        code: 'AUDIO_LEVEL_VERY_LOW',
        level: 'warn',
        message: `音频电平极低（mean ${audio.level_mean_db.toFixed(1)}dB），已标准化后再对齐`,
        auto_fix: 'loudness_normalized_for_align',
      });
    }
  }
  const displayWidth = record.display_width || record.width;
  const displayHeight = record.display_height || record.height;
  if (hasVideo && displayWidth > 0 && displayHeight > 0) {
    const target = SEQUENCE_WIDTH / SEQUENCE_HEIGHT;
    if (Math.abs(displayWidth / displayHeight - target) / target > 0.02) {
      warnings.push({
        code: 'NON_9_16',
        level: 'info',
        message: `原片 ${displayWidth}x${displayHeight} 非 9:16，序列一律 1080x1920 满幅缩放左右略裁`,
        auto_fix: 'full_bleed_1080x1920',
      });
    }
    if (displayHeight < 1280) {
      warnings.push({
        code: 'LOW_RESOLUTION',
        level: 'info',
        message: `原片 ${displayWidth}x${displayHeight} 低清，序列仍 1080x1920 满幅放大，画质会糊，仅提示`,
        auto_fix: 'full_bleed_1080x1920',
      });
    }
  }
  if (record.original_filename && /[^A-Za-z0-9._-]/.test(record.original_filename)) {
    warnings.push({
      code: 'SPECIAL_FILENAME_CHARS',
      level: 'info',
      message: '原片名含特殊字符，时间线逐字引用，请勿在电脑上改名',
      auto_fix: 'verbatim_filename_reference',
    });
  }
  return warnings;
}

function buildIntake(input = {}) {
  const { file, probe, valleys, outputs } = input || {};
  const now = input.now || new Date().toISOString();

  const fileObj = file && typeof file === 'object' ? file : {};
  const localPath = typeof file === 'string'
    ? file
    : String(fileObj.path || fileObj.local_path || '');
  const { dir, name } = splitPath(localPath);
  const originalFilename = String(fileObj.name || fileObj.original_filename || name || '');
  const localDir = String(fileObj.dir || fileObj.local_dir || dir || '');

  const probeObj = probe && typeof probe === 'object' ? probe : {};
  const streams = Array.isArray(probeObj.streams) ? probeObj.streams : [];
  const format = probeObj.format && typeof probeObj.format === 'object' ? probeObj.format : {};
  const videoStreams = streams.filter(
    (s) => s && s.codec_type === 'video' && !(s.disposition && s.disposition.attached_pic === 1),
  );
  const audioStreams = streams.filter((s) => s && s.codec_type === 'audio');
  const vs = videoStreams[0] || null;
  const as = audioStreams[0] || null;
  // 简化 probe（无 streams 时直接读同名字段）。
  const simple = streams.length === 0 ? probeObj : {};

  const readable = streams.length > 0
    || Boolean(simple.video_codec || simple.audio_codec || simple.width || simple.duration_seconds);

  const formatNames = String(format.format_name || '')
    .split(',').map((s) => s.trim().toLowerCase()).filter(Boolean);
  const extContainer = extensionOf(originalFilename);
  const container = String(
    simple.container
    || (extContainer && (formatNames.length === 0 || formatNames.includes(extContainer) || formatNames.includes('mp4'))
      ? extContainer
      : (formatNames[0] || extContainer)),
  ).toLowerCase();

  // 帧率与 VFR 双检（r_frame_rate 与 avg_frame_rate 明显不一致判 VFR）。
  const rRateRaw = vs ? String(vs.r_frame_rate || '').trim() : '';
  const aRateRaw = vs ? String(vs.avg_frame_rate || '').trim() : '';
  const rFps = parseRatio(rRateRaw);
  const aFps = parseRatio(aRateRaw);
  const isVfr = Boolean(rFps && aFps && Math.abs(rFps - aFps) > 0.25)
    || String(simple.frame_rate_mode || '').toUpperCase() === 'VFR';
  const chosenRaw = isVfr && aFps ? aRateRaw : (rFps ? rRateRaw : aRateRaw);
  const fpsFloat = round(
    parseRatio(simple.fps_float) || parseRatio(chosenRaw) || rFps || aFps || 30,
    4,
  );
  const frameRate = String(
    simple.frame_rate
    || (chosenRaw && chosenRaw.includes('/') && !chosenRaw.endsWith('/0')
      ? chosenRaw
      : `${Math.round(fpsFloat)}/1`),
  );
  const nominalTimebase = Math.max(1, Math.round(fpsFloat));
  const isNtsc = Math.abs((nominalTimebase * 1000) / 1001 - fpsFloat) < 0.05;

  let durationSeconds = 0;
  for (const candidate of [
    simple.duration_seconds, format.duration,
    vs && vs.duration, as && as.duration,
  ]) {
    const value = toFiniteNumber(candidate, 0);
    if (value > 0) { durationSeconds = value; break; }
  }
  durationSeconds = round(durationSeconds, 3);

  let totalFrames = durationSeconds > 0 ? Math.round(durationSeconds * fpsFloat) : 0;
  const nbFrames = vs && /^\d+$/.test(String(vs.nb_frames || '').trim())
    ? Number(vs.nb_frames) : 0;
  if (nbFrames > 0 && (totalFrames <= 0 || Math.abs(nbFrames - totalFrames) <= 2)) {
    totalFrames = nbFrames;
    if (durationSeconds <= 0) durationSeconds = round(nbFrames / fpsFloat, 3);
  }
  if (simple.total_frames) totalFrames = Math.max(0, Math.round(toFiniteNumber(simple.total_frames, totalFrames)));

  const width = Math.max(0, Math.round(toFiniteNumber(vs ? vs.width : simple.width, 0)));
  const height = Math.max(0, Math.round(toFiniteNumber(vs ? vs.height : simple.height, 0)));
  const sarRaw = vs ? String(vs.sample_aspect_ratio || '').trim() : String(simple.sar || '');
  const sar = sarRaw && sarRaw !== '0:1' && sarRaw !== 'N/A' ? sarRaw : '1:1';
  const darRaw = vs ? String(vs.display_aspect_ratio || '').trim() : String(simple.dar || '');
  const dar = darRaw && darRaw !== '0:1' && darRaw !== 'N/A'
    ? darRaw
    : (width > 0 && height > 0 ? `${width}:${height}` : '9:16');

  let rotation = normalizeRotation(simple.rotation);
  if (vs) {
    const tagRotate = vs.tags && vs.tags.rotate;
    if (tagRotate !== undefined && /^-?\d+$/.test(String(tagRotate).trim())) {
      rotation = normalizeRotation(tagRotate);
    }
    for (const sideData of vs.side_data_list || []) {
      if (sideData && sideData.rotation !== undefined) {
        const rot = normalizeRotation(sideData.rotation);
        if (rot !== 0) rotation = rot;
      }
    }
  }

  const { displayWidth, displayHeight, v1ScalePercent } = displayDimensions(
    width, height, rotation, sar,
  );

  const bitDepth = simple.bit_depth !== undefined && simple.bit_depth !== null
    ? Math.round(toFiniteNumber(simple.bit_depth, 8))
    : inferBitDepth(vs);
  const colorField = (raw) => {
    const text = String(raw || '').trim().toLowerCase();
    return text && text !== 'unknown' ? text : 'bt709';
  };
  const primaries = colorField(vs ? vs.color_primaries : simple.color_space && simple.color_space.primaries);
  const transfer = colorField(vs ? vs.color_transfer : simple.color_space && simple.color_space.transfer);
  const matrix = colorField(vs ? vs.color_space : simple.color_space && simple.color_space.matrix);
  const isHdr = ['arib-std-b67', 'smpte2084', 'hlg', 'pq'].includes(transfer)
    || (primaries === 'bt2020' && (bitDepth || 8) >= 10)
    || Boolean(simple.color_space && simple.color_space.hdr);

  // 起始时间码：视频流标签 -> 数据流标签 -> 容器标签。
  let tcString = '';
  if (vs && vs.tags && vs.tags.timecode) tcString = String(vs.tags.timecode).trim();
  if (!tcString) {
    const dataStream = streams.find((s) => s && s.codec_type === 'data' && s.tags && s.tags.timecode);
    if (dataStream) tcString = String(dataStream.tags.timecode).trim();
  }
  if (!tcString && format.tags && format.tags.timecode) {
    tcString = String(format.tags.timecode).trim();
  }
  if (!tcString && simple.start_timecode && simple.start_timecode.string) {
    tcString = String(simple.start_timecode.string).trim();
  }
  let tcFrame = parseTimecodeFrame(tcString, nominalTimebase);
  if (tcFrame === null) {
    tcString = '00:00:00:00';
    tcFrame = 0;
  }

  const valleyInfo = normalizeValleys(valleys);
  const simpleAudio = simple.audio && typeof simple.audio === 'object' ? simple.audio : {};
  const audioBitDepthRaw = as
    ? [as.bits_per_raw_sample, as.bits_per_sample].find(
      (v) => v !== undefined && /^\d+$/.test(String(v).trim()) && Number(v) > 0,
    )
    : simpleAudio.bit_depth;

  const record = {
    readable,
    segment_index: Math.max(
      1,
      Math.round(toFiniteNumber(
        input.segmentIndex ?? input.segment_index ?? fileObj.segmentIndex ?? fileObj.segment_index,
        1,
      )) || 1,
    ),
    original_filename: originalFilename,
    local_dir: localDir,
    local_path: localPath,
    file_size_bytes: Math.max(0, Math.round(toFiniteNumber(
      fileObj.size ?? fileObj.file_size_bytes ?? format.size,
      0,
    ))),
    container,
    video_codec: String(vs ? vs.codec_name || '' : simple.video_codec || '').trim().toLowerCase(),
    codec_profile_level: profileLevel(vs) || String(simple.codec_profile_level || ''),
    pixel_format: String(vs ? vs.pix_fmt || '' : simple.pixel_format || '').trim().toLowerCase(),
    bit_depth: bitDepth,
    color_space: { primaries, transfer, matrix, hdr: isHdr },
    frame_rate_mode: isVfr ? 'VFR' : 'CFR',
    frame_rate: frameRate,
    fps_float: fpsFloat,
    video_bitrate: (() => {
      const raw = vs && vs.bit_rate !== undefined ? vs.bit_rate : format.bit_rate;
      return raw !== undefined && /^\d+$/.test(String(raw).trim()) ? Number(raw) : null;
    })(),
    audio: {
      codec: String(as ? as.codec_name || '' : simpleAudio.codec || simple.audio_codec || '')
        .trim().toLowerCase(),
      sample_rate: Math.max(0, Math.round(toFiniteNumber(
        as ? as.sample_rate : simpleAudio.sample_rate, 0,
      ))),
      channels: Math.max(0, Math.round(toFiniteNumber(
        as ? as.channels : simpleAudio.channels, 0,
      ))),
      bit_depth: audioBitDepthRaw !== undefined && audioBitDepthRaw !== null
        ? Number(audioBitDepthRaw) : null,
      track_count: audioStreams.length || Math.round(toFiniteNumber(simpleAudio.track_count, 0)),
      level_mean_db: valleyInfo.levelMeanDb
        ?? (typeof simpleAudio.level_mean_db === 'number' ? simpleAudio.level_mean_db : null),
      level_peak_db: valleyInfo.levelPeakDb
        ?? (typeof simpleAudio.level_peak_db === 'number' ? simpleAudio.level_peak_db : null),
    },
    duration_seconds: durationSeconds,
    total_frames: Math.max(0, totalFrames),
    start_timecode: {
      string: tcString,
      frame: tcFrame,
      drop_frame: tcString.includes(';'),
    },
    width,
    height,
    display_width: displayWidth,
    display_height: displayHeight,
    sar,
    dar,
    rotation,
    timebase: vs && vs.time_base ? String(vs.time_base) : `1/${nominalTimebase}`,
    nominal_timebase: nominalTimebase,
    is_ntsc: isNtsc,
    sequence_spec: {
      width: SEQUENCE_WIDTH,
      height: SEQUENCE_HEIGHT,
      v1_scale_percent: v1ScalePercent,
    },
    valley: {
      method: 'rms_v1',
      version: '1.0',
      count: valleyInfo.items.length,
      generated_at: now,
      normalized_for_detection: valleyInfo.normalizedForDetection,
      // items 为本客户端契约字段；intervals 与原工具字段对齐，两者同一份数据。
      items: valleyInfo.items,
      intervals: valleyInfo.items,
    },
    outputs: outputs && typeof outputs === 'object' ? outputs : null,
    intake_warnings: [],
  };
  if (fileObj.content_hash || simple.content_hash) {
    record.content_hash = String(fileObj.content_hash || simple.content_hash);
  }
  record.intake_warnings = buildWarnings(record);
  return record;
}

/** 汇总多段入库记录为 intake_manifest.json 的结构。 */
function buildManifest(items, opts = {}) {
  if (!Array.isArray(items)) {
    throw new TypeError('buildManifest 需要入库记录数组');
  }
  const segments = items.filter((item) => item && typeof item === 'object');
  const firstDir = segments.length > 0 ? String(segments[0].local_dir || '') : '';
  const folderPath = String(opts.folderPath || opts.folder_path || firstDir || '');
  const folderName = String(
    opts.folderName || opts.folder_name || splitPath(folderPath).name || '',
  );
  const warnings = [];
  for (const segment of segments) {
    for (const warning of segment.intake_warnings || []) {
      warnings.push({
        segment_index: segment.segment_index,
        original_filename: segment.original_filename,
        ...warning,
      });
    }
  }
  return {
    schema_version: '1.0',
    generated_at: opts.now || new Date().toISOString(),
    folder_name: folderName,
    folder_path: folderPath,
    segment_count: segments.length,
    total_duration_seconds: round(
      segments.reduce((sum, s) => sum + toFiniteNumber(s.duration_seconds, 0), 0),
      3,
    ),
    total_frames: segments.reduce((sum, s) => sum + Math.round(toFiniteNumber(s.total_frames, 0)), 0),
    segments,
    intake_warnings: warnings,
  };
}

/** 文本体检报告（入库检查报告.txt）；入参为记录数组或 buildManifest 的结果。 */
function buildReport(itemsOrManifest, opts = {}) {
  const manifest = Array.isArray(itemsOrManifest)
    ? buildManifest(itemsOrManifest, opts)
    : (itemsOrManifest && typeof itemsOrManifest === 'object'
      ? itemsOrManifest
      : buildManifest([], opts));
  const segments = manifest.segments || [];

  const lines = [
    '视频素材入库体检报告',
    '====================',
    `文件夹：${manifest.folder_name || '-'}`,
    `本地目录：${manifest.folder_path || '-'}`,
    `素材段数：${manifest.segment_count ?? segments.length} 段`,
    `总时长：${toFiniteNumber(manifest.total_duration_seconds, 0).toFixed(3)}s`
      + `（共 ${manifest.total_frames ?? 0} 帧）`,
    '画幅基准：序列统一 1080x1920 满幅缩放（原片只读不改名不删除）',
    '说明：同名产物（入库 JSON / 报告 / MP3 / CSV）会直接覆盖上一轮产物，原片不受影响。',
    '',
    '逐段规格明细',
    '------------',
  ];

  if (segments.length === 0) {
    lines.push('（无素材）');
  }
  for (const segment of segments) {
    const audio = segment.audio || {};
    const meanText = typeof audio.level_mean_db === 'number'
      ? `${audio.level_mean_db.toFixed(1)}dB` : '-';
    const displayWidth = segment.display_width || segment.width || 0;
    const displayHeight = segment.display_height || segment.height || 0;
    const scale = segment.sequence_spec
      ? toFiniteNumber(segment.sequence_spec.v1_scale_percent, 100) : 100;
    const valleyCount = segment.valley ? segment.valley.count || 0 : 0;
    const bigCount = segment.valley && Array.isArray(segment.valley.items)
      ? segment.valley.items.filter((item) => item.category === '大气口').length
      : 0;
    lines.push(
      `段${segment.segment_index} ${segment.original_filename || '-'}`
      + ` | ${segment.video_codec || 'audio'}/${segment.frame_rate_mode || 'CFR'} ${segment.frame_rate || '-'}`
      + ` | ${displayWidth}x${displayHeight} → V1缩放 ${scale.toFixed(2)}%`
      + ` | 起始时间码 ${(segment.start_timecode && segment.start_timecode.string) || '00:00:00:00'}`
      + ` | ${toFiniteNumber(segment.duration_seconds, 0).toFixed(3)}s (${segment.total_frames || 0}帧)`
      + ` | 音频 ${audio.codec || '无'}/${audio.sample_rate || 0}Hz/${audio.channels || 0}ch (${meanText})`
      + ` | 气口 ${valleyCount} 处（大气口 ${bigCount} 处）`,
    );
  }

  lines.push('', '入库提示与自动修正建议', '----------------------');
  const warnings = manifest.intake_warnings || [];
  if (warnings.length === 0) {
    lines.push('- 全部素材常规编码与画幅均无特殊风险提示。');
  } else {
    for (const warning of warnings) {
      const tag = warning.level === 'warn' ? '警告' : '提示';
      lines.push(
        `- [${tag} · 段${warning.segment_index ?? 1} ${warning.original_filename || ''}] `
        + `${warning.code || ''}：${warning.message || ''}`,
      );
    }
  }
  lines.push('');
  return lines.join('\n');
}

/** 波谷 CSV（模式 7 产物）：index,start,end,duration,category。 */
function buildValleyCsv(valleys) {
  const { items } = normalizeValleys(valleys);
  const lines = ['index,start,end,duration,category'];
  for (const item of items) {
    lines.push(
      `${item.index},${item.start.toFixed(3)},${item.end.toFixed(3)},`
      + `${item.duration.toFixed(3)},${item.category}`,
    );
  }
  return `${lines.join('\n')}\n`;
}

/**
 * 把各种 PCM 入参归一成 Float64Array（振幅 -1..1）：
 * - Float32Array / Float64Array：已是归一化浮点；
 * - Int16Array：s16 采样，除以 32768；
 * - Buffer / Uint8Array：s16le 字节流（ffmpeg 解码直出）；
 * - 普通数字数组：绝对值都 <=1.5 按浮点，否则按 s16。
 */
function samplesToFloat(samples) {
  if (samples === null || samples === undefined) return new Float64Array(0);
  if (samples instanceof Float32Array || samples instanceof Float64Array) {
    return Float64Array.from(samples);
  }
  if (samples instanceof Int16Array) {
    const out = new Float64Array(samples.length);
    for (let i = 0; i < samples.length; i += 1) out[i] = samples[i] / 32768;
    return out;
  }
  if (samples instanceof Uint8Array) { // Buffer 也是 Uint8Array 子类
    const count = Math.floor(samples.length / 2);
    const view = new DataView(samples.buffer, samples.byteOffset, count * 2);
    const out = new Float64Array(count);
    for (let i = 0; i < count; i += 1) out[i] = view.getInt16(i * 2, true) / 32768;
    return out;
  }
  if (Array.isArray(samples)) {
    let maxAbs = 0;
    for (const value of samples) {
      const abs = Math.abs(toFiniteNumber(value, 0));
      if (abs > maxAbs) maxAbs = abs;
    }
    const scale = maxAbs > 1.5 ? 32768 : 1;
    return Float64Array.from(samples, (value) => toFiniteNumber(value, 0) / scale);
  }
  throw new TypeError('PCM 输入必须是 Float32Array / Int16Array / Buffer / 数字数组');
}

/**
 * RMS 气口检测（rms_v1）：按窗口算 RMS 电平，低于阈值的连续窗口
 * 合并为一个气口，短于最短气口的丢弃，>= 大气口阈值标「大气口」。
 *
 * samples：16kHz 单声道 PCM（Float32Array 归一化 / Int16Array / s16le Buffer）。
 * opts（均可调）：
 *   windowMs=20 窗口毫秒；thresholdDb=-35 静音阈值（别名 noiseDb）；
 *   minDurationSec=0.18 最短气口秒（别名 minValleySec）；
 *   bigValleySec=0.40 大气口阈值秒；
 *   normalize=true 整体电平过低（mean < lowLevelThresholdDb=-40dB）时
 *     先增益到 targetNormDb=-23dB 再检测（增益上限 45dB）。
 *
 * 返回 items 数组 [{index,start,end,duration,category}]（秒，3 位小数），
 * 数组上另挂检测元信息：method / levelMeanDb / levelPeakDb /
 * normalizedForDetection。全静音返回整段一个气口，全响/空输入返回 []。
 */
function detectValleysFromPcm(samples, sampleRate = 16000, opts = {}) {
  const options = opts && typeof opts === 'object' ? opts : {};
  const rate = toFiniteNumber(sampleRate, 0);
  if (!(rate > 0)) {
    throw new RangeError(`采样率必须是正数，收到：${String(sampleRate)}`);
  }
  const windowMs = toFiniteNumber(options.windowMs ?? options.window_ms, 20);
  const thresholdDb = toFiniteNumber(
    options.thresholdDb ?? options.noiseDb ?? options.threshold_db,
    -35,
  );
  const minDurationSec = toFiniteNumber(
    options.minDurationSec ?? options.minValleySec ?? options.min_duration,
    0.18,
  );
  const bigValleySec = toFiniteNumber(
    options.bigValleySec ?? options.big_valley_sec,
    BIG_VALLEY_SEC,
  );
  const lowLevelThresholdDb = toFiniteNumber(options.lowLevelThresholdDb, -40);
  const targetNormDb = toFiniteNumber(options.targetNormDb, -23);
  const normalize = options.normalize !== false;

  const empty = [];
  empty.method = 'rms_v1';
  empty.levelMeanDb = null;
  empty.levelPeakDb = null;
  empty.normalizedForDetection = false;

  const pcm = samplesToFloat(samples);
  if (pcm.length === 0) return empty;

  const windowSize = Math.max(1, Math.round((rate * windowMs) / 1000));
  const windowSec = windowSize / rate;
  const fullWindows = Math.floor(pcm.length / windowSize);
  const remainder = pcm.length - fullWindows * windowSize;
  // 尾部不足一个窗口但过半的也算一窗（RMS 按实际采样数算）。
  const windowCount = fullWindows + (remainder >= windowSize / 2 ? 1 : 0);
  if (windowCount === 0) return empty;

  const windowRms = new Float64Array(windowCount);
  let totalSquare = 0;
  let totalCount = 0;
  let peak = 0;
  for (let w = 0; w < windowCount; w += 1) {
    const start = w * windowSize;
    const end = Math.min(pcm.length, start + windowSize);
    let square = 0;
    for (let i = start; i < end; i += 1) {
      const value = pcm[i];
      square += value * value;
      const abs = Math.abs(value);
      if (abs > peak) peak = abs;
    }
    windowRms[w] = Math.sqrt(square / (end - start));
    totalSquare += square;
    totalCount += end - start;
  }

  const overallRms = Math.sqrt(totalSquare / totalCount);
  const levelMeanDb = round(20 * Math.log10(Math.max(overallRms, 1e-6)), 2);
  const levelPeakDb = round(20 * Math.log10(Math.max(peak, 1e-6)), 2);

  let gain = 1;
  let normalizedForDetection = false;
  if (normalize && levelMeanDb < lowLevelThresholdDb && overallRms > 1e-6) {
    const gainDb = Math.min(45, targetNormDb - levelMeanDb);
    gain = 10 ** (gainDb / 20);
    normalizedForDetection = true;
  }

  const thresholdLinear = 10 ** (thresholdDb / 20);
  const totalSec = pcm.length / rate;
  const items = [];
  let silenceStartWindow = -1;

  const flush = (endWindow) => {
    const startSec = silenceStartWindow * windowSec;
    const endSec = endWindow >= windowCount ? totalSec : endWindow * windowSec;
    const duration = endSec - startSec;
    if (duration >= minDurationSec - 1e-6) {
      const start = round(startSec, 3);
      const end = round(endSec, 3);
      const roundedDuration = round(Math.max(0, end - start), 3);
      items.push({
        index: items.length + 1,
        start,
        end,
        duration: roundedDuration,
        category: roundedDuration >= bigValleySec ? '大气口' : '小气口',
      });
    }
    silenceStartWindow = -1;
  };

  for (let w = 0; w < windowCount; w += 1) {
    const isSilence = windowRms[w] * gain < thresholdLinear;
    if (isSilence && silenceStartWindow === -1) {
      silenceStartWindow = w;
    } else if (!isSilence && silenceStartWindow !== -1) {
      flush(w);
    }
  }
  if (silenceStartWindow !== -1) flush(windowCount);

  items.method = 'rms_v1';
  items.levelMeanDb = levelMeanDb;
  items.levelPeakDb = levelPeakDb;
  items.normalizedForDetection = normalizedForDetection;
  return items;
}

module.exports = {
  buildIntake,
  buildManifest,
  buildReport,
  buildValleyCsv,
  detectValleysFromPcm,
};
