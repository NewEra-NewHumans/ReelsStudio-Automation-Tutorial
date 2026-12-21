#!/usr/bin/env node
/**
 * Generate crisp Burmese AI disclaimer watermark PNG via @napi-rs/canvas (Skia + HarfBuzz).
 * Default output: ../assets_catalog/ai_watermark_my.png
 * Default text:   ပုံအားလုံးကို AI ဖြင့် ဖန်တီးထားပါသည်
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const CACHE_ROOT = path.join(os.homedir(), '.cache', 'mm-subtitle-cloud');
const RUNTIME_DIR = path.join(CACHE_ROOT, 'node_runtime');

const DEFAULT_TEXT = 'ပုံအားလုံးကို AI ဖြင့် ဖန်တီးထားပါသည်';
const DEFAULT_OUT = path.resolve(__dirname, '..', 'assets_catalog', 'ai_watermark_my.png');
const DEFAULT_FONT_PATH = path.join(__dirname, 'fonts', 'NotoSansMyanmarUI-Bold.ttf');
const FONT_FAMILY = 'Noto Sans Myanmar UI';

function parseArgs(argv) {
  const out = {
    out: DEFAULT_OUT,
    text: DEFAULT_TEXT,
    fontsize: 32,
    strokeWidth: 5.5,
    padding: 10,
    fontPath: DEFAULT_FONT_PATH,
  };
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    const next = () => argv[++i] || '';
    if (a === '--out') out.out = path.resolve(next());
    else if (a.startsWith('--out=')) out.out = path.resolve(a.slice(6));
    else if (a === '--text') out.text = next();
    else if (a.startsWith('--text=')) out.text = a.slice(7);
    else if (a === '--fontsize') out.fontsize = Math.max(8, Number(next()) || 32);
    else if (a.startsWith('--fontsize=')) out.fontsize = Math.max(8, Number(a.slice(11)) || 32);
    else if (a === '--stroke-width') out.strokeWidth = Math.max(0, Number(next()) || 5.5);
    else if (a.startsWith('--stroke-width=')) out.strokeWidth = Math.max(0, Number(a.slice(15)) || 5.5);
    else if (a === '--padding') out.padding = Math.max(0, Math.round(Number(next()) || 10));
    else if (a.startsWith('--padding=')) out.padding = Math.max(0, Math.round(Number(a.slice(10)) || 10));
    else if (a === '--font-path') out.fontPath = path.resolve(next());
    else if (a.startsWith('--font-path=')) out.fontPath = path.resolve(a.slice(12));
  }
  return out;
}

function ensureNapiCanvas() {
  fs.mkdirSync(RUNTIME_DIR, { recursive: true });
  const pkgPath = path.join(RUNTIME_DIR, 'package.json');
  if (!fs.existsSync(pkgPath)) {
    fs.writeFileSync(pkgPath, '{"private":true}\n', 'utf8');
  }
  const modMarker = path.join(RUNTIME_DIR, 'node_modules', '@napi-rs', 'canvas', 'package.json');
  if (!fs.existsSync(modMarker)) {
    const npmCmd = process.platform === 'win32' ? 'npm.cmd' : 'npm';
    process.stderr.write('[make_ai_watermark] Bootstrapping @napi-rs/canvas into ~/.cache/mm-subtitle-cloud/node_runtime ...\n');
    const res = spawnSync(
      npmCmd,
      ['install', '--prefix', RUNTIME_DIR, '@napi-rs/canvas', '--no-audit', '--no-fund', '--loglevel=error'],
      { stdio: 'inherit', shell: process.platform === 'win32' }
    );
    if (res.status !== 0) {
      throw new Error(`Failed to install @napi-rs/canvas (exit ${res.status})`);
    }
  }
  const req = createRequire(pkgPath);
  return req('@napi-rs/canvas');
}

function findAlphaBounds(rgba, width, height) {
  let minX = width;
  let minY = height;
  let maxX = -1;
  let maxY = -1;
  for (let y = 0; y < height; y++) {
    const rowOff = y * width * 4;
    for (let x = 0; x < width; x++) {
      if (rgba[rowOff + x * 4 + 3] > 0) {
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      }
    }
  }
  if (maxX < minX || maxY < minY) {
    throw new Error('Rendered watermark canvas is completely transparent');
  }
  return { minX, minY, maxX, maxY };
}

function main() {
  const args = parseArgs(process.argv);
  if (!fs.existsSync(args.fontPath)) {
    throw new Error(`Bundled Myanmar font not found: ${args.fontPath}`);
  }

  const napi = ensureNapiCanvas();
  napi.GlobalFonts.registerFromPath(args.fontPath, FONT_FAMILY);

  const fontSpec = `700 ${args.fontsize}px "${FONT_FAMILY}", sans-serif`;
  const probeCanvas = napi.createCanvas(64, 64);
  const probeCtx = probeCanvas.getContext('2d');
  probeCtx.font = fontSpec;
  const metrics = probeCtx.measureText(args.text);
  const estWidth = Math.ceil(metrics.width || args.fontsize * args.text.length);

  const margin = Math.max(48, Math.ceil(args.fontsize * 2));
  const scratchW = Math.max(320, estWidth + margin * 2);
  const scratchH = Math.max(160, Math.ceil(args.fontsize * 6));

  const scratch = napi.createCanvas(scratchW, scratchH);
  const ctx = scratch.getContext('2d');
  ctx.clearRect(0, 0, scratchW, scratchH);
  ctx.font = fontSpec;
  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';

  const drawX = margin;
  const drawY = Math.round(scratchH / 2);

  // Pass 1: Crisp dark stroke + subtle drop shadow
  ctx.save();
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';
  ctx.miterLimit = 2;
  ctx.lineWidth = args.strokeWidth;
  ctx.strokeStyle = '#0D0D0D';
  ctx.shadowColor = 'rgba(0, 0, 0, 0.7)';
  ctx.shadowBlur = 4;
  ctx.shadowOffsetX = 0;
  ctx.shadowOffsetY = 2;
  ctx.strokeText(args.text, drawX, drawY);
  ctx.restore();

  // Pass 2: Clean crisp white fill on top
  ctx.save();
  ctx.shadowColor = 'transparent';
  ctx.shadowBlur = 0;
  ctx.shadowOffsetX = 0;
  ctx.shadowOffsetY = 0;
  ctx.fillStyle = '#FFFFFF';
  ctx.fillText(args.text, drawX, drawY);
  ctx.restore();

  const imgData = ctx.getImageData(0, 0, scratchW, scratchH);
  const { minX, minY, maxX, maxY } = findAlphaBounds(imgData.data, scratchW, scratchH);
  const bw = maxX - minX + 1;
  const bh = maxY - minY + 1;
  const pad = args.padding;
  const outW = bw + pad * 2;
  const outH = bh + pad * 2;

  const outCanvas = napi.createCanvas(outW, outH);
  const outCtx = outCanvas.getContext('2d');
  outCtx.clearRect(0, 0, outW, outH);
  outCtx.drawImage(scratch, minX, minY, bw, bh, pad, pad, bw, bh);

  fs.mkdirSync(path.dirname(args.out), { recursive: true });
  const pngBuf = outCanvas.toBuffer('image/png');
  fs.writeFileSync(args.out, pngBuf);

  console.log(JSON.stringify({
    ok: true,
    out: args.out,
    width: outW,
    height: outH,
    text: args.text,
    fontsize: args.fontsize,
    stroke_width: args.strokeWidth,
    padding: pad,
    bytes: pngBuf.length,
  }));
}

try {
  main();
} catch (err) {
  console.error(JSON.stringify({ ok: false, error: err?.message || String(err), stack: err?.stack }));
  process.exit(1);
}
