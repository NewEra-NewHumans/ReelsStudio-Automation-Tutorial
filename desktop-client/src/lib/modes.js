'use strict';

/**
 * 本地提取的 7 种模式定义与变音（保持时长）ffmpeg filter 生成。
 * 纯函数、零依赖，不依赖 electron / ffmpeg 是否存在。
 *
 * 模式产出对齐原本地提取工具：
 *   1 入库 JSON + 体检报告 + 原声 MP3 + 变音 MP3（默认）
 *   2 入库 JSON + 变音 MP3
 *   3 入库 JSON + 原声 MP3
 *   4 仅入库 JSON + 体检报告
 *   5 仅变音 MP3
 *   6 仅原声 MP3
 *   7 入库 JSON + 体检报告 + 波谷 CSV（对接旧流程）
 */

const DEFAULT_MODE_ID = 1;
const DEFAULT_SEMITONES = 3.6;
const MIN_SEMITONES = -12;
const MAX_SEMITONES = 12;

function defineMode(id, label, outputs) {
  return Object.freeze({
    id,
    label,
    outputs: Object.freeze({
      intake: Boolean(outputs.intake),
      report: Boolean(outputs.report),
      originalMp3: Boolean(outputs.originalMp3),
      shiftedMp3: Boolean(outputs.shiftedMp3),
      valleyCsv: Boolean(outputs.valleyCsv),
    }),
  });
}

const EXTRACT_MODES = Object.freeze([
  defineMode(1, '全套：入库 JSON + 体检报告 + 原声 MP3 + 变音 MP3', {
    intake: true, report: true, originalMp3: true, shiftedMp3: true,
  }),
  defineMode(2, '入库 JSON + 变音 MP3', {
    intake: true, shiftedMp3: true,
  }),
  defineMode(3, '入库 JSON + 原声 MP3', {
    intake: true, originalMp3: true,
  }),
  defineMode(4, '仅入库 JSON + 体检报告', {
    intake: true, report: true,
  }),
  defineMode(5, '仅变音 MP3', {
    shiftedMp3: true,
  }),
  defineMode(6, '仅原声 MP3', {
    originalMp3: true,
  }),
  defineMode(7, '入库 JSON + 体检报告 + 波谷 CSV', {
    intake: true, report: true, valleyCsv: true,
  }),
]);

/** 把模式 id 归一为整数；接受数字或数字字符串，非法返回 null。 */
function normalizeModeId(id) {
  if (typeof id === 'string' && /^\s*\d+\s*$/.test(id)) id = Number(id);
  if (typeof id !== 'number' || !Number.isInteger(id)) return null;
  return id >= 1 && id <= EXTRACT_MODES.length ? id : null;
}

/** 取模式定义；非法 id 抛 RangeError。 */
function getMode(id) {
  const normalized = normalizeModeId(id);
  if (normalized === null) {
    throw new RangeError(`提取模式必须是 1-${EXTRACT_MODES.length} 的整数，收到：${String(id)}`);
  }
  return EXTRACT_MODES[normalized - 1];
}

/** 取某模式的产出开关（返回副本，改它不影响模式定义）。 */
function modeOutputs(id) {
  return { ...getMode(id).outputs };
}

/** 校验半音数：有限数字且在 -12..+12 之间，否则抛 RangeError。 */
function validateSemitones(semitones) {
  const value = typeof semitones === 'string' && semitones.trim() !== ''
    ? Number(semitones)
    : semitones;
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new RangeError(`变音半音数必须是数字，收到：${String(semitones)}`);
  }
  if (value < MIN_SEMITONES || value > MAX_SEMITONES) {
    throw new RangeError(
      `变音半音数必须在 ${MIN_SEMITONES}..+${MAX_SEMITONES} 之间，收到：${value}`,
    );
  }
  return value;
}

/** 半音数 -> 频率比（+12 半音 = 2 倍，-12 = 0.5 倍）。 */
function pitchRatio(semitones) {
  return Math.pow(2, validateSemitones(semitones) / 12);
}

/**
 * 把总变速倍率拆成 atempo 链：单级 atempo 只接受 0.5..100，
 * 超出范围时用多级串联（各级乘积等于总倍率）。
 */
function atempoChain(tempo) {
  if (typeof tempo !== 'number' || !Number.isFinite(tempo) || tempo <= 0) {
    throw new RangeError(`atempo 倍率必须是正数，收到：${String(tempo)}`);
  }
  const stages = [];
  let rest = tempo;
  while (rest < 0.5) {
    stages.push(0.5);
    rest /= 0.5;
  }
  while (rest > 100) {
    stages.push(100);
    rest /= 100;
  }
  stages.push(rest);
  return stages;
}

function formatNumber(value) {
  // 足够精度且不带多余尾随零，避免 filter 字符串出现科学计数法。
  return String(Number(value.toFixed(6)));
}

/**
 * 生成保持时长的变音 filter 字符串。
 *
 * 默认路线：asetrate 把采样率乘以频率比（音调随之变化、时长反向变化），
 * aresample 拉回原采样率，再用 atempo=1/频率比 把时长补回原样。
 * opts.rubberband=true 时改用 rubberband=pitch=频率比（需 ffmpeg 编译了
 * librubberband，调用方确认可用后再传；不可用时不传即自动回退默认路线）。
 *
 * opts.sampleRate：源音频采样率，默认 48000。asetrate 的目标采样率取整，
 * atempo 按取整后的实际倍率计算，保证总时长严格不变。
 */
function ffmpegPitchFilter(semitones, opts = {}) {
  const ratio = pitchRatio(semitones);
  if (opts && opts.rubberband) {
    return `rubberband=pitch=${formatNumber(ratio)}`;
  }
  const sampleRate = opts && opts.sampleRate !== undefined ? opts.sampleRate : 48000;
  if (!Number.isInteger(sampleRate) || sampleRate <= 0) {
    throw new RangeError(`采样率必须是正整数，收到：${String(sampleRate)}`);
  }
  const shiftedRate = Math.max(1, Math.round(sampleRate * ratio));
  const tempo = sampleRate / shiftedRate;
  const parts = [`asetrate=${shiftedRate}`, `aresample=${sampleRate}`];
  for (const stage of atempoChain(tempo)) {
    parts.push(`atempo=${formatNumber(stage)}`);
  }
  return parts.join(',');
}

/** 同上，但返回可直接拼进 spawn 参数数组的 ['-af', filter]。 */
function ffmpegPitchArgs(semitones, opts = {}) {
  return ['-af', ffmpegPitchFilter(semitones, opts)];
}

module.exports = {
  EXTRACT_MODES,
  DEFAULT_MODE_ID,
  DEFAULT_SEMITONES,
  MIN_SEMITONES,
  MAX_SEMITONES,
  getMode,
  modeOutputs,
  validateSemitones,
  pitchRatio,
  atempoChain,
  ffmpegPitchFilter,
  ffmpegPitchArgs,
};
