'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');

const {
  buildIntake,
  buildManifest,
  buildReport,
  buildValleyCsv,
  detectValleysFromPcm,
} = require('../src/lib/intake');

const SAMPLE_RATE = 16000;

/** 合成 PCM：按 [秒数, 振幅] 段拼正弦波（振幅 0 = 静音）。 */
function synthPcm(segments, { asInt16 = false } = {}) {
  const total = segments.reduce(
    (sum, [seconds]) => sum + Math.round(seconds * SAMPLE_RATE),
    0,
  );
  const samples = new Float32Array(total);
  let offset = 0;
  for (const [seconds, amplitude] of segments) {
    const count = Math.round(seconds * SAMPLE_RATE);
    for (let i = 0; i < count; i += 1) {
      samples[offset + i] = amplitude * Math.sin((2 * Math.PI * 440 * i) / SAMPLE_RATE);
    }
    offset += count;
  }
  if (!asInt16) return samples;
  return Int16Array.from(samples, (v) => Math.round(v * 32767));
}

test('气口检测：响-静-响 检出 1 个气口（Float32Array）', () => {
  const pcm = synthPcm([[1, 0.5], [0.6, 0], [1, 0.5]]);
  const items = detectValleysFromPcm(pcm, SAMPLE_RATE);
  assert.equal(items.length, 1);
  assert.ok(Math.abs(items[0].start - 1.0) <= 0.02, `start=${items[0].start}`);
  assert.ok(Math.abs(items[0].end - 1.6) <= 0.02, `end=${items[0].end}`);
  assert.ok(Math.abs(items[0].duration - 0.6) <= 0.04);
  assert.equal(items[0].category, '大气口'); // 0.6s >= 0.40s
  assert.equal(items.method, 'rms_v1');
  assert.equal(typeof items.levelMeanDb, 'number');
});

test('气口检测：Int16Array 与 s16le Buffer 结果一致', () => {
  const segments = [[0.5, 0.5], [0.3, 0], [0.5, 0.5]];
  const fromInt16 = detectValleysFromPcm(synthPcm(segments, { asInt16: true }), SAMPLE_RATE);
  const int16 = synthPcm(segments, { asInt16: true });
  const buffer = Buffer.alloc(int16.length * 2);
  int16.forEach((v, i) => buffer.writeInt16LE(v, i * 2));
  const fromBuffer = detectValleysFromPcm(buffer, SAMPLE_RATE);

  assert.equal(fromInt16.length, 1);
  assert.equal(fromInt16[0].category, '小气口'); // 0.3s < 0.40s
  assert.deepEqual(
    fromBuffer.map(({ start, end, duration, category }) => ({ start, end, duration, category })),
    fromInt16.map(({ start, end, duration, category }) => ({ start, end, duration, category })),
  );
});

test('气口检测：多个气口、短停顿被最短气口过滤', () => {
  const pcm = synthPcm([
    [0.5, 0.5], [0.5, 0], [0.5, 0.5], [0.1, 0], [0.5, 0.5], [0.25, 0], [0.5, 0.5],
  ]);
  const items = detectValleysFromPcm(pcm, SAMPLE_RATE);
  assert.equal(items.length, 2); // 0.1s 停顿 < 默认最短 0.18s
  assert.equal(items[0].category, '大气口');
  assert.equal(items[1].category, '小气口');
  assert.deepEqual(items.map((i) => i.index), [1, 2]);
});

test('气口检测：参数可调（阈值/最短气口/大气口阈值/窗口）', () => {
  const pcm = synthPcm([[0.5, 0.5], [0.3, 0], [0.5, 0.5]]);
  // 大气口阈值调到 0.25s，0.3s 气口变大气口。
  assert.equal(
    detectValleysFromPcm(pcm, SAMPLE_RATE, { bigValleySec: 0.25 })[0].category,
    '大气口',
  );
  // 最短气口调到 0.5s，0.3s 气口被过滤。
  assert.equal(
    detectValleysFromPcm(pcm, SAMPLE_RATE, { minDurationSec: 0.5 }).length,
    0,
  );
  // 阈值调高：小声段（RMS 约 -33.5dB，默认 -35dB 阈值下不算气口）
  // 在 -30dB 阈值下被当成气口。
  const quiet = synthPcm([[0.5, 0.5], [0.5, 0.03], [0.5, 0.5]]);
  assert.equal(detectValleysFromPcm(quiet, SAMPLE_RATE).length, 0);
  assert.equal(
    detectValleysFromPcm(quiet, SAMPLE_RATE, { thresholdDb: -30, normalize: false }).length,
    1,
  );
  // 窗口可调且不崩。
  assert.equal(detectValleysFromPcm(pcm, SAMPLE_RATE, { windowMs: 10 }).length, 1);
  assert.equal(detectValleysFromPcm(pcm, SAMPLE_RATE, { windowMs: 50 }).length, 1);
});

test('气口检测：低电平自动标准化后再检测', () => {
  // 整体很小声（响段振幅 0.002，mean 约 -55dB），不标准化会整段误判静音。
  const pcm = synthPcm([[1, 0.002], [0.6, 0], [1, 0.002]]);
  const items = detectValleysFromPcm(pcm, SAMPLE_RATE);
  assert.equal(items.normalizedForDetection, true);
  assert.equal(items.length, 1);
  assert.ok(Math.abs(items[0].start - 1.0) <= 0.04);
});

test('气口检测：全静音/全响/空输入边界不崩', () => {
  const silence = detectValleysFromPcm(synthPcm([[2, 0]]), SAMPLE_RATE);
  assert.equal(silence.length, 1);
  assert.equal(silence[0].start, 0);
  assert.equal(silence[0].end, 2);
  assert.equal(silence[0].category, '大气口');

  assert.equal(detectValleysFromPcm(synthPcm([[2, 0.5]]), SAMPLE_RATE).length, 0);
  assert.deepEqual([...detectValleysFromPcm(new Float32Array(0), SAMPLE_RATE)], []);
  assert.deepEqual([...detectValleysFromPcm([], SAMPLE_RATE)], []);
  assert.deepEqual([...detectValleysFromPcm(null, SAMPLE_RATE)], []);
  assert.deepEqual([...detectValleysFromPcm(undefined, SAMPLE_RATE)], []);
  // 极短输入（不足一个窗口）。
  assert.deepEqual([...detectValleysFromPcm(new Float32Array(10), SAMPLE_RATE)], []);
  assert.throws(() => detectValleysFromPcm(new Float32Array(10), 0), RangeError);
  assert.throws(() => detectValleysFromPcm({ nope: true }, SAMPLE_RATE), TypeError);
});

test('buildIntake：ffprobe 形状入参，字段完整', () => {
  const probe = {
    streams: [
      {
        codec_type: 'video', codec_name: 'h264', profile: 'High', level: 41,
        pix_fmt: 'yuv420p', width: 1080, height: 1920,
        r_frame_rate: '30/1', avg_frame_rate: '30/1', time_base: '1/15360',
        duration: '12.500', nb_frames: '375', bit_rate: '8000000',
        sample_aspect_ratio: '1:1', display_aspect_ratio: '9:16',
        color_primaries: 'bt709', color_transfer: 'bt709', color_space: 'bt709',
        tags: {},
      },
      {
        codec_type: 'audio', codec_name: 'aac', sample_rate: '48000',
        channels: 2, bits_per_raw_sample: '16',
      },
    ],
    format: { format_name: 'mov,mp4,m4a', duration: '12.500', size: '12345678' },
  };
  const valleys = detectValleysFromPcm(
    synthPcm([[1, 0.5], [0.6, 0], [1, 0.5]]),
    SAMPLE_RATE,
  );
  const record = buildIntake({
    file: '/home/user/素材/第一段.mp4',
    probe,
    valleys,
    outputs: { intake: '/x/第一段_intake.json', originalMp3: '/x/第一段_原声.mp3' },
    segmentIndex: 1,
    now: '2026-12-21T00:00:00.000Z',
  });

  // 契约字段逐项核对。
  assert.equal(record.segment_index, 1);
  assert.equal(record.original_filename, '第一段.mp4');
  assert.equal(record.local_dir, '/home/user/素材');
  assert.equal(record.local_path, '/home/user/素材/第一段.mp4');
  assert.equal(record.file_size_bytes, 12345678);
  assert.equal(record.container, 'mp4');
  assert.equal(record.video_codec, 'h264');
  assert.equal(record.width, 1080);
  assert.equal(record.height, 1920);
  assert.equal(record.duration_seconds, 12.5);
  assert.equal(record.frame_rate, '30/1');
  assert.equal(record.fps_float, 30);
  assert.equal(record.frame_rate_mode, 'CFR');
  assert.equal(record.total_frames, 375);
  assert.deepEqual(
    {
      codec: record.audio.codec,
      sample_rate: record.audio.sample_rate,
      channels: record.audio.channels,
    },
    { codec: 'aac', sample_rate: 48000, channels: 2 },
  );
  assert.equal(typeof record.audio.level_mean_db, 'number');
  assert.equal(record.valley.method, 'rms_v1');
  assert.equal(record.valley.count, 1);
  assert.equal(record.valley.items.length, 1);
  assert.equal(record.valley.items[0].category, '大气口');
  assert.deepEqual(record.valley.intervals, record.valley.items); // 与原工具字段对齐
  assert.equal(record.display_width, 1080);
  assert.equal(record.display_height, 1920);
  assert.equal(record.sequence_spec.width, 1080);
  assert.equal(record.sequence_spec.height, 1920);
  assert.equal(record.sequence_spec.v1_scale_percent, 100);
  assert.equal(record.outputs.originalMp3, '/x/第一段_原声.mp3');
  assert.equal(record.readable, true);
  assert.ok(Array.isArray(record.intake_warnings));
  // 可 JSON 序列化（落盘 intake 文件）。
  assert.doesNotThrow(() => JSON.stringify(record));
});

test('buildIntake：Windows 路径、旋转、VFR 与风险提示', () => {
  const record = buildIntake({
    file: 'C:\\Users\\Maria\\素材\\clip.mov',
    probe: {
      streams: [
        {
          codec_type: 'video', codec_name: 'hevc', width: 1920, height: 1080,
          r_frame_rate: '60/1', avg_frame_rate: '29.97/1',
          side_data_list: [{ rotation: -90 }],
        },
        { codec_type: 'audio', codec_name: 'aac', sample_rate: '44100', channels: 1 },
      ],
      format: { format_name: 'mov', duration: '5' },
    },
  });
  assert.equal(record.original_filename, 'clip.mov');
  assert.equal(record.local_dir, 'C:\\Users\\Maria\\素材');
  assert.equal(record.rotation, 270);
  assert.equal(record.display_width, 1080); // 旋转后宽高互换
  assert.equal(record.display_height, 1920);
  assert.equal(record.frame_rate_mode, 'VFR');
  const codes = record.intake_warnings.map((w) => w.code);
  assert.ok(codes.includes('VFR_DETECTED'));
  assert.ok(codes.includes('CODEC_COMPAT'));
  assert.ok(codes.includes('ROTATION_METADATA'));
  assert.ok(codes.includes('AUDIO_SPEC_ABNORMAL'));
});

test('buildIntake：无 probe 时给骨架记录不崩', () => {
  const record = buildIntake({ file: '/tmp/a.mp3' });
  assert.equal(record.readable, false);
  assert.equal(record.original_filename, 'a.mp3');
  assert.equal(record.container, 'mp3');
  assert.equal(record.valley.count, 0);
  assert.equal(record.intake_warnings[0].code, 'FILE_UNREADABLE');
});

test('buildManifest + buildReport + buildValleyCsv', () => {
  const make = (name, index, duration) => buildIntake({
    file: `/home/user/素材/${name}`,
    segmentIndex: index,
    probe: {
      streams: [
        {
          codec_type: 'video', codec_name: 'h264', width: 1080, height: 1920,
          r_frame_rate: '30/1', avg_frame_rate: '30/1',
        },
        { codec_type: 'audio', codec_name: 'aac', sample_rate: '48000', channels: 2 },
      ],
      format: { format_name: 'mp4', duration: String(duration) },
    },
    valleys: [{ start: 1, end: 1.6, duration: 0.6, category: '大气口' }],
    now: '2026-12-21T00:00:00.000Z',
  });
  const items = [make('a.mp4', 1, 10), make('b.mp4', 2, 5.5)];

  const manifest = buildManifest(items, { now: '2026-12-21T00:00:00.000Z' });
  assert.equal(manifest.schema_version, '1.0');
  assert.equal(manifest.folder_name, '素材');
  assert.equal(manifest.folder_path, '/home/user/素材');
  assert.equal(manifest.segment_count, 2);
  assert.equal(manifest.total_duration_seconds, 15.5);
  assert.equal(manifest.total_frames, 465);
  assert.equal(manifest.segments.length, 2);
  assert.ok(Array.isArray(manifest.intake_warnings));

  const report = buildReport(items);
  assert.match(report, /视频素材入库体检报告/);
  assert.match(report, /a\.mp4/);
  assert.match(report, /b\.mp4/);
  assert.match(report, /气口 1 处（大气口 1 处）/);
  assert.match(buildReport(manifest), /素材段数：2 段/);
  assert.match(buildReport([]), /（无素材）/);

  const csv = buildValleyCsv(items[0].valley.items);
  assert.equal(csv, 'index,start,end,duration,category\n1,1.000,1.600,0.600,大气口\n');
  assert.equal(buildValleyCsv([]), 'index,start,end,duration,category\n');

  assert.throws(() => buildManifest('nope'), TypeError);
});
