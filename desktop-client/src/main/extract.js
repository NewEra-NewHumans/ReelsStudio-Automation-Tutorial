'use strict';

const fs = require('fs');
const path = require('path');
const { runCommand, atomicWriteFile, libFn, requireLibFn, redact } = require('./util');
const { checkEnv, ffmpegMissingMessage } = require('./env');

/**
 * 本地提取真实实现：ffprobe 探测、ffmpeg 原声/变音 MP3、PCM 解码后调 lib 气口检测、
 * 写 intake/manifest/报告/CSV。输出到源文件同目录 气口波谷提取结果/，原片只读。
 * 同名产物直接覆盖（产物非原片），报告中注明。
 */

const OUTPUT_DIR_NAME = '气口波谷提取结果';

function normalizeOutputs(raw) {
  const out = { intake: false, report: false, originalMp3: false, shiftedMp3: false, valleyCsv: false, manifest: false };
  if (Array.isArray(raw)) {
    for (const k of raw) {
      if (k in out) out[k] = true;
      if (k === 'original') out.originalMp3 = true;
      if (k === 'shifted' || k === 'pitchMp3') out.shiftedMp3 = true;
      if (k === 'csv') out.valleyCsv = true;
    }
    return out;
  }
  if (raw && typeof raw === 'object') {
    out.intake = !!raw.intake;
    out.report = !!raw.report;
    out.originalMp3 = !!(raw.originalMp3 || raw.original);
    out.shiftedMp3 = !!(raw.shiftedMp3 || raw.shifted || raw.pitchMp3);
    out.valleyCsv = !!(raw.valleyCsv || raw.csv);
    out.manifest = !!raw.manifest;
  }
  return out;
}

function pitchFilter(semitones, sampleRate) {
  const fn = libFn('modes', ['ffmpegPitchFilter', 'ffmpegPitchArgs', 'pitchFilter', 'buildPitchFilter']);
  if (fn) {
    const produced = fn(semitones, { sampleRate });
    if (typeof produced === 'string' && produced.trim()) return produced.trim();
    if (Array.isArray(produced)) {
      const idx = produced.indexOf('-af');
      if (idx >= 0 && produced[idx + 1]) return String(produced[idx + 1]);
      const joined = produced.map(String).join(',');
      if (joined.trim()) return joined;
    }
    if (produced && typeof produced === 'object' && typeof produced.filter === 'string') return produced.filter;
  }
  // 回退：asetrate 改音高 + aresample + atempo 拉回时长（时长不变）
  const ratioFn = libFn('modes', 'pitchRatio');
  const ratio = ratioFn ? Number(ratioFn(semitones)) : Math.pow(2, semitones / 12);
  const sr = sampleRate || 44100;
  const tempo = 1 / ratio;
  // atempo 单级范围 0.5–2.0，超出时串联
  const tempos = [];
  let rest = tempo;
  while (rest < 0.5) { tempos.push(0.5); rest /= 0.5; }
  while (rest > 2.0) { tempos.push(2.0); rest /= 2.0; }
  tempos.push(rest);
  const tempoPart = tempos.map((t) => `atempo=${t.toFixed(6)}`).join(',');
  return `asetrate=${Math.round(sr * ratio)},aresample=${sr},${tempoPart}`;
}

async function runFfmpeg(ffmpeg, args, emitLog, { binaryStdout = false } = {}) {
  const result = await runCommand({
    cmd: ffmpeg.cmd,
    args,
    binaryStdout,
    onLine: binaryStdout ? undefined : (line) => { if (emitLog) emitLog('extract', redact(line)); },
  });
  return result;
}

function ffmpegTail(result) {
  const tail = (result.tail || result.stderr || '').trim();
  return tail ? `\n${tail.split('\n').slice(-8).join('\n')}` : '';
}

async function probeFile(ffprobe, file) {
  const result = await runCommand({
    cmd: ffprobe.cmd,
    args: ['-v', 'error', '-protocol_whitelist', 'file,pipe', '-show_format', '-show_streams', '-of', 'json', file],
    timeoutMs: 60000,
  });
  if (result.exitCode !== 0) {
    throw new Error(`ffprobe 探测失败（退出码 ${result.exitCode}）${ffmpegTail(result)}`);
  }
  try {
    return JSON.parse(result.stdout);
  } catch (_) {
    throw new Error('ffprobe 输出无法解析，文件可能已损坏');
  }
}

function audioStream(probe) {
  const streams = (probe && probe.streams) || [];
  return streams.find((s) => s.codec_type === 'audio') || null;
}
function videoStream(probe) {
  const streams = (probe && probe.streams) || [];
  return streams.find((s) => s.codec_type === 'video') || null;
}

async function decodePcm16k(ffmpeg, file) {
  const result = await runFfmpeg(ffmpeg, [
    '-v', 'error', '-protocol_whitelist', 'file,pipe', '-i', file, '-vn', '-ac', '1', '-ar', '16000', '-f', 's16le', '-',
  ], null, { binaryStdout: true });
  if (result.exitCode !== 0) {
    throw new Error(`音频解码失败（退出码 ${result.exitCode}）${ffmpegTail(result)}`);
  }
  const buf = result.stdout;
  const usable = buf.length - (buf.length % 2);
  const samples = new Int16Array(usable / 2);
  for (let i = 0; i < samples.length; i += 1) samples[i] = buf.readInt16LE(i * 2);
  return samples;
}

function valleyItems(valleys) {
  if (Array.isArray(valleys)) return valleys;
  if (valleys && Array.isArray(valleys.items)) return valleys.items;
  if (valleys && Array.isArray(valleys.valleys)) return valleys.valleys;
  return [];
}

function buildCsv(valleys) {
  const lines = ['start,end,duration,category'];
  for (const item of valleyItems(valleys)) {
    const start = Number(item.start ?? item.start_seconds ?? 0);
    const end = Number(item.end ?? item.end_seconds ?? 0);
    const duration = Number(item.duration ?? item.duration_seconds ?? (end - start));
    const category = String(item.category ?? item.type ?? '').replace(/[,\r\n]/g, ' ');
    lines.push(`${start.toFixed(3)},${end.toFixed(3)},${duration.toFixed(3)},${category}`);
  }
  return lines.join('\n') + '\n';
}

// lib intake 缺失时的回退（字段按 CONTRACT.md 对齐 intake_probe.py）
function fallbackIntake({ file, probe, valleys, outputs, index }) {
  const format = (probe && probe.format) || {};
  const video = videoStream(probe);
  const audio = audioStream(probe);
  let frameRate = null;
  if (video && video.avg_frame_rate && video.avg_frame_rate.includes('/')) {
    const [n, d] = video.avg_frame_rate.split('/').map(Number);
    if (d) frameRate = n / d;
  }
  const items = valleyItems(valleys);
  let size = null;
  try { size = fs.statSync(file).size; } catch (_) {}
  return {
    segment_index: index,
    original_filename: path.basename(file),
    local_dir: path.dirname(file),
    local_path: file,
    file_size_bytes: size,
    container: format.format_name || null,
    video_codec: video ? video.codec_name : null,
    width: video ? video.width : null,
    height: video ? video.height : null,
    duration_seconds: format.duration ? Number(format.duration) : null,
    frame_rate: frameRate,
    audio: audio ? {
      codec: audio.codec_name || null,
      sample_rate: audio.sample_rate ? Number(audio.sample_rate) : null,
      channels: audio.channels || null,
    } : null,
    valley: { method: 'rms_v1', count: items.length, items },
    outputs: outputs || {},
  };
}

async function extractFiles({ files, mode, semitones }, emitLog) {
  const modeOutputs = requireLibFn('modes', 'modeOutputs', '提取模式');
  const outputsWanted = normalizeOutputs(modeOutputs(mode));
  if (!Object.values(outputsWanted).some(Boolean)) {
    throw new Error(`提取模式 ${mode} 没有定义任何产出，请换一个模式`);
  }

  const env = await checkEnv(false);
  if (!env.ffmpeg.ok || !env.ffprobe.ok) {
    throw new Error(ffmpegMissingMessage());
  }
  const ffmpeg = env.ffmpeg;
  const ffprobe = env.ffprobe;

  const needsProbe = outputsWanted.intake || outputsWanted.report || outputsWanted.valleyCsv || outputsWanted.shiftedMp3;
  const needsValleys = outputsWanted.intake || outputsWanted.report || outputsWanted.valleyCsv;

  const results = [];
  // 按输出目录分组收集 intake，供 manifest/报告汇总
  const groups = new Map(); // outDir -> {items:[], report:bool, manifest:bool}

  for (let index = 0; index < files.length; index += 1) {
    const file = files[index];
    const outputs = [];
    try {
      const stat = fs.statSync(file);
      if (!stat.isFile()) throw new Error('不是文件');
      const outDir = path.join(path.dirname(file), OUTPUT_DIR_NAME);
      fs.mkdirSync(outDir, { recursive: true });
      const base = path.parse(file).name || 'output';
      if (emitLog) emitLog('extract', `处理 ${path.basename(file)} → ${outDir}`);

      let probe = null;
      if (needsProbe) probe = await probeFile(ffprobe, file);
      const audio = probe ? audioStream(probe) : null;
      if ((outputsWanted.originalMp3 || outputsWanted.shiftedMp3 || needsValleys) && probe && !audio) {
        throw new Error('该文件没有音轨，无法提取音频/气口');
      }

      const planned = {
        intake: outputsWanted.intake ? path.join(outDir, `${base}_intake.json`) : null,
        originalMp3: outputsWanted.originalMp3 ? path.join(outDir, `${base}_原声.mp3`) : null,
        shiftedMp3: outputsWanted.shiftedMp3 ? path.join(outDir, `${base}_变音.mp3`) : null,
        valleyCsv: outputsWanted.valleyCsv ? path.join(outDir, `${base}_气口.csv`) : null,
      };

      if (planned.originalMp3) {
        const r = await runFfmpeg(ffmpeg, [
          '-y', '-v', 'error', '-protocol_whitelist', 'file,pipe', '-i', file, '-vn', '-codec:a', 'libmp3lame', '-b:a', '192k', planned.originalMp3,
        ], emitLog);
        if (r.exitCode !== 0) throw new Error(`原声 MP3 提取失败（退出码 ${r.exitCode}）${ffmpegTail(r)}`);
        outputs.push(planned.originalMp3);
        if (emitLog) emitLog('extract', `已生成原声 MP3：${path.basename(planned.originalMp3)}`);
      }

      if (planned.shiftedMp3) {
        const sampleRate = audio && audio.sample_rate ? Number(audio.sample_rate) : 44100;
        const filter = pitchFilter(semitones, sampleRate);
        const r = await runFfmpeg(ffmpeg, [
          '-y', '-v', 'error', '-protocol_whitelist', 'file,pipe', '-i', file, '-vn', '-af', filter,
          '-codec:a', 'libmp3lame', '-b:a', '192k', planned.shiftedMp3,
        ], emitLog);
        if (r.exitCode !== 0) throw new Error(`变音 MP3 生成失败（退出码 ${r.exitCode}）${ffmpegTail(r)}`);
        outputs.push(planned.shiftedMp3);
        if (emitLog) emitLog('extract', `已生成变音 MP3（${semitones > 0 ? '+' : ''}${semitones} 半音，时长不变）：${path.basename(planned.shiftedMp3)}`);
      }

      let valleys = null;
      if (needsValleys) {
        const detect = requireLibFn('intake', ['detectValleysFromPcm', 'detectValleys'], '气口检测');
        const samples = await decodePcm16k(ffmpeg, file);
        if (samples.length === 0) throw new Error('音频解码结果为空，无法检测气口');
        valleys = await detect(samples, 16000, { sampleRate: 16000 });
        if (emitLog) emitLog('extract', `气口检测完成：${valleyItems(valleys).length} 处`);
      }

      let intakeObj = null;
      if (outputsWanted.intake || outputsWanted.report || outputsWanted.manifest) {
        const buildIntake = libFn('intake', 'buildIntake');
        const input = { file, probe, valleys, outputs: planned, index, segmentIndex: index, segment_index: index };
        intakeObj = buildIntake ? await buildIntake(input) : fallbackIntake(input);
      }

      if (planned.intake && intakeObj) {
        atomicWriteFile(planned.intake, JSON.stringify(intakeObj, null, 2) + '\n');
        outputs.push(planned.intake);
      }
      if (planned.valleyCsv) {
        const buildValleyCsv = libFn('intake', 'buildValleyCsv');
        const csv = buildValleyCsv ? String(await buildValleyCsv(valleys)) : buildCsv(valleys);
        atomicWriteFile(planned.valleyCsv, csv.endsWith('\n') ? csv : csv + '\n');
        outputs.push(planned.valleyCsv);
      }

      if (intakeObj && (outputsWanted.intake || outputsWanted.report || outputsWanted.manifest)) {
        if (!groups.has(outDir)) groups.set(outDir, { items: [], report: false, manifest: false });
        const group = groups.get(outDir);
        group.items.push(intakeObj);
        if (outputsWanted.report) group.report = true;
        if (outputsWanted.intake || outputsWanted.manifest) group.manifest = true;
      }

      results.push({ file, outputs, outDir });
    } catch (err) {
      const message = redact(err.message || String(err));
      if (emitLog) emitLog('extract', `失败 ${path.basename(file)}：${message}`);
      results.push({ file, outputs, error: message });
    }
  }

  // manifest / 报告（每个输出目录一份）
  for (const [outDir, group] of groups.entries()) {
    try {
      if (group.manifest) {
        const buildManifest = libFn('intake', 'buildManifest');
        const manifest = buildManifest ? await buildManifest(group.items) : { count: group.items.length, items: group.items };
        const manifestPath = path.join(outDir, 'intake_manifest.json');
        atomicWriteFile(manifestPath, JSON.stringify(manifest, null, 2) + '\n');
        attachGroupOutput(results, outDir, manifestPath);
      }
      if (group.report) {
        const buildReport = libFn('intake', 'buildReport');
        let report = buildReport ? await buildReport(group.items) : null;
        if (typeof report !== 'string' || !report.trim()) {
          report = group.items.map((it) => JSON.stringify(it, null, 2)).join('\n\n');
        }
        if (!report.includes('覆盖')) {
          report += '\n\n说明：同名产物直接覆盖（产物非原片）；原片只读，未改名、未删除。\n';
        }
        const reportPath = path.join(outDir, '入库检查报告.txt');
        atomicWriteFile(reportPath, report.endsWith('\n') ? report : report + '\n');
        attachGroupOutput(results, outDir, reportPath);
      }
    } catch (err) {
      if (emitLog) emitLog('extract', `写入 manifest/报告失败（${outDir}）：${redact(err.message)}`);
      for (const r of results) {
        if (r.outDir === outDir && !r.error) r.error = `manifest/报告写入失败：${redact(err.message)}`;
      }
    }
  }

  for (const r of results) delete r.outDir;
  return { ok: results.every((r) => !r.error), results };
}

function attachGroupOutput(results, outDir, filePath) {
  for (const r of results) {
    if (r.outDir === outDir && !r.error && !r.outputs.includes(filePath)) r.outputs.push(filePath);
  }
}

module.exports = { extractFiles, OUTPUT_DIR_NAME };
