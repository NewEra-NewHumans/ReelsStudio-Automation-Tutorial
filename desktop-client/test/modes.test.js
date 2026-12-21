'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');

const {
  EXTRACT_MODES,
  DEFAULT_MODE_ID,
  DEFAULT_SEMITONES,
  getMode,
  modeOutputs,
  pitchRatio,
  atempoChain,
  ffmpegPitchFilter,
  ffmpegPitchArgs,
} = require('../src/lib/modes');

test('7 种模式定义齐全，id 1-7 且 label 非空', () => {
  assert.equal(EXTRACT_MODES.length, 7);
  EXTRACT_MODES.forEach((mode, index) => {
    assert.equal(mode.id, index + 1);
    assert.equal(typeof mode.label, 'string');
    assert.ok(mode.label.length > 0);
    for (const key of ['intake', 'report', 'originalMp3', 'shiftedMp3', 'valleyCsv']) {
      assert.equal(typeof mode.outputs[key], 'boolean', `模式${mode.id} 缺 ${key}`);
    }
  });
  assert.equal(DEFAULT_MODE_ID, 1);
  assert.equal(DEFAULT_SEMITONES, 3.6);
});

test('模式产出映射与原工具一致', () => {
  const expected = {
    1: { intake: true, report: true, originalMp3: true, shiftedMp3: true, valleyCsv: false },
    2: { intake: true, report: false, originalMp3: false, shiftedMp3: true, valleyCsv: false },
    3: { intake: true, report: false, originalMp3: true, shiftedMp3: false, valleyCsv: false },
    4: { intake: true, report: true, originalMp3: false, shiftedMp3: false, valleyCsv: false },
    5: { intake: false, report: false, originalMp3: false, shiftedMp3: true, valleyCsv: false },
    6: { intake: false, report: false, originalMp3: true, shiftedMp3: false, valleyCsv: false },
    7: { intake: true, report: true, originalMp3: false, shiftedMp3: false, valleyCsv: true },
  };
  for (let id = 1; id <= 7; id += 1) {
    assert.deepEqual(modeOutputs(id), expected[id], `模式 ${id}`);
  }
  // 数字字符串也接受；返回副本，改它不污染定义。
  const copy = modeOutputs('7');
  copy.valleyCsv = false;
  assert.equal(modeOutputs(7).valleyCsv, true);
});

test('非法模式 id 抛 RangeError', () => {
  for (const bad of [0, 8, -1, 1.5, 'x', null, undefined, NaN]) {
    assert.throws(() => getMode(bad), RangeError, String(bad));
    assert.throws(() => modeOutputs(bad), RangeError, String(bad));
  }
});

test('pitchRatio：0 半音=1，+12=2，-12=0.5，+3.6 约 1.2311', () => {
  assert.equal(pitchRatio(0), 1);
  assert.equal(pitchRatio(12), 2);
  assert.equal(pitchRatio(-12), 0.5);
  assert.ok(Math.abs(pitchRatio(3.6) - 1.231144) < 1e-5);
  assert.ok(Math.abs(pitchRatio(-3.6) * pitchRatio(3.6) - 1) < 1e-12);
});

test('半音范围校验 -12..+12', () => {
  for (const bad of [12.01, -12.01, 100, NaN, Infinity, 'abc', null]) {
    assert.throws(() => pitchRatio(bad), RangeError, String(bad));
    assert.throws(() => ffmpegPitchFilter(bad), RangeError, String(bad));
  }
  assert.doesNotThrow(() => pitchRatio(12));
  assert.doesNotThrow(() => pitchRatio(-12));
});

test('变音 filter：asetrate+aresample+atempo 且总时长不变', () => {
  for (const semitones of [-12, -3.6, 0, 3.6, 12]) {
    const filter = ffmpegPitchFilter(semitones, { sampleRate: 48000 });
    const match = filter.match(/^asetrate=(\d+),aresample=48000,atempo=([\d.]+)$/);
    assert.ok(match, `filter 形状不对：${filter}`);
    const shiftedRate = Number(match[1]);
    const tempo = Number(match[2]);
    // asetrate 使时长变为 48000/shiftedRate 倍，atempo 使时长变为 1/tempo 倍，
    // 两者乘积为 1 => 总时长不变。
    assert.ok(Math.abs((48000 / shiftedRate) / tempo - 1) < 1e-5, filter);
    // 音调倍率接近目标频率比（采样率取整带来的误差极小）。
    assert.ok(Math.abs(shiftedRate / 48000 - pitchRatio(semitones)) < 1e-4, filter);
    assert.ok(tempo >= 0.5 && tempo <= 100, `atempo 超出单级范围：${filter}`);
  }
});

test('变音 filter：默认采样率 48000，可指定 44100', () => {
  assert.match(ffmpegPitchFilter(3.6), /aresample=48000/);
  assert.match(ffmpegPitchFilter(3.6, { sampleRate: 44100 }), /aresample=44100/);
  assert.throws(() => ffmpegPitchFilter(3.6, { sampleRate: 0 }), RangeError);
  assert.throws(() => ffmpegPitchFilter(3.6, { sampleRate: 44.1 }), RangeError);
});

test('rubberband 路线与 ffmpegPitchArgs', () => {
  const filter = ffmpegPitchFilter(3.6, { rubberband: true });
  assert.match(filter, /^rubberband=pitch=1\.231144$/);
  assert.deepEqual(ffmpegPitchArgs(0), ['-af', 'asetrate=48000,aresample=48000,atempo=1']);
});

test('atempoChain：单级范围 0.5-100，超出拆多级且乘积不变', () => {
  assert.deepEqual(atempoChain(1), [1]);
  assert.deepEqual(atempoChain(0.5), [0.5]);
  assert.deepEqual(atempoChain(100), [100]);
  for (const tempo of [0.25, 0.1, 0.01, 200, 10000]) {
    const stages = atempoChain(tempo);
    for (const stage of stages) {
      assert.ok(stage >= 0.5 && stage <= 100, `${tempo} -> ${stages}`);
    }
    const product = stages.reduce((a, b) => a * b, 1);
    assert.ok(Math.abs(product - tempo) / tempo < 1e-9, `${tempo} -> ${stages}`);
  }
  assert.throws(() => atempoChain(0), RangeError);
  assert.throws(() => atempoChain(-1), RangeError);
});
