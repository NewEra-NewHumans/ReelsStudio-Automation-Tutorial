#!/usr/bin/env node
/**
 * 越南语字幕库 — Headless Linux / Windows / macOS Lossless VideoKit-Kernel Renderer (`vn_sub_render.mjs`)
 * - Pure In-Process Node.js + `@napi-rs/canvas` (Prebuilt Rust Skia Binary — Zero Browser, Zero X11!)
 * - Executes VideoKit's unmodified JS kernel (`ReelsCanvasRenderer`, `ReelsSubtitleProcessor.smartSegmentation`,
 *   `ReelsScrollTiming`, `ReelsOverlay.drawOverlay`) directly in Node and pipes raw RGBA frames into FFmpeg.
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import vm from 'node:vm';
import { once } from 'node:events';
import { spawn, spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { performance } from 'node:perf_hooks';
import { goldFrame as goldRoundFrame } from './gold-round.mjs';
import { goldFrame as goldLayersFrame } from './gold-layers.mjs';
import { drawStyle as seriesDrawStyle, readCues as seriesReadCues } from './series.mjs';

// 自动包装字幕 / Gold 原版引擎映射（编号顺延 S-987..S-993 -> S-1085..S-1091；原包编号同样识别）
const AUTO_PACK_ENGINE_MAP = {
  'S-1085': { kind: 'round', canon: 'S-987', title: '缅语圆形柔光逐词叠排' },
  'S-987': { kind: 'round', canon: 'S-987', title: '缅语圆形柔光逐词叠排' },
  'S-1086': { kind: 'layers', canon: 'S-988', title: '缅语金字前景上句下沉' },
  'S-988': { kind: 'layers', canon: 'S-988', title: '缅语金字前景上句下沉' },
  'S-1087': { kind: 'series', canon: 'S-989', title: '句末符号背景' },
  'S-989': { kind: 'series', canon: 'S-989', title: '句末符号背景' },
  'S-1088': { kind: 'series', canon: 'S-990', title: '金色主句暖白承接' },
  'S-990': { kind: 'series', canon: 'S-990', title: '金色主句暖白承接' },
  'S-1089': { kind: 'series', canon: 'S-991', title: '金色经文暖白出处' },
  'S-991': { kind: 'series', canon: 'S-991', title: '金色经文暖白出处' },
  'S-1090': { kind: 'series', canon: 'S-992', title: '表情短句双排' },
  'S-992': { kind: 'series', canon: 'S-992', title: '表情短句双排' },
  'S-1091': { kind: 'series', canon: 'S-993', title: '纯白单行正文' },
  'S-993': { kind: 'series', canon: 'S-993', title: '纯白单行正文' },
};
function resolveAutoPackEngine(item, args) {
  if (args.anim) return null;
  const id = String(item.base_id || item.style?.id || item.id || '').toUpperCase();
  const hit = AUTO_PACK_ENGINE_MAP[id];
  if (!hit || item.style?.title !== hit.title) return null;
  return hit;
}

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_BASE_URL = process.env.REELS_OFFLINE === '1' ? '' : 'https://mmreels-studio.mmreels-studio.workers.dev';
const TL_BASE_URL = process.env.REELS_OFFLINE === '1' ? '' : 'https://tl-subtitle-cloud.wheeler2026.workers.dev';
const LATIN_STUDIO_LANGS = new Set(['tl', 'vi', 'en', 'es', 'pt', 'fr']);
const PENDING_STUDIO_LANGS = new Set(['ne', 'km', 'lo', 'hi']);
const CACHE_ROOT = path.join(os.homedir(), '.cache', 'mm-subtitle-cloud');
const RUNTIME_DIR = path.join(CACHE_ROOT, 'node_runtime');
const FONTS_CACHE_DIR = path.join(CACHE_ROOT, 'fonts');
const KERNEL_CACHE_DIR = path.join(CACHE_ROOT, 'vk-kernel');

function normalizeLangCode(rawLang = '') {
  const s = String(rawLang || '').trim().toLowerCase();
  if (!s || s === 'my' || s === 'my-mm' || s === 'burmese') return 'my';
  if (s === 'tl' || s === 'fil' || s === 'tl-ph' || s === 'fil-ph' || s === 'tagalog' || s === 'filipino') return 'tl';
  if (s === 'vi' || s === 'vi-vn' || s === 'vietnamese') return 'vi';
  if (s === 'en' || s === 'en-us' || s === 'en-gb' || s === 'english') return 'en';
  if (s === 'es' || s === 'es-es' || s === 'es-mx' || s === 'spanish') return 'es';
  if (s === 'pt' || s === 'pt-br' || s === 'pt-pt' || s === 'portuguese') return 'pt';
  if (s === 'fr' || s === 'fr-fr' || s === 'fr-ca' || s === 'french') return 'fr';
  if (s === 'ne' || s === 'ne-np' || s === 'nepali') return 'ne';
  if (s === 'km' || s === 'km-kh' || s === 'khmer') return 'km';
  if (s === 'lo' || s === 'lo-la' || s === 'lao') return 'lo';
  if (s === 'hi' || s === 'hi-in' || s === 'hindi') return 'hi';
  return s;
}

function resolveDefaultBaseUrlForLang(rawLang = '') {
  const envUrl = (process.env.STUDIO_WORKER_URL || process.env.VN_SUB_BASE_URL || '').trim();
  if (envUrl) return envUrl.replace(/\/+$/, '');
  const code = normalizeLangCode(rawLang);
  if (code === 'my') return DEFAULT_BASE_URL;
  if (LATIN_STUDIO_LANGS.has(code)) return TL_BASE_URL;
  if (PENDING_STUDIO_LANGS.has(code)) return '';
  return DEFAULT_BASE_URL;
}

function isBurmeseStudioContext(args = {}, maybeBaseUrl = '') {
  const opts = (typeof args === 'object' && args !== null)
    ? args
    : { lang: args, baseUrl: maybeBaseUrl };
  const lang = normalizeLangCode(opts.lang || process.env.REELS_LANG || '');
  if (lang !== 'my') return false;
  const rawBase = String(opts.baseUrl || '').trim().replace(/\/+$/, '');
  return !rawBase || rawBase === DEFAULT_BASE_URL;
}

function getHostCacheDirs(baseUrl = DEFAULT_BASE_URL) {
  let hostKey = '';
  try {
    const u = new URL(baseUrl || DEFAULT_BASE_URL);
    if (u.origin === DEFAULT_BASE_URL) {
      return {
        isDefaultMy: true,
        hostRoot: CACHE_ROOT,
        fontsDir: FONTS_CACHE_DIR,
        jsonDir: path.join(CACHE_ROOT, 'json'),
        elementsDir: path.join(CACHE_ROOT, 'elements'),
        fontsRegistryPath: path.join(CACHE_ROOT, 'fonts_registry.json'),
      };
    }
    hostKey = String(u.host || u.hostname || 'custom').replace(/[^A-Za-z0-9._-]+/g, '_');
  } catch {
    hostKey = 'custom';
  }
  const hostRoot = path.join(CACHE_ROOT, 'hosts', hostKey);
  return {
    isDefaultMy: false,
    hostRoot,
    fontsDir: path.join(hostRoot, 'fonts'),
    jsonDir: path.join(hostRoot, 'json'),
    elementsDir: path.join(hostRoot, 'elements'),
    fontsRegistryPath: path.join(hostRoot, 'fonts_registry.json'),
  };
}

async function loadBurmeseLockModule() {
  const modPath = path.join(__dirname, 'vk-burmese-lock.js');
  try {
    return await import(pathToFileURL(modPath).href);
  } catch {
    const b64 = Buffer.from(fs.readFileSync(modPath, 'utf8'), 'utf8').toString('base64');
    return await import(`data:text/javascript;base64,${b64}`);
  }
}

const KERNEL_FILES = [
  'vk-kernel.bundle.min.js',
  'reels-ae-typography.js',
];

const BURMESE_FONT_LIST = [
  'Noto Sans Myanmar UI', 'Noto Sans Myanmar UI ExtraBold', 'Pyidaungsu Bold', 'Samsung Myanmar',
  'Myanmar Text Bold', 'Myanmar Sans Pro', 'Padauk Bold', 'Padauk Book Bold', 'Gantgaw',
  'Myanmar Square', 'Noto Sans Myanmar UI Black', 'Myanmar Pauklay', 'Masterpiece Uni Round',
  'Myanmar Sagar', 'Myanmar Black', 'YoeYar-One Bold', 'Myanmar Kuttar',
  'Noto Sans Myanmar UI Condensed Bold', 'Noto Sans Myanmar UI SemiCondensed Bold',
  'Noto Sans Myanmar UI Condensed ExtraBold', 'Noto Serif Myanmar Bold', 'Noto Serif Myanmar ExtraBold',
  'Noto Serif Myanmar Black', 'Myanmar GantGaw', 'Myanmar Nayone', 'Myanmar Yinmar',
  'Myanmar Ponenyet', 'Noto Serif Myanmar SemiCondensed Bold', 'Myanmar Sabae', 'UniBurma',
  'UniBurma FreeHand', 'Myanmar Tagu', 'Myanmar Khway', 'Myanmar Phetsot',
  'Noto Sans Myanmar UI ExtraCondensed Bold', 'Noto Serif Myanmar Condensed Bold',
  'Myanmar Thuriya', 'Myanmar Waso', 'Yaung Chi Myanmar', 'Yaung Chi Myanmar Bold',
];

const ANIM_CODE_LIST = [
  'default', 'none', 'pop', 'slide_up', 'slide_left', 'blur_sharp', 'typewriter', 'char_wave', 'box_wipe',
  'pulse', 'feather_wipe', 'particle_morph_gold', 'extruded_3d_gold', 'saber_light_trace', 'liquid_molten_gold',
  'magnetic_wave_karaoke', 'gold_foil_emboss_card', 'motion_blur_whip_slam', 'underline_brush_draw',
  'scroll_sync', 'scroll_tw', 'focus_flow', 'fade', 'zoom_bounce', 'float', 'breathe',
];

const LEGACY_PRESET_MAP = {
  'C-TXLS2BYE': { base_id: 'S-468', overrides: { dy: 22 } },
  'C-5ED2N5BM': { base_id: 'O-009', overrides: { scale: 1.05 } },
  'C-009887Z5': { base_id: 'S-235', overrides: { scale: 1.05 } },
  'C-91F782E9': { base_id: 'S-235', overrides: { font: 'Samsung Myanmar', scale: 1.05 } },
  'C-P3I5H606': { base_id: 'S-026', overrides: { scale: 1.15, dy: -8, box: 1, bc: 'FFD700', bo: 85, anim: 'pop' } },
  'C-46981R2I': { base_id: 'S-026', overrides: { scale: 1.12, dy: -6 } },
  'C-5Z0M7P85': { base_id: 'S-015', overrides: { scale: 1.18, dy: -8, box: 1, bc: '123456', bo: 85, br: 16 } },
  'C-PNSJ5SDO': { base_id: 'S-001', overrides: { scale: 1.15, dy: -5, box: 1, bc: '220000' } },
  'C-Z577W0DO': { base_id: 'O-039', overrides: { dy: -18 } },
};

function decodePresetShortCode(rawCode) {
  const upper = String(rawCode || '').trim().toUpperCase();
  if (!upper.startsWith('C-')) return null;
  if (LEGACY_PRESET_MAP[upper]) {
    const leg = LEGACY_PRESET_MAP[upper];
    return { code: upper, base_id: leg.base_id, overrides: { ...leg.overrides, hasChanges: true } };
  }
  const m = upper.match(/^C-([SOE])-?(\d{1,6})(?:-(.+))?$/);
  if (!m) return null;
  const baseId = `${m[1]}-${m[2].padStart(3, '0')}`;
  const tokensStr = m[3] || '';
  if (!tokensStr) return { code: upper, base_id: baseId, overrides: { hasChanges: false } };

  const raw = {};
  for (const tk of tokensStr.split('-').filter(Boolean)) {
    let tm;
    if ((tm = tk.match(/^F(\d{2})$/))) {
      const idx = parseInt(tm[1], 10);
      if (BURMESE_FONT_LIST[idx]) raw.font = BURMESE_FONT_LIST[idx];
    } else if ((tm = tk.match(/^B([01])$/))) {
      raw.bold = tm[1] === '1' ? 1 : 0;
    } else if ((tm = tk.match(/^S(\d{2,3})$/))) {
      raw.scale = parseInt(tm[1], 10) / 100;
    } else if ((tm = tk.match(/^DX([PN])(\d{1,2})$/))) {
      raw.dx = (tm[1] === 'N' ? -1 : 1) * parseInt(tm[2], 10);
    } else if ((tm = tk.match(/^DY([PN])(\d{1,2})$/))) {
      raw.dy = (tm[1] === 'N' ? -1 : 1) * parseInt(tm[2], 10);
    } else if ((tm = tk.match(/^LH(\d{2,3})$/))) {
      raw.lh = parseInt(tm[1], 10) / 100;
    } else if ((tm = tk.match(/^LS([PN])(\d{1,2})$/))) {
      raw.ls = (tm[1] === 'N' ? -1 : 1) * parseInt(tm[2], 10);
    } else if ((tm = tk.match(/^ST([01])$/))) {
      raw.stroke_on = tm[1] === '1';
    } else if ((tm = tk.match(/^SW(\d{1,2})$/))) {
      raw.sw = parseInt(tm[1], 10);
    } else if ((tm = tk.match(/^SC([0-9A-F]{6})$/))) {
      raw.sc = tm[1];
    } else if ((tm = tk.match(/^SH([01])$/))) {
      raw.shadow_on = tm[1] === '1';
    } else if ((tm = tk.match(/^SHC([0-9A-F]{6})$/))) {
      raw.sh_c = tm[1];
    } else if ((tm = tk.match(/^SHB(\d{1,2})$/))) {
      raw.sh_blur = parseInt(tm[1], 10);
    } else if ((tm = tk.match(/^SHY(\d{1,2})$/))) {
      raw.sh_y = parseInt(tm[1], 10);
    } else if ((tm = tk.match(/^BX([01])$/))) {
      raw.box = tm[1] === '1' ? 1 : 0;
    } else if ((tm = tk.match(/^BC([0-9A-F]{6})$/))) {
      raw.bc = tm[1];
    } else if ((tm = tk.match(/^BO(\d{2,3})$/))) {
      raw.bo = parseInt(tm[1], 10);
    } else if ((tm = tk.match(/^BR(\d{1,2})$/))) {
      raw.br = parseInt(tm[1], 10);
    } else if ((tm = tk.match(/^BPX(\d{1,3})$/))) {
      raw.box_px = parseInt(tm[1], 10);
    } else if ((tm = tk.match(/^BPY(\d{1,3})$/))) {
      raw.box_py = parseInt(tm[1], 10);
    } else if ((tm = tk.match(/^VW(\d{2,4})$/))) {
      raw.ov_w = parseInt(tm[1], 10);
    } else if ((tm = tk.match(/^VH(\d{2,4})$/))) {
      raw.ov_h = parseInt(tm[1], 10);
    } else if ((tm = tk.match(/^AN(\d{2})$/))) {
      const idx = parseInt(tm[1], 10);
      if (ANIM_CODE_LIST[idx]) raw.anim = ANIM_CODE_LIST[idx];
    }
  }
  return { code: upper, base_id: baseId, overrides: { ...raw, hasChanges: Object.keys(raw).length > 0 } };
}

function applyAdjustmentsToOverlayStyle(styleObj, adj) {
  if (!adj || !adj.hasChanges || !styleObj || !Array.isArray(styleObj.layers)) return styleObj;
  const out = structuredClone(styleObj);
    const scale = Number(adj.scale) || 1;
    const dxPx = Math.round(((Number(adj.dx) || 0) / 100) * 1080);
    const dyPx = Math.round(((Number(adj.dy) || 0) / 100) * 1920);
    const lh = Number(adj.lh) || 1;
    const ls = Number(adj.ls) || 0;
    const anim = adj.anim || 'default';

    for (const lay of out.layers) {
      const t = lay.type;
      const w = Number(lay.w || 0);
      const h = Number(lay.h || 0);
      const isFull = (t === 'decor' && w >= 1060 && h >= 1880) || Boolean(lay.fullscreen_mask) || (t === 'solid_mask' && h >= 1800);

      if (dxPx !== 0 && !isFull && (t === 'scroll' || t === 'textcard' || t === 'text')) {
        const effW = Number(adj.ov_w || w) > 0 ? Number(adj.ov_w || w) : 480;
        const baseX = Number(lay.x || 0);
        lay.x = Math.max(20, Math.min(Math.max(20, 1080 - effW - 20), baseX + dxPx));
      }

    if (dyPx !== 0 && !isFull) {
      const baseY = Number(lay.y || 0);
      const effH = Number(adj.ov_h || h) > 0 ? Number(adj.ov_h || h) : 480;
      const newY = Math.max(20, Math.min(Math.max(20, 1920 - effH - 20), baseY + dyPx));
      const actualDy = newY - baseY;
      lay.y = newY;
      if (lay.scroll_from_y != null && Number.isFinite(Number(lay.scroll_from_y))) {
        lay.scroll_from_y = Math.max(20, Math.min(1860, Number(lay.scroll_from_y) + actualDy));
      }
      if (lay.scroll_title_y != null && Number.isFinite(Number(lay.scroll_title_y))) {
        lay.scroll_title_y = Math.max(20, Math.min(1860, Number(lay.scroll_title_y) + actualDy));
      }
    }
    if (!isFull && adj.ov_w != null && (t === 'scroll' || t === 'textcard')) {
      const newW = Math.max(320, Math.min(1060, Math.round(Number(adj.ov_w))));
      lay.w = newW;
      lay.x = Math.round((1080 - newW) / 2);
      if (t === 'scroll' && lay.text_width != null) {
        lay.text_width = Math.max(240, newW - 80);
      }
    }
    if (!isFull && adj.ov_h != null && (t === 'scroll' || t === 'textcard')) {
      const oldH = h > 0 ? h : 480;
      const newH = Math.max(240, Math.min(1760, Math.round(Number(adj.ov_h))));
      const deltaH = newH - oldH;
      lay.h = newH;
      if (Number(lay.y || 0) + newH > 1900) {
        const prevY = Number(lay.y || 0);
        lay.y = Math.max(20, 1900 - newH);
        const shiftY = lay.y - prevY;
        if (t === 'scroll' && lay.scroll_from_y != null) {
          lay.scroll_from_y = Number(lay.scroll_from_y) + shiftY;
        }
      }
      if (t === 'scroll' && lay.scroll_from_y != null && deltaH !== 0) {
        lay.scroll_from_y = Math.max(Number(lay.y || 0) + 60, Math.min(1860, Math.round(Number(lay.scroll_from_y) + deltaH * 0.45)));
      }
    }

    if (t === 'scroll') {
      if (adj.font) {
        lay.font_family = adj.font;
        if (lay.scroll_title_font_family || lay.scroll_title) lay.scroll_title_font_family = adj.font;
      }
      if (adj.bold != null) {
        const b = Boolean(Number(adj.bold));
        lay.bold = b;
        lay.font_weight = b ? 900 : 400;
        lay.scroll_title_bold = b;
        lay.scroll_title_font_weight = b ? 900 : 400;
      }
      if (scale !== 1) {
        if (lay.fontsize) lay.fontsize = Math.round(Number(lay.fontsize) * scale);
        if (lay.scroll_title_fontsize) lay.scroll_title_fontsize = Math.round(Number(lay.scroll_title_fontsize) * scale);
      }
      if (lh !== 1) {
        const curFs = Number(lay.fontsize) || 76;
        const baseLs = Number(lay.line_spacing ?? (lay.scroll_body_bg_enabled ? 28 : 18));
        const baseStride = curFs * 1.58 + baseLs;
        lay.line_spacing = Math.round(baseStride * lh - curFs * 1.58);
      }
      if (ls !== 0) {
        lay.letter_spacing = Number(lay.letter_spacing || 0) + ls;
      }
      if (adj.box_px != null) {
        const bpx = Number(adj.box_px);
        const prevPadX = Number(lay.bg_padding_left ?? lay.scroll_body_bg_pad_h ?? 18);
        const deltaX = bpx - prevPadX;
        lay.scroll_body_bg_pad_x = bpx;
        lay.scroll_body_bg_pad_h = bpx;
        lay.box_padding_x = bpx;
        lay.bg_padding_left = bpx;
        lay.bg_padding_right = bpx;
        if (lay.bg_enabled && w > 0) {
          const newW = Math.max(360, Math.min(1040, Math.round(w + deltaX * 4)));
          lay.x = Math.round((1080 - newW) / 2);
          lay.w = newW;
        }
      }
      if (adj.box_py != null) {
        const bpy = Number(adj.box_py);
        const prevPadY = Number(lay.bg_padding_top ?? lay.scroll_body_bg_pad_top ?? 10);
        const deltaY = bpy - prevPadY;
        lay.scroll_body_bg_pad_y = bpy;
        lay.scroll_body_bg_pad_top = bpy;
        lay.scroll_body_bg_pad_bottom = bpy;
        lay.box_padding_y = bpy;
        lay.bg_padding_top = bpy;
        lay.bg_padding_bottom = bpy;
        if (lay.bg_enabled && h > 0) {
          lay.h = Math.max(280, Math.min(1720, Math.round(h + deltaY * 8)));
        }
      }
      if (adj.box != null) {
        lay.bg_enabled = Boolean(Number(adj.box));
        lay.scroll_body_bg_enabled = Boolean(Number(adj.box));
      }
      if (lay.bg_enabled) {
        if (adj.bo != null) lay.bg_opacity = Number(adj.bo);
        if (adj.br != null) {
          const br = Number(adj.br);
          lay.bg_radius_tl = br; lay.bg_radius_tr = br;
          lay.bg_radius_bl = br; lay.bg_radius_br = br;
        }
        if (adj.bc) {
          const hex = String(adj.bc).startsWith('#') ? adj.bc : `#${adj.bc}`;
          lay.bg_color = hex;
          lay.bg_style = 'solid';
        }
      }
      if (anim !== 'default') {
        if (anim === 'none') {
          lay.scroll_static = true;
          lay.scroll_typewriter_enabled = false;
          lay.scroll_focus_flow_enabled = false;
          lay.anim_in_type = 'none';
          lay.anim_out_type = 'none';
        } else if (anim === 'scroll_sync') {
          lay.scroll_static = false;
          lay.scroll_typewriter_enabled = false;
          lay.scroll_focus_flow_enabled = false;
        } else if (anim === 'scroll_tw') {
          lay.scroll_static = false;
          lay.scroll_typewriter_enabled = true;
          lay.scroll_focus_flow_enabled = false;
          lay.scroll_tw_reveal_type = 'char';
          lay.scroll_tw_hide_unread = true;
          lay.scroll_tw_unrevealed_opacity = 0;
        } else if (anim === 'typewriter') {
          lay.scroll_static = true;
          lay.scroll_typewriter_enabled = true;
          lay.scroll_focus_flow_enabled = false;
          lay.scroll_tw_reveal_type = 'char';
          lay.scroll_tw_hide_unread = true;
          lay.scroll_tw_unrevealed_opacity = 0;
        } else if (anim === 'focus_flow') {
          lay.scroll_static = true;
          lay.scroll_typewriter_enabled = true;
          lay.scroll_focus_flow_enabled = true;
          lay.scroll_tw_reveal_type = 'sentence';
          lay.scroll_tw_hide_unread = false;
          lay.scroll_tw_unrevealed_opacity = 45;
          lay.scroll_tw_active_highlight = true;
          lay.scroll_tw_underline_enabled = true;
        }
      }
    }
  }
  out._adjApplied = true;
  return out;
}

function assertSafeBaseUrl(rawUrl) {
  const u = new URL(rawUrl);
  const isLoopback = ['127.0.0.1', 'localhost', '::1', '[::1]'].includes(u.hostname);
  if (u.protocol !== 'https:' && !(u.protocol === 'http:' && isLoopback)) {
    throw new Error(`Unsafe --base-url protocol (${u.protocol}): HTTPS required for non-local hosts.`);
  }
  return u.origin;
}

function safeResolveWithin(baseDir, untrustedName) {
  const clean = path.basename(String(untrustedName || '').trim());
  if (!clean || clean === '.' || clean === '..') {
    throw new Error(`Invalid filename: ${untrustedName}`);
  }
  const absBase = path.resolve(baseDir) + path.sep;
  const resolved = path.resolve(baseDir, clean);
  if (!resolved.startsWith(absBase)) {
    throw new Error(`Path traversal blocked: ${untrustedName}`);
  }
  return resolved;
}

function parseArgs(argv) {
  const initialLang = process.env.REELS_LANG || '';
  const out = {
    lang: initialLang,
    baseUrl: '',
    code: '',
    video: '',
    srt: '',
    out: '',
    scale: '',
    dy: '',
    lh: '',
    ls: '',
    font: '',
    anim: '',
    resegment: false,
    ws: '',
    offline: false,
    preferCloud: false,
    cuesJson: '',
    greenClean: false,
  };
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    const next = () => argv[++i] || '';
    if (a === '--lang') out.lang = next();
    else if (a.startsWith('--lang=')) out.lang = a.slice(7);
    else if (a === '--base-url' || a === '--api-base') out.baseUrl = next().replace(/\/+$/, '');
    else if (a.startsWith('--base-url=')) out.baseUrl = a.slice(11).replace(/\/+$/, '');
    else if (a.startsWith('--api-base=')) out.baseUrl = a.slice(11).replace(/\/+$/, '');
    else if (a === '--code') out.code = next();
    else if (a.startsWith('--code=')) out.code = a.slice(7);
    else if (a === '--video') out.video = next();
    else if (a.startsWith('--video=')) out.video = a.slice(8);
    else if (a === '--srt') out.srt = next();
    else if (a.startsWith('--srt=')) out.srt = a.slice(6);
    else if (a === '--out') out.out = next();
    else if (a.startsWith('--out=')) out.out = a.slice(6);
    else if (a === '--scale') out.scale = next();
    else if (a.startsWith('--scale=')) out.scale = a.slice(8);
    else if (a === '--dy') out.dy = next();
    else if (a.startsWith('--dy=')) out.dy = a.slice(5);
    else if (a === '--lh') out.lh = next();
    else if (a.startsWith('--lh=')) out.lh = a.slice(5);
    else if (a === '--ls') out.ls = next();
    else if (a.startsWith('--ls=')) out.ls = a.slice(5);
    else if (a === '--font') out.font = next();
    else if (a.startsWith('--font=')) out.font = a.slice(7);
    else if (a === '--anim') out.anim = next();
    else if (a.startsWith('--anim=')) out.anim = a.slice(7);
    else if (a === '--resegment') out.resegment = true;
    else if (a === '--ws') out.ws = next();
    else if (a.startsWith('--ws=')) out.ws = a.slice(5);
    else if (a === '--cues-json') out.cuesJson = next();
    else if (a.startsWith('--cues-json=')) out.cuesJson = a.slice(12);
    else if (a === '--green-clean') out.greenClean = true;
    else if (a === '--offline') out.offline = true;
    else if (a === '--prefer-cloud') out.preferCloud = true;
  }
  if (!out.baseUrl) {
    out.baseUrl = resolveDefaultBaseUrlForLang(out.lang);
  }
  if (!out.baseUrl) {
    const effLang = normalizeLangCode(out.lang || 'my');
    throw new Error(`该语种字幕库待补（lang=${effLang} 尚未绑定独立字幕库 subtitle_studio_url，禁止静默输出空片或豆腐块；请先在后台配置或传入 --base-url）。`);
  }
  if (!isBurmeseStudioContext(out)) {
    out.preferCloud = true;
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
    process.stderr.write('[vn_sub_render] Bootstrapping @napi-rs/canvas into ~/.cache/vn-subtitle-cloud/node_runtime ...\n');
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

function tryCurlDownloadToFile(url, destPath, noCache = false) {
  try {
    fs.mkdirSync(path.dirname(destPath), { recursive: true });
    const args = [
      '-fsSL',
      '--retry', '3',
      '--retry-delay', '1',
      '--connect-timeout', '20',
      '--max-time', '180',
      '-A', 'vn-sub-render/5.0',
    ];
    if (noCache) {
      args.push('-H', 'Cache-Control: no-cache, no-store', '-H', 'Pragma: no-cache');
    }
    args.push('-o', destPath, url);
    const res = spawnSync('curl', args, { stdio: 'pipe' });
    if (res.status === 0 && fs.existsSync(destPath) && fs.statSync(destPath).size > 0) {
      return true;
    }
  } catch {}
  return false;
}

async function fetchBuffer(url, noCache = false) {
  const tmpFile = path.join(os.tmpdir(), `vn_sub_dl_${process.pid}_${Date.now()}_${Math.random().toString(36).slice(2)}.bin`);
  if (tryCurlDownloadToFile(url, tmpFile, noCache)) {
    try {
      const buf = fs.readFileSync(tmpFile);
      fs.rmSync(tmpFile, { force: true });
      return buf;
    } catch {}
  }
  const headers = { 'User-Agent': 'vn-sub-render/5.0' };
  if (noCache) headers['Cache-Control'] = 'no-cache, no-store';
  if (process.env.REELS_OFFLINE === '1') throw new Error('离线模式：字幕云服务已停用，用随包样式');
      const resp = await fetch(url, { headers });
  if (!resp.ok) throw new Error(`HTTP ${resp.status} fetching ${url}`);
  return Buffer.from(await resp.arrayBuffer());
}

async function fetchJson(url) {
  const sep = url.includes('?') ? '&' : '?';
  const freshUrl = `${url}${sep}_t=${Date.now()}`;
  const buf = await fetchBuffer(freshUrl, true);
  const text = buf.toString('utf8');
  let data;
  try { data = JSON.parse(text); } catch {
    throw new Error(`Invalid JSON from ${url}: ${text.slice(0, 200)}`);
  }
  if (data.ok === false) {
    throw new Error(`API error from ${url}: ${JSON.stringify(data)}`);
  }
  return data;
}

async function ensureCachedFile(url, destPath, force = false) {
  fs.mkdirSync(path.dirname(destPath), { recursive: true });
  if (force || !fs.existsSync(destPath) || fs.statSync(destPath).size === 0) {
    if (!tryCurlDownloadToFile(url, destPath, force)) {
      const buf = await fetchBuffer(url, force);
      fs.writeFileSync(destPath, buf);
    }
  }
  return destPath;
}

async function ensureKernelFiles(baseUrl = DEFAULT_BASE_URL, offline = false) {
  const localDir = path.join(__dirname, 'vk-kernel');
  if (KERNEL_FILES.every((f) => fs.existsSync(path.join(localDir, f)))) {
    return localDir;
  }
  if (offline) {
    throw new Error(`Local vk-kernel directory not found at ${localDir} (offline mode enabled)`);
  }
  fs.mkdirSync(KERNEL_CACHE_DIR, { recursive: true });
  const root = baseUrl.replace(/\/+$/, '');
  let forceRefresh = false;
  let remoteVerText = '';
  const localVerPath = path.join(KERNEL_CACHE_DIR, 'version.json');
  try {
    const verBuf = await fetchBuffer(`${root}/vk-kernel/version.json?_t=${Date.now()}`, true);
    remoteVerText = verBuf.toString('utf8');
    const prevVerText = fs.existsSync(localVerPath) ? fs.readFileSync(localVerPath, 'utf8') : '';
    if (remoteVerText.trim() && remoteVerText.trim() !== prevVerText.trim()) {
      forceRefresh = true;
    }
  } catch {}
  const cachedBun = path.join(KERNEL_CACHE_DIR, 'vk-kernel.bundle.min.js');
  if (!forceRefresh && fs.existsSync(cachedBun)) {
    try {
      const code = fs.readFileSync(cachedBun, 'utf8');
      if (!code.includes('ph_halo_mask_enabled')) forceRefresh = true;
    } catch { forceRefresh = true; }
  }
  for (const f of KERNEL_FILES) {
    await ensureCachedFile(`${root}/vk-kernel/${f}`, path.join(KERNEL_CACHE_DIR, f), forceRefresh);
  }
  if (remoteVerText.trim()) {
    try { fs.writeFileSync(localVerPath, remoteVerText, 'utf8'); } catch {}
  }
  return KERNEL_CACHE_DIR;
}

function detectKernelCapabilities(kernelDir) {
  let hasPhHaloMask = false;
  let hasXmasRibbon = false;
  try {
    const bunPath = path.join(kernelDir, 'vk-kernel.bundle.min.js');
    if (fs.existsSync(bunPath)) {
      const code = fs.readFileSync(bunPath, 'utf8');
      hasPhHaloMask = code.includes('ph_halo_mask_enabled');
      hasXmasRibbon = code.includes('xmas_velvet_gold');
    }
  } catch {}
  return {
    phHaloMask: hasPhHaloMask,
    xmasRibbon: hasXmasRibbon,
    aeTypography: typeof globalThis.ReelsAeTypography?.resolveAeEngine === 'function',
    brushEngine: typeof globalThis.ReelsBrushEngine?.drawTextCutoutBacking === 'function',
    overlayEngine: typeof globalThis.ReelsOverlay?.drawOverlay === 'function',
  };
}

async function ensureAdventEngineLoaded(napi, baseUrl, offline = false, args = {}) {
  if (globalThis.Advent?.draw && globalThis.Advent?.prepare) return true;
  const localPlayer = path.join(__dirname, 'advent', 'player.js');
  const cachedPlayer = path.join(CACHE_ROOT, 'advent', 'player.js');
  let playerPath = fs.existsSync(localPlayer) ? localPlayer : (fs.existsSync(cachedPlayer) ? cachedPlayer : '');
  if (!playerPath || (!offline && !fs.existsSync(localPlayer))) {
    if (!offline) {
      playerPath = await ensureCachedFile(`${baseUrl.replace(/\/+$/, '')}/advent/player.js`, cachedPlayer, true);
    } else if (!playerPath) {
      throw new Error('Offline mode: advent/player.js not found locally.');
    }
  }
  const fontLoadedSet = new Set();
  globalThis.adventHost = {
    create: (w, h) => napi.createCanvas(Math.max(1, Math.round(w || 540)), Math.max(1, Math.round(h || 960))),
    image: async (file) => {
      const rel = String(file || '').replace(/^\/+/, '').replace(/\\/g, '/');
      if (!rel || rel.includes('..') || rel.startsWith('/')) {
        throw new Error(`Unsafe advent image path rejected: ${file}`);
      }
      const cands = [
        path.join(__dirname, 'advent', ...rel.split('/')),
        path.join(CACHE_ROOT, 'advent', ...rel.split('/')),
      ];
      let resolved = cands.find((p) => fs.existsSync(p) && fs.statSync(p).size > 0);
      if (!resolved) {
        if (offline) throw new Error(`Offline mode: missing Advent asset ${rel}`);
        resolved = await ensureCachedFile(`${baseUrl.replace(/\/+$/, '')}/advent/${rel}`, path.join(CACHE_ROOT, 'advent', ...rel.split('/')));
      }
      return napi.loadImage(resolved);
    },
    font: async (family, relPath) => {
      const fam = String(family || '').trim();
      const rel = String(relPath || '').trim().replace(/^\/+/, '');
      if (!fam || fontLoadedSet.has(fam)) return;
      const fname = rel ? path.basename(rel) : '';
      const cands = [];
      if (fname) {
        cands.push(
          path.join(__dirname, 'fonts', fname),
          path.join(__dirname, 'r2', 'fonts', fname),
          path.join(FONTS_CACHE_DIR, fname)
        );
      }
      let fp = cands.find((p) => fs.existsSync(p) && fs.statSync(p).size > 0);
      if (!fp && rel && !offline) {
        fp = await ensureCachedFile(`${baseUrl.replace(/\/+$/, '')}/r2/${encodeURI(rel)}`, safeResolveWithin(FONTS_CACHE_DIR, fname));
      }
      if (!fp && !offline) {
        try {
          const reg = await fetchJson(`${baseUrl.replace(/\/+$/, '')}/api/v1/fonts`);
          const entry = reg?.fonts?.[fam];
          const fk = entry?.all_ttfs?.[0] || entry?.web_ttf;
          if (fk) {
            fp = await ensureCachedFile(`${baseUrl.replace(/\/+$/, '')}/r2/${encodeURI(fk)}`, safeResolveWithin(FONTS_CACHE_DIR, path.basename(fk)));
          }
        } catch {}
      }
      if (fp) {
        napi.GlobalFonts.registerFromPath(fp, fam);
        fontLoadedSet.add(fam);
      }
    },
  };
  const code = fs.readFileSync(playerPath, 'utf8');
  vm.runInThisContext(code, { filename: 'advent-player.js' });
  if (!globalThis.Advent?.draw || !globalThis.Advent?.prepare) {
    throw new Error('Failed initializing globalThis.Advent from advent/player.js');
  }
  return true;
}

function validateRenderCapabilitiesOrThrow({ item, vStyle, taskOverlays, useGold, kernelCaps, adventReady }) {
  const styleEngine = String(item?.style?.engine || '').trim();
  const SUPPORTED_ENGINES = new Set(['', 'vk-kernel', 'videokit', 'advent-1']);
  if (styleEngine && !SUPPORTED_ENGINES.has(styleEngine)) {
    throw new Error(`unsupported engine: "${styleEngine}" (style=${item?.id})`);
  }
  if (styleEngine === 'advent-1') {
    if (!adventReady || !globalThis.Advent?.draw || !globalThis.Advent?.prepare) {
      throw new Error(`unsupported engine: "advent-1" not loaded for ${item?.id}`);
    }
    const sel = String(item?.style?.selection || '').trim();
    if (!sel && !item?.style?.png) {
      throw new Error(`invalid advent-1 style ${item?.id}: missing selection or png`);
    }
    return 'advent-1';
  }
  if (item.kind === 'overlay') {
    const rawLayers = item?.style?.layers;
    if (!Array.isArray(rawLayers) || rawLayers.length === 0) {
      throw new Error(`unsupported overlay definition for ${item?.id}: missing non-empty style.layers (engine="${styleEngine}")`);
    }
    const enabled = (taskOverlays || []).filter((ov) => ov && !ov.disabled);
    if (enabled.length === 0) {
      throw new Error(`unsupported overlay definition for ${item?.id}: 0 enabled layers`);
    }
    if (!kernelCaps?.overlayEngine) {
      throw new Error('unsupported engine: ReelsOverlay renderer missing in active vk-kernel');
    }
    const KNOWN_OV_TYPES = new Set(['scroll', 'textcard', 'decor', 'solid_mask', 'text', 'image', 'video']);
    for (const ov of enabled) {
      const lt = String(ov.type || '').trim();
      if (!KNOWN_OV_TYPES.has(lt)) {
        throw new Error(`unsupported layer: overlay type "${lt}" in ${item?.id}`);
      }
      if (ov.scroll_body_bg_enabled && ov.scroll_body_bg_style && ov.scroll_body_bg_style !== 'solid') {
        const bs = String(ov.scroll_body_bg_style);
        const okBrush = bs === 'pill' || Boolean(
          globalThis.ReelsBrushEngine?.isTextBackingStyle?.(bs) ||
          globalThis.ReelsBrushEngine?.TEXT_BACKING_STYLES?.[bs] ||
          globalThis.ReelsBrushEngine?.CARD_BACKGROUND_STYLES?.[bs]
        );
        if (!okBrush) {
          throw new Error(`unsupported layer: scroll_body_bg_style="${bs}" in ${item?.id}`);
        }
      }
    }
    return 'overlay';
  }
  if (!useGold) {
    const eff = vStyle || {};
    if (eff.ph_halo_mask_enabled && !kernelCaps?.phHaloMask) {
      throw new Error(`unsupported layer: ph_halo_mask in ${item?.id} (loaded vk-kernel lacks ph_halo_mask support)`);
    }
    const aeRef = String(eff.ae_engine_ref || item?.style?.ae_engine_ref || '').trim();
    if (aeRef) {
      const hit = globalThis.ReelsAeTypography?.resolveAeEngine?.({ ...eff, ae_engine_ref: aeRef });
      if (!hit) {
        throw new Error(`unsupported engine: AE engine "${aeRef}" in ${item?.id}`);
      }
    }
    const brushStyle = String(eff.box_brush_style || '').trim();
    if (eff.use_box && brushStyle && brushStyle !== 'rect' && brushStyle !== 'none') {
      const hasBacking = Boolean(
        globalThis.ReelsBrushEngine?.isTextBackingStyle?.(brushStyle) ||
        globalThis.ReelsBrushEngine?.TEXT_BACKING_STYLES?.[brushStyle] ||
        globalThis.ReelsBrushEngine?.CARD_BACKGROUND_STYLES?.[brushStyle] ||
        globalThis.ReelsBrushEngine?.hasBrushStyle?.(brushStyle) ||
        brushStyle === 'candy_stripe' ||
        brushStyle === 'torn_cream_paper' ||
        brushStyle === 'xmas_velvet_gold' ||
        brushStyle === 'xmas_candy_ribbon' ||
        brushStyle === 'xmas_pine_snow' ||
        brushStyle === 'drybrush' ||
        brushStyle === 'watercolor' ||
        brushStyle === 'solid' ||
        brushStyle === 'pill'
      );
      // Built-in legacy 3-slice vector/brush aliases in ReelsBrushEngine also cover 'marker', 'acrylic', 'tape', etc.
      const LEGACY_BRUSHES = new Set(['acrylic','marker','ink_stroke','tape','torn_paper','spray','chalk','neon','ribbon','soft_cloud_wash','champagne_gold_bar','bottom_gold_bar','bottom_rose_brush']);
      if (!hasBacking && !LEGACY_BRUSHES.has(brushStyle) && !globalThis.ReelsBrushEngine) {
        throw new Error(`unsupported layer: box_brush_style="${brushStyle}" in ${item?.id}`);
      }
    }
  }
  return useGold ? 'auto-pack' : 'subtitle';
}

function buildAdventAdjustments(item, args) {
  const adj = {};
  const itAdj = item?.adjustments || {};
  const pick = (k) => (args[k] !== '' && args[k] !== undefined ? args[k] : itAdj[k]);
  for (const k of ['font', 'scale', 'dx', 'dy', 'lh', 'ls', 'bold', 'italic', 'tc', 'hc', 'sc', 'sw', 'stroke_on', 'bc', 'bo', 'br', 'box', 'wrap_w', 'text', 'single_line']) {
    const v = pick(k);
    if (v !== undefined && v !== null && v !== '') adj[k] = v;
  }
  if (args.font) adj.font = args.font;
  const basePosY = Number(item?.style?.layout?.pos_y_norm);
  if (adj.dy !== undefined && adj.dy !== '') {
    if (Number.isFinite(basePosY) && String(item?.style?.selection || '').startsWith('D')) {
      adj.pos_y = Math.max(0.08, Math.min(0.92, basePosY + Number(adj.dy) / 100));
      delete adj.dy;
    }
  } else if (Number.isFinite(basePosY) && String(item?.style?.selection || '').startsWith('D')) {
    adj.pos_y = basePosY;
  }
  if (item?.style?.single_line === true || Number(item?.style?.layout?.wrap_lines) === 1) {
    adj.single_line = true;
  }
  return adj;
}

function buildAdventInputCues(cues, styleObj, sanitizeFn) {
  const sel = String(styleObj?.selection || '').trim().toUpperCase();
  const cleanText = (txt) => (sanitizeFn ? sanitizeFn(txt) : String(txt || ''));
  let mapped = (cues || []).map((c, idx) => ({
    index: c.index ?? (idx + 1),
    start: Number(c.start) || 0,
    end: Number(c.end) || 0,
    text: cleanText(c.text || ''),
    _timeUnit: 'sec',
  })).filter((c) => c.text.trim().length > 0);
  // For scrolling/marquee Advent overlays (R*), if a single SRT cue contains multi-line text, expand into timed scroll rows
  if (sel.startsWith('R') && mapped.length === 1 && mapped[0].text.includes('\n')) {
    const lines = mapped[0].text.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    if (lines.length >= 2) {
      const s0 = mapped[0].start;
      const e0 = Math.max(s0 + 1.0, mapped[0].end);
      const step = (e0 - s0) / lines.length;
      mapped = lines.map((ln, li) => ({
        index: li + 1,
        start: Number((s0 + li * step).toFixed(3)),
        end: Number((s0 + (li + 1) * step).toFixed(3)),
        text: ln,
        _timeUnit: 'sec',
      }));
    }
  }
  return mapped;
}

function frameBufferHasVisiblePixels(buf) {
  if (!buf || buf.length < 4) return false;
  for (let i = 3; i < buf.length; i += 64) {
    if (buf[i] > 3) return true;
  }
  return false;
}

function registerEmojiFallbackFont(napi, baseUrl, offline) {
  const cands = [
    path.join(__dirname, 'fonts', 'NotoEmoji-Bold.ttf'),
    path.join(__dirname, 'r2', 'fonts', 'NotoEmoji-Bold.ttf'),
    path.join(FONTS_CACHE_DIR, 'NotoEmoji-Bold.ttf'),
  ];
  const hit = cands.find((p) => fs.existsSync(p) && fs.statSync(p).size > 0);
  if (hit) {
    try { napi.GlobalFonts.registerFromPath(hit, 'Noto Emoji'); } catch {}
    return true;
  }
  if (!offline && baseUrl) {
    try {
      const dl = path.join(FONTS_CACHE_DIR, 'NotoEmoji-Bold.ttf');
      if (tryCurlDownloadToFile(`${baseUrl.replace(/\/+$/, '')}/r2/fonts/NotoEmoji-Bold.ttf`, dl)) {
        napi.GlobalFonts.registerFromPath(dl, 'Noto Emoji');
        return true;
      }
    } catch {}
  }
  return false;
}


function mountVideoKitKernelInProcess(napi, kernelDir) {
  const { createCanvas, Path2D, Image: RawImage, DOMMatrix, DOMPoint, DOMRect } = napi;

  class PatchedImage extends RawImage {
    set src(val) {
      if (typeof val === 'string' && val.startsWith('data:image/svg+xml') && !val.includes(';base64,')) {
        const comma = val.indexOf(',');
        if (comma !== -1) {
          const decoded = decodeURIComponent(val.slice(comma + 1));
          super.src = Buffer.from(decoded, 'utf8');
          return;
        }
      }
      super.src = val;
    }
    get src() {
      return super.src;
    }
  }

  globalThis.window = globalThis;
  globalThis.self = globalThis;
  globalThis.__vnCreateCanvas = createCanvas;
  globalThis.Path2D = Path2D;
  globalThis.Image = PatchedImage;
  if (DOMMatrix) globalThis.DOMMatrix = DOMMatrix;
  if (DOMPoint) globalThis.DOMPoint = DOMPoint;
  if (DOMRect) globalThis.DOMRect = DOMRect;
  globalThis.devicePixelRatio = 1;
  globalThis.localStorage = { getItem: () => null, setItem: () => {}, removeItem: () => {} };
  if (!globalThis.navigator) {
    Object.defineProperty(globalThis, 'navigator', { value: { userAgent: 'Node-NapiCanvas' }, configurable: true });
  }
  globalThis.requestAnimationFrame = (fn) => setTimeout(() => fn(performance.now()), 16);
  globalThis.cancelAnimationFrame = clearTimeout;
  globalThis.document = {
    createElement(tag) {
      const t = String(tag || '').toLowerCase();
      if (t === 'canvas') return createCanvas(1080, 1920);
      if (t === 'img') return new Image();
      return {
        style: {},
        getContext: () => createCanvas(2, 2).getContext('2d'),
        addEventListener: () => {},
      };
    },
    getElementById: () => null,
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: () => {},
    body: { appendChild: () => {} },
    fonts: { check: () => true, ready: Promise.resolve() },
  };

  for (const f of KERNEL_FILES) {
    const code = fs.readFileSync(path.join(kernelDir, f), 'utf8');
    vm.runInThisContext(code, { filename: f });
  }
}

function parseFrameRateExpr(raw) {
  if (!raw) return 0;
  const s = String(raw).trim();
  if (s.includes('/')) {
    const [num, den] = s.split('/').map(Number);
    if (Number.isFinite(num) && Number.isFinite(den) && num > 0 && den > 0) {
      return num / den;
    }
    return 0;
  }
  const v = Number(s);
  return Number.isFinite(v) && v > 0 ? v : 0;
}

function resolveVideoFps(streamInfo) {
  const avgFps = parseFrameRateExpr(streamInfo?.avg_frame_rate);
  const rFps = parseFrameRateExpr(streamInfo?.r_frame_rate);
  if (avgFps >= 1 && avgFps <= 120) return avgFps;
  if (rFps >= 1 && rFps <= 120) return rFps;
  if (avgFps > 0) return avgFps;
  if (rFps > 0) return rFps;
  return 30;
}

function probeVideo(videoPath) {
  const res = spawnSync(
    'ffprobe',
    [
      '-v', 'error',
      '-select_streams', 'v:0',
      '-show_entries', 'stream=width,height,avg_frame_rate,r_frame_rate,duration',
      '-show_entries', 'format=duration',
      '-of', 'json',
      videoPath,
    ],
    { encoding: 'utf8' }
  );
  if (res.status !== 0) {
    throw new Error(`ffprobe failed on ${videoPath}: ${res.stderr}`);
  }
  const info = JSON.parse(res.stdout || '{}');
  const st = info.streams?.[0] || {};
  const width = Number(st.width) || 1080;
  const height = Number(st.height) || 1920;
  const fps = resolveVideoFps(st);
  const duration = Number(st.duration) || Number(info.format?.duration) || 6.0;
  return { width, height, fps, duration };
}

let _nvencChecked = null;
function detectWorkingNvenc() {
  if (_nvencChecked !== null) return _nvencChecked;
  try {
    const r = spawnSync(
      'ffmpeg',
      ['-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=c=black:s=64x64:d=0.04', '-c:v', 'h264_nvenc', '-f', 'null', '-'],
      { encoding: 'utf8', timeout: 5000 }
    );
    _nvencChecked = r.status === 0;
  } catch {
    _nvencChecked = false;
  }
  return _nvencChecked;
}

function normalizeVnText(s) {
  return String(s || '')
    .normalize('NFC')
    .replace(/\bGiê[\s\-]?su\b/giu, 'Giê-su')
    .replace(/\bKi[\s\-]?tô\b/giu, 'Ki-tô');
}

function parseSrtToRawCuesLegacy(srtText) {
  const clean = String(srtText || '').replace(/^\uFEFF/, '').trim();
  if (!clean) return [];
  const toSec = (ts) => {
    const [h, m, s] = ts.replace(',', '.').split(':');
    return Number(h) * 3600 + Number(m) * 60 + parseFloat(s);
  };
  const cues = [];
  for (const block of clean.split(/\r?\n\r?\n+/)) {
    const lns = block.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    if (lns.length < 2) continue;
    const ti = lns[1].includes('-->') ? 1 : 0;
    const m = lns[ti]?.match(/(\d+:\d+:\d+[,.]\d+)\s*-->\s*(\d+:\d+:\d+[,.]\d+)/);
    if (!m) continue;
    const text = normalizeVnText(lns.slice(ti + 1).join('\n'));
    if (text) {
      cues.push({ start: toSec(m[1]), end: toSec(m[2]), text, _timeUnit: 'sec' });
    }
  }
  return cues;
}

function collectAllFontFamilies(item) {
  const set = new Set();
  if (item.font_family) set.add(item.font_family);
  const s = item.style || {};
  if (s.typography?.font_family) set.add(s.typography.font_family);
  if (s.raw_style_params?.font_family) set.add(s.raw_style_params.font_family);
  for (const lay of s.layers || []) {
    for (const k of ['font_family', 'scroll_title_font_family', 'title_font_family', 'body_font_family', 'footer_font_family']) {
      if (lay?.[k]) set.add(String(lay[k]).trim());
    }
  }
  return [...set].filter(Boolean);
}

async function ensureAndRegisterItemFonts(GlobalFonts, baseUrl, item, offline = false, args = {}) {
  const dirs = getHostCacheDirs(baseUrl);
  const allowBundledMyanmar = isBurmeseStudioContext({ ...args, baseUrl });
  fs.mkdirSync(dirs.fontsDir, { recursive: true });
  const localBundledFontsDir = path.join(__dirname, 'fonts');
  const localR2FontsDir = path.join(__dirname, 'r2', 'fonts');
  const registered = new Set();

  const resolveFontPath = async (rawName, remoteUrl) => {
    const cleanName = path.basename(String(rawName || '').trim());
    const findBundled = () => {
      if (!cleanName) return '';
      for (const dir of [localBundledFontsDir, localR2FontsDir]) {
        const bundledCandidate = path.join(dir, cleanName);
        if (fs.existsSync(bundledCandidate) && fs.statSync(bundledCandidate).size > 0) {
          return bundledCandidate;
        }
      }
      return '';
    };
    if (cleanName) {
      if (allowBundledMyanmar) {
        const hit = findBundled();
        if (hit) return hit;
      }
      const cachedCandidate = safeResolveWithin(dirs.fontsDir, cleanName);
      if (fs.existsSync(cachedCandidate) && fs.statSync(cachedCandidate).size > 0) {
        return cachedCandidate;
      }
      if (offline) {
        const bundledFallback = findBundled();
        if (bundledFallback) return bundledFallback;
        throw new Error(
          allowBundledMyanmar
            ? `Font ${cleanName} not found locally in render_engine/fonts (offline mode enabled).`
            : `Font ${cleanName} not found in host cache ${dirs.fontsDir} (offline mode enabled).`
        );
      }
      try {
        return await ensureCachedFile(remoteUrl, cachedCandidate);
      } catch (dlErr) {
        const bundledFallback = findBundled();
        if (bundledFallback) return bundledFallback;
        throw dlErr;
      }
    }
    if (offline) {
      throw new Error(`Invalid empty font filename in offline mode: ${rawName}`);
    }
    return ensureCachedFile(remoteUrl, safeResolveWithin(dirs.fontsDir, cleanName));
  };

  for (const rf of item.assets?.required_fonts || []) {
    try {
      const rawName = rf.file || path.basename(new URL(rf.url).pathname);
      const localTtf = await resolveFontPath(rawName, rf.url);
      if (rf.family && !registered.has(`${rf.family}|${localTtf}`)) {
        GlobalFonts.registerFromPath(localTtf, rf.family);
        registered.add(`${rf.family}|${localTtf}`);
      }
    } catch (fontErr) {
      process.stderr.write(`[vn_sub_render] WARNING: font registration skipped for ${rf?.family || rf?.file}: ${fontErr?.message || fontErr}\n`);
    }
  }

  const allNeeded = collectAllFontFamilies(item);
  const missingFams = allNeeded.filter((fam) => ![...registered].some((k) => k.startsWith(`${fam}|`)));
  if (missingFams.length > 0) {
    let fontsMap = {};
    const bundledRegs = [
      path.join(__dirname, 'r2', 'fonts_registry.json'),
      path.resolve(__dirname, '..', '04_五库核心JSON配置与示例数据', 'fonts_registry.json'),
    ];
    const regCandidates = allowBundledMyanmar
      ? bundledRegs
      : [dirs.fontsRegistryPath, ...bundledRegs];
    for (const localRegPath of regCandidates) {
      if (fs.existsSync(localRegPath)) {
        try {
          const regObj = JSON.parse(fs.readFileSync(localRegPath, 'utf8'));
          const candMap = regObj.fonts || regObj || {};
          fontsMap = { ...candMap, ...fontsMap };
          if (allowBundledMyanmar && Object.keys(fontsMap).length > 0) break;
        } catch {}
      }
    }
    if ((Object.keys(fontsMap).length === 0 || !allowBundledMyanmar) && !offline) {
      try {
        const regResp = await fetchJson(`${baseUrl}/api/v1/fonts`);
        if (regResp?.fonts && Object.keys(regResp.fonts).length > 0) {
          fontsMap = { ...fontsMap, ...regResp.fonts };
          try {
            fs.mkdirSync(path.dirname(dirs.fontsRegistryPath), { recursive: true });
            fs.writeFileSync(dirs.fontsRegistryPath, JSON.stringify({ fonts: regResp.fonts }), 'utf8');
          } catch {}
        }
      } catch {}
    }
    for (const fam of missingFams) {
      const info = fontsMap[fam];
      if (!info) continue;
      const ttfs = info.all_ttfs?.length ? info.all_ttfs : (info.web_ttf ? [info.web_ttf] : []);
      for (const fk of ttfs) {
        try {
          const fname = path.basename(fk);
          const localTtf = await resolveFontPath(fname, `${baseUrl}/r2/${encodeURI(fk)}`);
          GlobalFonts.registerFromPath(localTtf, fam);
        } catch (famErr) {
          process.stderr.write(`[vn_sub_render] WARNING: fallback font skipped for ${fam}: ${famErr?.message || famErr}\n`);
        }
      }
    }
  }
}

function buildEffectiveSubtitleStyle(item) {
  const def = globalThis.ReelsStyleEngine?.DEFAULT_SUBTITLE_STYLE || {};
  const s = item.style || {};
  const raw = s.raw_style_params || {};
  const merged = { ...def, ...raw };
  merged.box_connected = (raw.box_connected === true);
  const adj = item.adjustments;

  if (adj && adj.hasChanges) {
    const scale = Number(adj.scale) || 1;
    if (adj.font) merged.font_family = adj.font;
    if (adj.bold !== null && adj.bold !== undefined) {
      const isBold = adj.bold === 1 || adj.bold === true || adj.bold === '1';
      merged.bold = isBold;
      merged.font_weight = isBold ? 900 : 400;
    }
    if (scale !== 1) {
      merged.fontsize = Math.round((Number(merged.fontsize) || 84) * scale);
      if (merged.border_width) merged.border_width = Number(merged.border_width) * scale;
      if (merged.box_padding_x != null) merged.box_padding_x = Number(merged.box_padding_x) * scale;
      if (merged.box_padding_y != null) merged.box_padding_y = Number(merged.box_padding_y) * scale;
      if (merged.box_radius != null) merged.box_radius = Number(merged.box_radius) * scale;
      if (merged.line_spacing != null && Number(merged.line_spacing) > 4) {
        merged.line_spacing = Number(merged.line_spacing) * scale;
      }
    }
    if (adj.dx) {
      const baseX = Number.isFinite(Number(merged.pos_x)) ? Number(merged.pos_x) : 0.5;
      merged.pos_x = Math.max(0.1, Math.min(0.9, baseX + Number(adj.dx) / 100));
    }
    if (adj.dy) {
      const baseY = Number.isFinite(Number(merged.pos_y)) ? Number(merged.pos_y) : 0.7;
      merged.pos_y = Math.max(0.12, Math.min(0.88, baseY + Number(adj.dy) / 100));
    }
    if (adj.lh && Number(adj.lh) !== 1) {
      const lh = Number(adj.lh);
      const curLs = Number(merged.line_spacing);
      if (curLs > 0 && curLs <= 4) merged.line_spacing = Math.round(curLs * lh * 100) / 100;
      else merged.line_spacing = Math.round(Math.max(12, Number.isFinite(curLs) ? curLs : 28) * lh);
    }
    if (adj.ls) {
      merged.letter_spacing = (Number(merged.letter_spacing) || 0) + Number(adj.ls);
    }
    if (adj.stroke_on !== null && adj.stroke_on !== undefined) {
      const strokeOn = Boolean(adj.stroke_on);
      merged.use_stroke = strokeOn;
      merged.stroke = strokeOn;
      merged.fullpage_typewriter_body_stroke_enabled = strokeOn;
      merged.fullpage_typewriter_title_stroke_enabled = strokeOn;
      if (strokeOn) {
        if (!(Number(merged.opacity_outline) > 20)) merged.opacity_outline = 255;
        merged.tw_revealed_stroke_opacity = 1.0;
        if (adj.sw != null) {
          const effSw = Math.max(1, Number(adj.sw)) * scale;
          merged.border_width = effSw;
          merged.stroke_width = effSw;
          merged.fullpage_typewriter_body_stroke_width = effSw;
          merged.fullpage_typewriter_title_stroke_width = effSw;
          if (merged.stroke_expand_enabled && !adj.sc) {
            merged.stroke_expand_step = Math.max(1.5, Math.round(effSw * 0.75 * 10) / 10);
          }
        } else if (!(Number(merged.border_width) > 0) && !merged.stroke_expand_enabled) {
          merged.border_width = 5 * scale;
          merged.stroke_width = 5 * scale;
        }
        if (adj.sc) {
          const hex = adj.sc.startsWith('#') ? adj.sc : `#${adj.sc}`;
          merged.color_outline = hex;
          merged.stroke_color = hex;
          merged.tw_revealed_stroke_color = hex;
          merged.fullpage_typewriter_body_stroke_color = hex;
          merged.fullpage_typewriter_title_stroke_color = hex;
          merged.stroke_expand_enabled = false;
          merged.outline_gradient_enabled = false;
        }
      } else {
        merged.border_width = 0;
        merged.stroke_width = 0;
        merged.opacity_outline = 0;
        merged.stroke_expand_enabled = false;
        merged.outline_gradient_enabled = false;
        merged.extrude_3d_enabled = false;
        merged.dynamic_box_stroke = false;
        merged.tw_revealed_stroke_opacity = 0;
        merged.tw_unrevealed_stroke_opacity = 0;
      }
    }
    if (adj.shadow_on !== null && adj.shadow_on !== undefined) {
      const shOn = adj.shadow_on === 1 || adj.shadow_on === true || adj.shadow_on === '1';
      merged.use_shadow = shOn;
      merged.shadow = shOn;
      if (shOn) {
        if (!(Number(merged.opacity_shadow) > 20)) merged.opacity_shadow = 210;
        if (adj.sh_c) {
          const hex = adj.sh_c.startsWith('#') ? adj.sh_c : `#${adj.sh_c}`;
          merged.color_shadow = hex;
          merged.shadow_color = hex;
        }
        if (adj.sh_blur != null) {
          merged.shadow_blur = Math.round(Number(adj.sh_blur) * scale);
        } else if (!(Number(merged.shadow_blur) > 0)) {
          merged.shadow_blur = Math.round(8 * scale);
        }
        if (adj.sh_y != null) {
          merged.shadow_offset_y = Math.round(Number(adj.sh_y) * scale);
          merged.shadow_depth = Math.round(Number(adj.sh_y) * scale);
        } else if (!(Number(merged.shadow_offset_y) > 0) && !(Number(merged.shadow_depth) > 0)) {
          merged.shadow_offset_y = Math.round(4 * scale);
          merged.shadow_depth = Math.round(4 * scale);
        }
      } else {
        merged.opacity_shadow = 0;
        merged.shadow_blur = 0;
        merged.shadow_depth = 0;
        merged.shadow_offset_x = 0;
        merged.shadow_offset_y = 0;
        merged.glow_layers = [];
      }
    } else if (merged.use_shadow || Number(merged.shadow_blur) > 0 || Number(merged.shadow_depth) > 0) {
      if (adj.sh_c) {
        const hex = adj.sh_c.startsWith('#') ? adj.sh_c : `#${adj.sh_c}`;
        merged.color_shadow = hex;
        merged.shadow_color = hex;
      }
      if (adj.sh_blur != null) merged.shadow_blur = Math.round(Number(adj.sh_blur) * scale);
      if (adj.sh_y != null) {
        merged.shadow_offset_y = Math.round(Number(adj.sh_y) * scale);
        merged.shadow_depth = Math.round(Number(adj.sh_y) * scale);
      }
    }
    if (adj.box !== null && adj.box !== undefined) {
      const boxOn = adj.box === 1 || adj.box === true || adj.box === '1';
      merged.use_box = boxOn;
      merged.bg_enabled = boxOn;
      merged.fullpage_typewriter_body_box_enabled = boxOn;
      merged.fullpage_typewriter_title_box_enabled = boxOn;
      if (!boxOn) {
        merged.box_wipe_enabled = false;
        if (merged.anim_in_type === 'box_wipe') merged.anim_in_type = 'fade';
        merged.dynamic_box = false;
        merged.adv_bg_enabled = false;
      } else {
        if (!(Number(merged.box_padding_x) >= 10)) merged.box_padding_x = Math.round(20 * scale);
        if (!(Number(merged.box_padding_y) >= 6)) merged.box_padding_y = Math.round(12 * scale);
        if (!raw?.use_box && merged.box_adaptive_width === undefined) merged.box_adaptive_width = true;
        if (!(Number(merged.opacity_bg) > 15)) merged.opacity_bg = 217;
      }
    }
    if (merged.use_box) {
      if (adj.box_px != null) {
        const px = Math.round(Number(adj.box_px) * scale);
        merged.box_padding_x = px;
        merged.bg_padding_x = px;
      }
      if (adj.box_py != null) {
        const py = Math.round(Number(adj.box_py) * scale);
        merged.box_padding_y = py;
        merged.bg_padding_y = py;
      }
      if (adj.bo != null) {
        const op255 = Math.round((Number(adj.bo) / 100) * 255);
        merged.opacity_bg = op255;
        merged.bg_opacity = Number(adj.bo) / 100;
        merged.fullpage_typewriter_body_box_opacity = op255;
        merged.fullpage_typewriter_title_box_opacity = op255;
        if (merged.dynamic_box) merged.opacity_high_bg = op255;
      }
      if (adj.br != null) {
        const radPx = Number(adj.br) * scale;
        merged.box_radius = radPx;
        merged.bg_radius = radPx;
        if (merged.dynamic_box) merged.dynamic_radius = radPx;
        if (merged.box_brush_style && merged.box_brush_style !== 'rect' && merged.box_brush_style !== 'none') {
          merged.box_brush_style = 'rect';
        }
      }
      if (adj.bc) {
        const hex = adj.bc.startsWith('#') ? adj.bc : `#${adj.bc}`;
        merged.color_bg = hex;
        merged.bg_color = hex;
        merged.fullpage_typewriter_body_box_color = hex;
        merged.fullpage_typewriter_title_box_color = hex;
        merged.bg_gradient_enabled = false;
        merged.adv_bg_gradient_enabled = false;
        merged.box_transition_enabled = false;
        if (merged.box_brush_style && merged.box_brush_style !== 'rect') {
          merged.box_brush_color_mode = 'tint';
        }
        if (merged.dynamic_box && !raw?.use_box) {
          merged.color_high_bg = hex;
        }
      }
    }
    if (adj.anim && adj.anim !== 'default') {
      merged.anim_in_type = adj.anim;
      merged.box_wipe_enabled = adj.anim === 'box_wipe';
    }
  }
  return merged;
}

async function reportTrackUse(baseUrl, code, event = 'render_complete') {
  try {
    const ac = new AbortController();
    const timer = setTimeout(() => ac.abort(), 5000);
    if (process.env.REELS_OFFLINE !== '1') await fetch(`${baseUrl.replace(/\/+$/, '')}/api/v1/items/${encodeURIComponent(code)}/track-use`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'User-Agent': 'vn-sub-render/4.5' },
      body: JSON.stringify({ event, client: 'vn_sub_render' }),
      signal: ac.signal,
    });
    clearTimeout(timer);
  } catch {
    // Non-fatal: never fail a completed render if telemetry times out or offline.
  }
}

function loadLocalStyleItemFallback(codeClean, args = {}, { allowCrossLangBundled = false } = {}) {
  const cleanId = String(codeClean || '').trim().toUpperCase();
  let targetBaseId = cleanId;
  let presetOverrides = {};

  if (cleanId.startsWith('C-')) {
    const decoded = decodePresetShortCode(cleanId);
    if (decoded && decoded.base_id) {
      targetBaseId = String(decoded.base_id).toUpperCase();
      presetOverrides = { ...(decoded.overrides || {}) };
    }
  }

  const dirs = getHostCacheDirs(args.baseUrl || DEFAULT_BASE_URL);
  const allowBundledMyanmar = isBurmeseStudioContext(args);
  const bundledCandidates = [
    path.resolve(__dirname, 'r2', 'json', `${targetBaseId}.json`),
    path.resolve(__dirname, 'styles_json', `${targetBaseId}.json`),
    path.resolve(__dirname, '..', '04_五库核心JSON配置与示例数据', 'styles_json', `${targetBaseId}.json`),
  ];
  const candidates = allowBundledMyanmar
    ? bundledCandidates
    : (allowCrossLangBundled
        ? [path.join(dirs.jsonDir, `${targetBaseId}.json`), ...bundledCandidates]
        : [path.join(dirs.jsonDir, `${targetBaseId}.json`)]);
  for (const p of candidates) {
    if (fs.existsSync(p)) {
      const parsed = JSON.parse(fs.readFileSync(p, 'utf8'));
      const styleObj = parsed?.style && typeof parsed.style === 'object' ? parsed.style : parsed;
      const itemWrap = parsed?.style && typeof parsed.style === 'object' ? parsed : null;
      const kind = itemWrap?.kind || (targetBaseId.startsWith('O-') ? 'overlay' : 'subtitle');
      const adj = { ...presetOverrides };
      let hasChanges = Boolean(adj.hasChanges || Object.keys(adj).length > 0);
      for (const k of ['scale', 'dy', 'lh', 'ls', 'font', 'anim']) {
        if (args[k] !== '' && args[k] !== undefined) {
          adj[k] = args[k];
          hasChanges = true;
        }
      }
      return {
        id: itemWrap?.id || targetBaseId,
        base_id: itemWrap?.base_id || targetBaseId,
        preset_code: cleanId !== targetBaseId ? cleanId : null,
        kind,
        assets: itemWrap?.assets,
        font_family: adj.font || styleObj?.typography?.font_family || styleObj?.raw_style_params?.font_family || '',
        style: styleObj,
        adjustments: hasChanges ? { ...adj, hasChanges: true } : null,
      };
    }
  }
  return null;
}

function isOverlayLayerStaticAt(ov, t) {
  if (!ov || ov.disabled) return true;
  if (Array.isArray(ov.independent_effects) && ov.independent_effects.length > 0) return false;
  if (Number(ov.bg_top_mascot_speed) > 0) return false;

  const ovStart = parseFloat(ov.start || 0);
  const ovEnd = parseFloat(ov.end || 9999);
  const animIn = String(ov.anim_in_type || 'none').trim().toLowerCase();
  const animOut = String(ov.anim_out_type || 'none').trim().toLowerCase();
  if (animIn && animIn !== 'none') {
    if (animIn !== 'fade') return false;
    const durIn = Number(ov.anim_in_duration) || 0.35;
    if (t < ovStart + durIn + 0.05) return false;
  }
  if (animOut && animOut !== 'none') {
    if (animOut !== 'fade') return false;
    const durOut = Number(ov.anim_out_duration) || 0.35;
    if (t > ovEnd - durOut - 0.05) return false;
  }

  if (ov.type === 'solid_mask' || ov.type === 'textcard') {
    return true;
  }
  if (ov.type === 'decor') {
    return !ov.decor_floating_particles
      && !ov.decor_glow_stars
      && !ov.decor_glow
      && !(Number(ov.decor_speed) > 0);
  }
  if (ov.type === 'scroll') {
    return ov.scroll_static === true
      && !ov.scroll_typewriter_enabled
      && !ov.scroll_focus_flow_enabled
      && !ov.scroll_tw_cursor_enabled;
  }
  return false;
}

function loadLocalComboPack(codeClean) {
  const upper = String(codeClean || '').trim().toUpperCase();
  if (!upper) return null;
  const candidates = [
    path.resolve(__dirname, '..', 'assets_catalog', 'combo_packs.json'),
    path.resolve(__dirname, 'combo_packs.json'),
  ];
  for (const cand of candidates) {
    if (!fs.existsSync(cand)) continue;
    try {
      const parsed = JSON.parse(fs.readFileSync(cand, 'utf8'));
      const packs = Array.isArray(parsed?.packs) ? parsed.packs : (Array.isArray(parsed) ? parsed : []);
      for (const p of packs) {
        if (!p || typeof p !== 'object') continue;
        if (String(p.id || '').trim().toUpperCase() === upper) return p;
        const aliases = Array.isArray(p.aliases) ? p.aliases : [];
        if (aliases.some((a) => String(a || '').trim().toUpperCase() === upper)) return p;
      }
    } catch {}
  }
  return null;
}

function readCueStyleMap(cuesJsonPath) {
  const byIndex = new Map();
  const byPos = [];
  if (!cuesJsonPath || !fs.existsSync(cuesJsonPath)) {
    return { byIndex, byPos };
  }
  const parsed = JSON.parse(fs.readFileSync(cuesJsonPath, 'utf8'));
  const list = Array.isArray(parsed) ? parsed : (Array.isArray(parsed?.cues) ? parsed.cues : []);
  for (const c of list) {
    if (!c || typeof c !== 'object') continue;
    const sc = String(c.s_code || c.style_code || '').trim().toUpperCase();
    byPos.push(sc);
    if (c.index != null) {
      byIndex.set(String(c.index), sc);
    }
  }
  return { byIndex, byPos };
}

function buildCueStyleVisual(item, lockMod, args) {
  const effStyle = buildEffectiveSubtitleStyle(item);
  let vStyle = typeof globalThis.getWritingVisualStyle === 'function'
    ? globalThis.getWritingVisualStyle(effStyle)
    : effStyle;
  if (!args.resegment) {
    const hasExplicitDy = Boolean(item.adjustments?.dy || (args.dy !== '' && args.dy !== undefined));
    vStyle = lockMod.neutralizeStyleForLockedCues(vStyle, {
      wordSpacing: args.ws !== '' ? Number(args.ws) : undefined,
      hasExplicitDy,
    });
  }
  const apEngine = resolveAutoPackEngine(item, args);
  if (apEngine) {
    vStyle.anim_in_type = 'kinetic_glow_stack';
  }
  return { effStyle, vStyle, apEngine };
}

function isCueTimeVaryingAnim(vStyle) {
  const animInType = vStyle?.anim_in_type || 'none';
  const animOutType = vStyle?.anim_out_type || 'none';
  const isVarying = Boolean(
    vStyle && (
      vStyle.box_wipe_enabled ||
      animInType === 'box_wipe' ||
      animInType === 'typewriter' ||
      animInType === 'zoom_typewriter' ||
      vStyle.fullpage_typewriter ||
      vStyle.scrolling_mode ||
      animInType === 'wave' ||
      animInType === 'pendulum' ||
      animInType === 'floating' ||
      animInType === 'holy_glow' ||
      animInType === 'blur_sharp' ||
      animInType === 'kinetic_glow_stack' ||
      animInType === 'rolling_rainbow_karaoke' ||
      animInType === 'rolling_quill_karaoke' ||
      animInType === 'three_word_focus_stack' ||
      animInType === 'word_pop_random' ||
      animInType === 'word_pop_random_pulse' ||
      animInType === 'letter_jump' ||
      animInType === 'char_bounce' ||
      animInType === 'scatter_pop' ||
      animInType === 'word_random_position' ||
      animInType === 'feather_wipe' ||
      animInType === 'speech_feather_wipe' ||
      animInType === 'underline_sweep' ||
      animInType === 'flash_highlight' ||
      animInType === 'metronome' ||
      (vStyle.mixed_layout && vStyle.mixed_layout !== 'none') ||
      vStyle.stroke_expand_enabled ||
      vStyle.box_transition_enabled ||
      vStyle.spectrum_enabled ||
      (globalThis.ReelsAnimEngine?.isCharAnimType && globalThis.ReelsAnimEngine.isCharAnimType(animInType)) ||
      (globalThis.ReelsAeTypography?.isTimeVaryingAeStyle && globalThis.ReelsAeTypography.isTimeVaryingAeStyle(vStyle))
    )
  );
  const steadyInDur = (animInType !== 'none') ? (Number(vStyle?.anim_in_duration) || 0.32) : 0;
  const steadyOutDur = (animOutType !== 'none') ? (Number(vStyle?.anim_out_duration) || 0.25) : 0;
  return { isVarying, steadyInDur, steadyOutDur };
}

async function resolveStyleItem(codeClean, args, queryOverrides, fetchJsonFn = fetchJson) {
  const localPack = loadLocalComboPack(codeClean);
  if (localPack) {
    return {
      item: { ...localPack, kind: 'combo_pack' },
      styleSource: 'local_combo_pack',
      comboPack: localPack,
    };
  }
  const allowBundledMyanmar = isBurmeseStudioContext(args);
  const useCloudFirst = Boolean(args.preferCloud || !allowBundledMyanmar);
  const dirs = getHostCacheDirs(args.baseUrl || DEFAULT_BASE_URL);

  const persistHostCachedItem = (item) => {
    if (!item || dirs.isDefaultMy) return;
    try {
      const baseId = String(item.base_id || item.id || codeClean).trim().toUpperCase();
      if (!baseId) return;
      fs.mkdirSync(dirs.jsonDir, { recursive: true });
      fs.writeFileSync(path.join(dirs.jsonDir, `${baseId}.json`), JSON.stringify(item), 'utf8');
    } catch {}
  };

  if (useCloudFirst && !args.offline) {
    try {
      const itemResp = await fetchJsonFn(`${args.baseUrl}/api/v1/items/${encodeURIComponent(codeClean)}?${queryOverrides.toString()}`);
      persistHostCachedItem(itemResp.item);
      return { item: itemResp.item, styleSource: 'cloud' };
    } catch (err) {
      const localItem = loadLocalStyleItemFallback(codeClean, args, { allowCrossLangBundled: true });
      if (localItem) return { item: localItem, styleSource: 'local_fallback' };
      throw err;
    }
  }
  const localItem = loadLocalStyleItemFallback(codeClean, args);
  if (localItem) {
    return { item: localItem, styleSource: 'local' };
  }
  if (args.offline) {
    throw new Error(
      allowBundledMyanmar
        ? `Style ${codeClean} not found locally in render_engine/r2/json (offline mode enabled).`
        : `Style ${codeClean} not found in host cache ${dirs.jsonDir} (offline mode enabled).`
    );
  }
  const itemResp = await fetchJsonFn(`${args.baseUrl}/api/v1/items/${encodeURIComponent(codeClean)}?${queryOverrides.toString()}`);
  persistHostCachedItem(itemResp.item);
  return { item: itemResp.item, styleSource: 'cloud_fallback' };
}

async function main() {
  const tStart = performance.now();
  const args = parseArgs(process.argv);
  if (!args.code || !args.video || !args.out) {
    throw new Error('Usage: node vn_sub_render.mjs --code <S-026|O-039|C-XXXX> --video <in.mp4> [--srt <in.srt>] --out <out.mp4> [--offline] [--prefer-cloud] [--base-url <url>]');
  }
  if (!args.offline) {
    args.baseUrl = assertSafeBaseUrl(args.baseUrl);
  }

  const queryOverrides = new URLSearchParams({ preview: '1' });
  for (const k of ['scale', 'dy', 'lh', 'ls', 'font', 'anim']) {
    if (args[k] !== '' && args[k] !== undefined) queryOverrides.set(k, String(args[k]));
  }

  const codeClean = args.code.trim();
  const requestedCodeOriginal = codeClean;
  let styleFallbackUsed = false;
  let styleFallbackReason = '';
  let initialRes;
  try {
    initialRes = await resolveStyleItem(codeClean, args, queryOverrides);
  } catch (styleResolveErr) {
    const upperReq = codeClean.toUpperCase();
    const isElementReq = upperReq.startsWith('E-');
    if (isElementReq) throw styleResolveErr;
    const isOverlayReq = upperReq.startsWith('O-') || /^C-O/i.test(upperReq);
    const safeFallbackId = isOverlayReq ? 'O-250' : 'S-889';
    const fbItem = loadLocalStyleItemFallback(
      safeFallbackId,
      { ...args, lang: 'my', baseUrl: DEFAULT_BASE_URL },
      { allowCrossLangBundled: true }
    );
    if (!fbItem) throw styleResolveErr;
    styleFallbackUsed = true;
    styleFallbackReason = String(styleResolveErr?.message || styleResolveErr);
    process.stderr.write(
      `[vn_sub_render] WARNING: style ${codeClean} failed to resolve (${styleFallbackReason}); falling back to safe ${safeFallbackId}\n`
    );
    initialRes = { item: fbItem, styleSource: 'emergency_safe_fallback' };
  }
  let comboPack = initialRes.comboPack || (initialRes.item?.kind === 'combo_pack' ? initialRes.item : null);
  let item = initialRes.item;
  let styleSource = initialRes.styleSource;

  const cueStyleMap = readCueStyleMap(args.cuesJson);
  const defaultMemberCode = comboPack
    ? String(comboPack.default_member_id || 'S-1091').trim().toUpperCase()
    : String(item.preset_code || item.id || codeClean).trim().toUpperCase();

  const resolvedByCode = new Map();
  if (comboPack) {
    const primaryRes = await resolveStyleItem(defaultMemberCode, args, queryOverrides);
    item = primaryRes.item;
    resolvedByCode.set(defaultMemberCode, primaryRes.item);
  } else {
    resolvedByCode.set(String(codeClean).trim().toUpperCase(), item);
    if (item?.id) resolvedByCode.set(String(item.id).trim().toUpperCase(), item);
    if (item?.preset_code) resolvedByCode.set(String(item.preset_code).trim().toUpperCase(), item);
  }

  const extraCodes = new Set();
  for (const sc of cueStyleMap.byIndex.values()) {
    if (sc) extraCodes.add(sc);
  }
  for (const sc of cueStyleMap.byPos) {
    if (sc) extraCodes.add(sc);
  }
  for (const sc of extraCodes) {
    if (comboPack && sc === String(comboPack.id || '').trim().toUpperCase()) {
      continue;
    }
    if (!resolvedByCode.has(sc)) {
      try {
        const subRes = await resolveStyleItem(sc, args, queryOverrides);
        resolvedByCode.set(sc, subRes.item);
      } catch (extraErr) {
        process.stderr.write(
          `[vn_sub_render] WARNING: per-cue style ${sc} unavailable (${extraErr?.message || extraErr}); reusing primary style ${item?.id}\n`
        );
        resolvedByCode.set(sc, item);
      }
    }
  }
  fs.mkdirSync(path.dirname(path.resolve(args.out)), { recursive: true });

  const useNvenc = detectWorkingNvenc();
  const vcodecArgs = useNvenc
    ? ['-c:v', 'h264_nvenc', '-cq', '19', '-pix_fmt', 'yuv420p']
    : ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-pix_fmt', 'yuv420p'];

  // Fast path for transparent WebM Element (`E-*`)
  if (item.kind === 'element' && item.assets?.webm_alpha_url) {
    const dirs = getHostCacheDirs(args.baseUrl);
    const elId = String(item.base_id || item.id || 'element').replace(/[^A-Za-z0-9_-]/g, '');
    const elPath = await ensureCachedFile(item.assets.webm_alpha_url, safeResolveWithin(dirs.elementsDir, `${elId}.webm`));
    const rawFlt = String(item.ffmpeg_overlay_filter || '[0:v][1:v]overlay=0:0:format=auto');
    if (!/^[a-zA-Z0-9_\[\]:;=+\-*/().,\s]+$/.test(rawFlt)) {
      throw new Error(`Unsafe FFmpeg filter expression rejected: ${rawFlt}`);
    }
    const ff = spawnSync(
      'ffmpeg',
      ['-y', '-i', args.video, '-c:v', 'libvpx-vp9', '-stream_loop', '-1', '-i', elPath, '-filter_complex', `${rawFlt}:shortest=1`, ...vcodecArgs, '-c:a', 'copy', args.out],
      { encoding: 'utf8' }
    );
    if (ff.status !== 0) throw new Error(`FFmpeg element overlay failed:\n${ff.stderr}`);
    if (!args.offline && fs.existsSync(args.out) && fs.statSync(args.out).size > 0) {
      await reportTrackUse(args.baseUrl, item.base_id || item.id, 'render_complete');
    }
    console.log(JSON.stringify({ ok: true, mode: 'element_webm', style_source: styleSource, offline: Boolean(args.offline), encoder: useNvenc ? 'h264_nvenc' : 'libx264', code: item.id, output: path.resolve(args.out) }));
    return;
  }

  // Headless In-Process Skia + VideoKit Native Kernel Pipeline
  const napi = ensureNapiCanvas();
  const kernelDir = await ensureKernelFiles(args.baseUrl, args.offline);
  mountVideoKitKernelInProcess(napi, kernelDir);
  const kernelCaps = detectKernelCapabilities(kernelDir);
  registerEmojiFallbackFont(napi, args.baseUrl, args.offline);
  const apEngine = resolveAutoPackEngine(item, args);
  let anyGold = Boolean(apEngine);
  let needSeriesPunct = apEngine?.kind === 'series';
  for (const candItem of resolvedByCode.values()) {
    const candAp = resolveAutoPackEngine(candItem, args);
    if (candAp) {
      anyGold = true;
      if (candAp.kind === 'series') needSeriesPunct = true;
    }
    if (!candAp || args.font) {
      await ensureAndRegisterItemFonts(napi.GlobalFonts, args.baseUrl, candItem, args.offline, args);
    }
  }
  const useGold = Boolean(apEngine);
  if (anyGold && !args.font) {
    if (needSeriesPunct) {
      napi.GlobalFonts.registerFromPath(path.join(__dirname, 'fonts', 'NotoSerif-Bold.ttf'), 'Series Punctuation');
    }
    if (!napi.GlobalFonts.registerFromPath(path.join(__dirname, 'fonts', 'NotoSerifMyanmar-Bold.ttf'), 'Noto Serif Myanmar Bold')) {
      throw Error('Missing Noto Serif Myanmar Bold font');
    }
  }
  const lockMod = await loadBurmeseLockModule();

  const meta = probeVideo(args.video);
  const W = meta.width;
  const H = meta.height;
  const fps = meta.fps;
  const totalFrames = Math.max(1, Math.round(meta.duration * fps));
  const outputDuration = totalFrames / fps;
  const designW = 1080;
  const designH = item.kind === 'overlay' ? 1920 : (Math.round(1080 * (H / W)) || 1920);
  const needScale = W !== designW || H !== designH;

  const canvasFull = napi.createCanvas(W, H);
  let canvas = canvasFull;
  let ctx = canvas.getContext('2d');
  let renderer = new globalThis.ReelsCanvasRenderer(canvas);

  let vStyle = null;
  let segments = [];
  let drawSegments = [];
  let segStyleCache = [];
  let cuePlanByIdx = [];
  let defaultCuePlan = null;
  const planByCode = new Map();
  let renderCuesReport = null;
  let renderCuesPath = '';
  let scaledCuesCount = 0;
  let visualTofuCount = 0;
  let isWholePageStyle = false;
  let taskOverlays = [];
  let middleOvs = [];
  let regularOvs = [];
  let bandY = 0;
  let bandH = H;

  const isAdventEngine = String(item.style?.engine || '').trim() === 'advent-1';
  let adventReady = false;
  let adventAdj = {};
  let adventCues = [];
  const adventLang = normalizeLangCode(args.lang || 'my') || 'my';

  if (isAdventEngine) {
    adventReady = await ensureAdventEngineLoaded(napi, args.baseUrl, args.offline, args);
    adventAdj = buildAdventAdjustments(item, args);
    await globalThis.Advent.prepare(item.style, adventLang, adventAdj);
    let rawCues = [];
    if (args.srt && fs.existsSync(args.srt)) {
      const srtRaw = fs.readFileSync(args.srt, 'utf8');
      rawCues = args.resegment ? parseSrtToRawCuesLegacy(srtRaw) : lockMod.parseLockedSrt(srtRaw);
    } else {
      const sample = String(item.style?.sample_text_my || 'ဘုရားသခင် သင့်ကို ကောင်းချီးပေးပါစေ');
      rawCues = [
        { index: 1, start: 0.15, end: Math.min(2.6, outputDuration * 0.45), text: sample, _timeUnit: 'sec' },
        { index: 2, start: Math.min(2.75, outputDuration * 0.48), end: Math.max(0.5, outputDuration - 0.2), text: 'ငြိမ်သက်ခြင်း ရှိပါစေ၊ အာမင်။', _timeUnit: 'sec' },
      ];
    }
    adventCues = buildAdventInputCues(rawCues, item.style, (txt) => lockMod.sanitizeDisplayText(txt));
    segments = adventCues;
    if (item.kind !== 'overlay' && !args.resegment) {
      const lockSegs = lockMod.buildLockedSegments(rawCues);
      lockMod.verifyRenderedSegments(rawCues, lockSegs);
      renderCuesReport = lockSegs.map((seg) => ({
        index: seg.index,
        start: seg.start,
        end: seg.end,
        text: seg.text,
        display_text: typeof seg.display_text === 'string' ? seg.display_text : lockMod.sanitizeDisplayText(seg.text),
        fontsize: Number(item.style?.typography?.fontsize_1080p || 64),
        base_fontsize: Number(item.style?.typography?.fontsize_1080p || 64),
        scaled: false,
        scale_ratio: 1,
        measured_width: 0,
        avail_width: 900,
        warning: null,
      }));
      vStyle = {
        pos_y: Number.isFinite(Number(adventAdj.pos_y)) ? Number(adventAdj.pos_y) : (Number(item.style?.layout?.pos_y_norm) || 0.75),
        font_family: adventAdj.font || item.style?.typography?.font_family || 'Noto Sans Myanmar UI ExtraBold',
        fontsize: Number(item.style?.typography?.fontsize_1080p || 64),
        use_box: Boolean(adventAdj.box ?? false),
        bg_enabled: Boolean(adventAdj.box ?? false),
        dynamic_box: false,
      };
    }
  } else if (item.kind === 'overlay') {
    if (item.adjustments?.hasChanges && !item.style?._adjApplied) {
      item.style = applyAdjustmentsToOverlayStyle(item.style, item.adjustments);
    }
    const rawLayers = Array.isArray(item.style?.layers) ? item.style.layers : [];
    taskOverlays = rawLayers.map((ov) => structuredClone(ov));
    if (args.srt && fs.existsSync(args.srt)) {
      const srtRaw = fs.readFileSync(args.srt, 'utf8');
      const cues = args.resegment ? parseSrtToRawCuesLegacy(srtRaw) : lockMod.parseLockedSrt(srtRaw);
      if (cues.length > 0) {
        const joinedBody = cues
          .map((c) => lockMod.sanitizeDisplayText(c.text))
          .filter((ln) => ln.length > 0)
          .join('\n');
        for (const ov of taskOverlays) {
          if (!ov.fixed_text) {
            if (ov.type === 'scroll') ov.content = joinedBody;
            else if (ov.type === 'textcard') ov.body_text = joinedBody;
          }
        }
      }
    }
    // Strip unrenderable emojis from all overlay text fields to prevent Skia tofu boxes
    for (const ov of taskOverlays) {
      if (!ov || typeof ov !== 'object') continue;
      for (const tk of ['content', 'body_text', 'scroll_title', 'title_text', 'footer_text']) {
        if (typeof ov[tk] === 'string' && ov[tk].length > 0) {
          ov[tk] = lockMod.sanitizeDisplayText(ov[tk]);
        }
      }
    }
    if (globalThis.ReelsScrollTiming?.renderingOverlay) {
      taskOverlays = taskOverlays.map((ov) =>
        globalThis.ReelsScrollTiming.renderingOverlay(ov, null, { bodyDuration: outputDuration })
      );
    }
    if (globalThis.ReelsOverlay?.prepareScrollWritingCursorImage) {
      for (const ov of taskOverlays) {
        if (ov && !ov.disabled && ov.type === 'scroll') {
          await globalThis.ReelsOverlay.prepareScrollWritingCursorImage(ov);
        }
      }
    }
    const sorted = taskOverlays
      .filter((ov) => ov && !ov.disabled)
      .slice()
      .sort((a, b) => (Number(a.z_index) || 0) - (Number(b.z_index) || 0));
    middleOvs = sorted.filter((ov) => ov.type === 'decor');
    regularOvs = sorted.filter((ov) => ov.type !== 'decor');
  } else {
    const effStyle = buildEffectiveSubtitleStyle(item);
    vStyle = typeof globalThis.getWritingVisualStyle === 'function'
      ? globalThis.getWritingVisualStyle(effStyle)
      : effStyle;
    await renderer.prepareWritingCursorImage(vStyle);

    if (!args.resegment) {
      let rawCues = [];
      if (args.srt && fs.existsSync(args.srt)) {
        rawCues = lockMod.parseLockedSrt(fs.readFileSync(args.srt, 'utf8'));
      } else {
        const sample = normalizeVnText(item.style?.sample_text_vi || 'Đức Chúa Giê-su luôn nâng đỡ bạn');
        rawCues = [
          { index: 1, start: 0.15, end: Math.min(2.6, outputDuration * 0.45), text: 'Hãy giữ tâm bình an', _timeUnit: 'sec' },
          { index: 2, start: Math.min(2.75, outputDuration * 0.48), end: Math.max(0.5, outputDuration - 0.2), text: sample, _timeUnit: 'sec' },
        ];
      }
      const hasExplicitDy = Boolean(item.adjustments?.dy || (args.dy !== '' && args.dy !== undefined));
      vStyle = lockMod.neutralizeStyleForLockedCues(vStyle, {
        wordSpacing: args.ws !== '' ? Number(args.ws) : undefined,
        hasExplicitDy,
      });
      isWholePageStyle = Boolean(
        vStyle.scrolling_mode ||
        vStyle.fullpage_typewriter ||
        vStyle.anim_in_type === 'rolling_rainbow_karaoke' ||
        vStyle.anim_in_type === 'rolling_quill_karaoke'
      );
      segments = lockMod.buildLockedSegments(rawCues);
      lockMod.verifyRenderedSegments(rawCues, segments);

      renderCuesReport = [];
      for (const [sc, scItem] of resolvedByCode.entries()) {
        if (scItem && scItem.kind !== 'overlay' && scItem.kind !== 'combo_pack') {
          const built = buildCueStyleVisual(scItem, lockMod, args);
          planByCode.set(sc, { code: sc, item: scItem, ...built });
        }
      }
      defaultCuePlan = planByCode.get(defaultMemberCode) || {
        code: defaultMemberCode,
        item,
        effStyle: buildEffectiveSubtitleStyle(item),
        vStyle,
        apEngine,
      };
      for (let idx = 0; idx < segments.length; idx++) {
        const seg = segments[idx];
        const rawSegStyleCode = cueStyleMap.byIndex.get(String(seg.index)) || cueStyleMap.byPos[idx] || '';
        const segStyleCode = (rawSegStyleCode && (!comboPack || rawSegStyleCode !== String(comboPack.id || '').toUpperCase()))
          ? rawSegStyleCode
          : defaultMemberCode;
        const cuePlan = planByCode.get(segStyleCode) || defaultCuePlan;
        cuePlanByIdx[idx] = cuePlan;
        const cueVStyle = cuePlan.vStyle;

        const disp = typeof seg.display_text === 'string'
          ? seg.display_text
          : lockMod.sanitizeDisplayText(seg.text);
        if (/[\uFFFD\u25CC]|\[\?\]/.test(disp)) {
          visualTofuCount++;
        }
        const dispTokens = disp.match(/\S+/g) || [];
        const segStart = Number(seg.start) || 0;
        const segEnd = Number(seg.end) || 0;
        const segDur = Math.max(0, segEnd - segStart);
        const dispWords = dispTokens.map((tok, wi) => ({
          word: tok,
          start: segStart + (segDur * wi) / dispTokens.length,
          end: segStart + (segDur * (wi + 1)) / dispTokens.length,
        }));
        drawSegments[idx] = {
          ...seg,
          text: disp,
          lines: [disp],
          words: dispWords,
        };

        const fit = lockMod.fitFontSizeForCue(ctx, cueVStyle, disp, designW);
        if (fit.warning) {
          process.stderr.write(`[vn_sub_render] WARNING (cue #${seg.index}): ${fit.warning}\n`);
        }
        if (fit.scaled) {
          scaledCuesCount++;
          const cueStyle = { ...cueVStyle, fontsize: fit.fontSize };
          const sr = fit.scaleRatio;
          if (cueStyle.border_width != null) cueStyle.border_width = Number(cueStyle.border_width) * sr;
          if (cueStyle.stroke_width != null) cueStyle.stroke_width = Number(cueStyle.stroke_width) * sr;
          if (cueStyle.box_padding_x != null) cueStyle.box_padding_x = Number(cueStyle.box_padding_x) * sr;
          if (cueStyle.box_padding_y != null) cueStyle.box_padding_y = Number(cueStyle.box_padding_y) * sr;
          if (cueStyle.box_radius != null) cueStyle.box_radius = Number(cueStyle.box_radius) * sr;
          segStyleCache[idx] = cueStyle;
        } else {
          segStyleCache[idx] = cueVStyle;
        }
        renderCuesReport.push({
          index: seg.index,
          start: seg.start,
          end: seg.end,
          text: seg.text,
          display_text: disp,
          s_code: cuePlan.code,
          fontsize: fit.fontSize,
          base_fontsize: fit.baseFontSize,
          scaled: fit.scaled,
          scale_ratio: Math.round(fit.scaleRatio * 10000) / 10000,
          measured_width: Math.round(fit.measuredWidth * 100) / 100,
          avail_width: Math.round(fit.availWidth * 100) / 100,
          warning: fit.warning,
        });
      }

      const fullScript = drawSegments.map((c) => c.text).join(' ');
      renderer.setContextSegments(drawSegments, fullScript);
    } else {
      isWholePageStyle = Boolean(
        vStyle.scrolling_mode ||
        vStyle.fullpage_typewriter ||
        vStyle.anim_in_type === 'rolling_rainbow_karaoke' ||
        vStyle.anim_in_type === 'rolling_quill_karaoke'
      );
      let rawCues = [];
      if (args.srt && fs.existsSync(args.srt)) {
        rawCues = parseSrtToRawCuesLegacy(fs.readFileSync(args.srt, 'utf8'));
      } else {
        const sample = normalizeVnText(item.style?.sample_text_vi || 'Đức Chúa Giê-su luôn nâng đỡ bạn');
        rawCues = [
          { start: 0.15, end: Math.min(2.6, outputDuration * 0.45), text: 'Hãy giữ tâm bình an', _timeUnit: 'sec' },
          { start: Math.min(2.75, outputDuration * 0.48), end: Math.max(0.5, outputDuration - 0.2), text: sample, _timeUnit: 'sec' },
        ];
      }
      const HYPHEN_LOCK = '\uE01F';
      const protectedCues = rawCues.map((c) => ({
        ...c,
        text: String(c.text || '').replace(/(?<=\p{L})-(?=\p{L})/gu, HYPHEN_LOCK),
      }));
      const withWords = globalThis.ReelsSubtitleProcessor.srtToSegmentsWithWords(protectedCues);
      segments = globalThis.ReelsSubtitleProcessor.smartSegmentation(withWords, vStyle, designW, outputDuration);
      const restoreHyphen = (str) => (typeof str === 'string' ? str.replaceAll(HYPHEN_LOCK, '-') : str);
      for (const seg of segments) {
        if (seg.text) seg.text = restoreHyphen(seg.text);
        if (Array.isArray(seg.lines)) seg.lines = seg.lines.map(restoreHyphen);
        if (Array.isArray(seg.words)) {
          for (const w of seg.words) {
            if (w.word) w.word = restoreHyphen(w.word);
            if (w.text) w.text = restoreHyphen(w.text);
          }
        }
      }
      const fullScript = rawCues.map((c) => c.text).join(' ');
      renderer.setContextSegments(segments, fullScript);
    }
  }

  const seriesCuesByCanon = new Map();
  if (anyGold && !args.resegment && args.srt && fs.existsSync(args.srt)) {
    const rawSrtText = fs.readFileSync(args.srt, 'utf8');
    const seenCanons = new Set();
    for (const p of cuePlanByIdx) {
      if (p?.apEngine?.kind === 'series' && !seenCanons.has(p.apEngine.canon)) {
        seenCanons.add(p.apEngine.canon);
        const sList = seriesReadCues(rawSrtText, p.apEngine.canon);
        if (sList.length !== segments.length) throw Error('SRT cue count changed');
        seriesCuesByCanon.set(p.apEngine.canon, sList);
      }
    }
    if (apEngine?.kind === 'series' && !seenCanons.has(apEngine.canon)) {
      const sList = seriesReadCues(rawSrtText, apEngine.canon);
      if (sList.length !== segments.length) throw Error('SRT cue count changed');
      seriesCuesByCanon.set(apEngine.canon, sList);
    }
  } else if (useGold && apEngine.kind === 'series') {
    throw Error('Provide SRT without --resegment');
  }
  if (useGold) {
    vStyle.anim_in_type = 'kinetic_glow_stack';
  }
  const distinctCueStyles = [...new Set(cuePlanByIdx.map((p) => p?.code).filter(Boolean))];
  const hasMultiStyle = distinctCueStyles.length > 1 || anyGold || Boolean(comboPack);
  let renderEngineMode = 'subtitle';
  try {
    renderEngineMode = validateRenderCapabilitiesOrThrow({
      item,
      vStyle,
      taskOverlays,
      useGold,
      kernelCaps,
      adventReady,
    });
  } catch (capErr) {
    if (item.kind === 'overlay') throw capErr;
    styleFallbackUsed = true;
    styleFallbackReason = String(capErr?.message || capErr);
    process.stderr.write(
      `[vn_sub_render] WARNING: capability fallback triggered for ${item?.id} (${styleFallbackReason}); downgrading to safe subtitle style\n`
    );
    if (vStyle && typeof vStyle === 'object') {
      vStyle.ae_engine_ref = '';
      vStyle.anim_in_type = 'fade';
      vStyle.ph_halo_mask_enabled = false;
      vStyle.box_brush_style = 'rect';
    }
    for (let si = 0; si < segStyleCache.length; si++) {
      if (segStyleCache[si] && typeof segStyleCache[si] === 'object') {
        segStyleCache[si] = {
          ...segStyleCache[si],
          ae_engine_ref: '',
          anim_in_type: 'fade',
          ph_halo_mask_enabled: false,
          box_brush_style: 'rect',
        };
      }
    }
    renderEngineMode = 'subtitle_safe_fallback';
  }

  const hasPersistentBgEffects = Boolean(
    vStyle && (
      (!args.greenClean && vStyle.global_mask_enabled && Number(vStyle.global_mask_opacity ?? 0.5) > 0.005) ||
      vStyle.ambient_lighting_enabled ||
      vStyle.ambient_glow_enabled ||
      vStyle.scrolling_mode ||
      vStyle.fullpage_typewriter ||
      vStyle.anim_in_type === 'rolling_rainbow_karaoke' ||
      vStyle.anim_in_type === 'rolling_quill_karaoke' ||
      vStyle.anim_in_type === 'kinetic_glow_stack' ||
      anyGold
    )
  );

  // Active Y-Band ROI Cropping: cut RGBA pipe & getImageData bytes by >55% when no full-canvas effects are active
  const canRoiCrop = !isAdventEngine && item.kind !== 'overlay'
    && !hasMultiStyle
    && !hasPersistentBgEffects
    && vStyle?.anim_in_type !== 'scatter_pop'
    && vStyle?.anim_in_type !== 'word_random_position'
    && !vStyle?.advanced_textbox_enabled;
  if (canRoiCrop) {
    const posYRaw = (typeof vStyle.pos_y === 'number' && vStyle.pos_y <= 1)
      ? vStyle.pos_y
      : ((Number(vStyle.pos_y) || designH * 0.85) / designH);
    const isVerticalStack = vStyle.anim_in_type === 'three_word_focus_stack';
    const isSingleLineLocked = !args.resegment && !isWholePageStyle && !isVerticalStack;
    const estFsPx = (Number(vStyle.fontsize) || 84) * (H / designH);
    if (isSingleLineLocked) {
      const needsTallBand = Boolean(
        vStyle.use_box ||
        vStyle.bg_enabled ||
        vStyle.dynamic_box ||
        vStyle.highlight_scale_enabled ||
        (vStyle.anim_in_type && vStyle.anim_in_type !== 'none' && vStyle.anim_in_type !== 'fade')
      );
      const haloGuardH = vStyle.ph_halo_mask_enabled ? Math.round((Number(vStyle.ph_halo_mask_radius) || 260) * 2.5 + 180) : 0;
      const minSafeH = Math.max(
        haloGuardH,
        needsTallBand ? Math.round(estFsPx * 3.4 + 200) : Math.round(estFsPx * 2.4 + 100)
      );
      bandH = Math.min(H, Math.max(Math.round(H * 0.14), minSafeH));
    } else {
      const estLines = Math.max(isVerticalStack ? 3 : 2, Number(vStyle.wrap_lines) || 2);
      const haloGuardH = vStyle.ph_halo_mask_enabled ? Math.round((Number(vStyle.ph_halo_mask_radius) || 260) * 2.5 + 180) : 0;
      const minSafeH = Math.max(haloGuardH, Math.round(estFsPx * 1.45 * estLines + 260));
      bandH = Math.min(H, Math.max(Math.round(H * 0.44), minSafeH));
    }
    if (bandH < H && bandH % 2 !== 0) bandH = Math.min(H, bandH + 1);
    bandY = Math.max(0, Math.min(H - bandH, Math.round(H * posYRaw - bandH / 2)));
    if (bandY % 2 !== 0 && bandY > 0) bandY -= 1;
    if (bandH < H) {
      canvas = napi.createCanvas(W, bandH);
      ctx = canvas.getContext('2d');
      renderer.ctx = ctx;
      renderer.canvas = canvas;
    }
  }

  if (item.kind !== 'overlay' && !args.resegment && renderCuesReport) {
    const hasExplicitDyOut = Boolean(item.adjustments?.dy || (args.dy !== '' && args.dy !== undefined));
    const reportedCode = comboPack ? comboPack.id : (item.preset_code || item.id);
    const reportedBaseCode = comboPack ? comboPack.id : item.id;
    const reportedPosY = Number(
      comboPack?.layout_policy?.pos_y_norm != null
        ? comboPack.layout_policy.pos_y_norm
        : vStyle.pos_y
    );
    renderCuesPath = path.join(path.dirname(path.resolve(args.out)), 'render_cues.json');
    fs.writeFileSync(
      renderCuesPath,
      JSON.stringify(
        {
          code: reportedCode,
          base_code: reportedBaseCode,
          ...(styleFallbackUsed ? {
            requested_code: requestedCodeOriginal,
            fallback_used: true,
            fallback_reason: styleFallbackReason,
          } : {}),
          ...(comboPack ? {
            combo_pack_id: comboPack.id,
            combo_default_s_code: comboPack.default_member_id || '',
            combo_member_styles: distinctCueStyles,
          } : {}),
          mode: 'locked',
          count: renderCuesReport.length,
          scaled_count: scaledCuesCount,
          pos_y: reportedPosY,
          use_box: Boolean(vStyle.use_box || vStyle.bg_enabled),
          style_has_box: Boolean(vStyle.use_box || vStyle.bg_enabled || vStyle.dynamic_box),
          has_explicit_dy: hasExplicitDyOut,
          font_family: vStyle.font_family || '',
          fontsize: Number(vStyle.fontsize || 0),
          video_width: W,
          video_height: H,
          band_y: bandY,
          band_h: bandH,
          visual_tofu_count: visualTofuCount,
          cues: renderCuesReport,
        },
        null,
        2
      ),
      'utf8'
    );
  }

  const ffArgs = [
    '-y',
    '-hide_banner',
    '-loglevel', 'error',
    '-i', args.video,
    '-f', 'rawvideo',
    '-pix_fmt', 'rgba',
    '-s', `${W}x${bandH}`,
    '-r', String(fps),
    '-i', 'pipe:0',
    '-filter_complex', `[0:v][1:v]overlay=0:${bandY}:format=auto:shortest=1`,
    ...vcodecArgs,
    '-c:a', 'copy',
    args.out,
  ];

  const ffProc = spawn('ffmpeg', ffArgs, { stdio: ['pipe', 'ignore', 'pipe'] });
  let ffStderr = '';
  ffProc.stderr.on('data', (chunk) => { ffStderr += chunk.toString(); });
  let ffInputErr = null;
  ffProc.stdin.on('error', (err) => { ffInputErr = err; });

  const emptyFrameBuf = Buffer.alloc(W * bandH * 4, 0);
  const tRender0 = performance.now();
  let segCursor = 0;
  let emptyFramesFast = 0;
  let reusedFramesFast = 0;
  let expectedActiveDraws = 0;
  let nonEmptyDrawnFrames = 0;
  let prevStateKey = null;
  let prevFrameBuf = null;
  let prevFrameNonEmpty = false;

  const animInType = vStyle?.anim_in_type || 'none';
  const animOutType = vStyle?.anim_out_type || 'none';
  const isTimeVaryingAnim = Boolean(
    vStyle && (
      vStyle.box_wipe_enabled ||
      animInType === 'box_wipe' ||
      animInType === 'typewriter' ||
      animInType === 'zoom_typewriter' ||
      vStyle.fullpage_typewriter ||
      vStyle.scrolling_mode ||
      animInType === 'wave' ||
      animInType === 'pendulum' ||
      animInType === 'floating' ||
      animInType === 'holy_glow' ||
      animInType === 'blur_sharp' ||
      animInType === 'kinetic_glow_stack' ||
      animInType === 'rolling_rainbow_karaoke' ||
      animInType === 'rolling_quill_karaoke' ||
      animInType === 'three_word_focus_stack' ||
      animInType === 'word_pop_random' ||
      animInType === 'word_pop_random_pulse' ||
      animInType === 'letter_jump' ||
      animInType === 'char_bounce' ||
      animInType === 'scatter_pop' ||
      animInType === 'word_random_position' ||
      animInType === 'feather_wipe' ||
      animInType === 'speech_feather_wipe' ||
      animInType === 'underline_sweep' ||
      animInType === 'flash_highlight' ||
      animInType === 'metronome' ||
      (vStyle.mixed_layout && vStyle.mixed_layout !== 'none') ||
      vStyle.stroke_expand_enabled ||
      vStyle.box_transition_enabled ||
      vStyle.spectrum_enabled ||
      (globalThis.ReelsAnimEngine?.isCharAnimType && globalThis.ReelsAnimEngine.isCharAnimType(animInType)) ||
      (globalThis.ReelsAeTypography?.isTimeVaryingAeStyle && globalThis.ReelsAeTypography.isTimeVaryingAeStyle(vStyle))
    )
  );
  const steadyInDur = (animInType !== 'none') ? (Number(vStyle?.anim_in_duration) || 0.32) : 0;
  const steadyOutDur = (animOutType !== 'none') ? (Number(vStyle?.anim_out_duration) || 0.25) : 0;

  for (let frameIdx = 0; frameIdx < totalFrames; frameIdx++) {
    if (ffInputErr) break;
    const t = frameIdx / fps;
    let frameStateKey = null;

    let frameExpectedActive = false;
    if (isAdventEngine) {
      const activeWin = adventCues.length > 0 && t >= (adventCues[0].start - 0.14) && t <= (adventCues[adventCues.length - 1].end + 0.14);
      frameExpectedActive = activeWin;
      if (!activeWin) {
        emptyFramesFast++;
        prevStateKey = null;
        prevFrameBuf = null;
        if (!ffProc.stdin.write(emptyFrameBuf)) {
          await once(ffProc.stdin, 'drain');
        }
        continue;
      }
      ctx.clearRect(0, 0, W, bandH);
      ctx.save();
      if (needScale) ctx.scale(W / designW, H / designH);
      globalThis.Advent.draw(canvas, item.style, t, adventLang, adventAdj, adventCues);
      ctx.restore();
    } else if (item.kind !== 'overlay') {
      while (segCursor < segments.length - 1 && (segments[segCursor].end || 0) < t) {
        segCursor++;
      }
      let activeSeg = null;
      let activeSegIdx = -1;
      const cand = segments[segCursor];
      if (cand && t >= (cand.start || 0) && t <= (cand.end || 0)) {
        activeSeg = cand;
        activeSegIdx = segCursor;
      } else {
        activeSegIdx = segments.findIndex((seg) => t >= (seg.start || 0) && t <= (seg.end || 0));
        activeSeg = activeSegIdx >= 0 ? segments[activeSegIdx] : null;
      }

      if (!activeSeg && (vStyle.scrolling_mode || vStyle.fullpage_typewriter || vStyle.anim_in_type === 'rolling_rainbow_karaoke' || vStyle.anim_in_type === 'rolling_quill_karaoke') && segments.length > 0) {
        let bestIdx = 0;
        for (let si = 0; si < segments.length; si++) {
          if ((segments[si].start || 0) <= t) bestIdx = si;
        }
        activeSegIdx = bestIdx;
        activeSeg = segments[bestIdx];
      }

      const activePlan = (activeSegIdx >= 0 && cuePlanByIdx[activeSegIdx])
        ? cuePlanByIdx[activeSegIdx]
        : (defaultCuePlan || { code: item.id, item, effStyle: buildEffectiveSubtitleStyle(item), vStyle, apEngine });
      const activeCueVStyle = activePlan.vStyle || vStyle;
      const activeCueAnim = isCueTimeVaryingAnim(activeCueVStyle);
      const activeUseGold = Boolean(activePlan.apEngine);

      // Zero-cost fast path on empty gap frames!
      if (!activeSeg && !hasPersistentBgEffects) {
        emptyFramesFast++;
        prevStateKey = null;
        prevFrameBuf = null;
        if (!ffProc.stdin.write(emptyFrameBuf)) {
          await once(ffProc.stdin, 'drain');
        }
        continue;
      }

      // Exact Static-State Frame Buffer Reuse during steady-state window
      if (activeSeg && !activeUseGold && !activeCueAnim.isVarying) {
        const segStart = Number(activeSeg.start) || 0;
        const segEnd = Number(activeSeg.end) || 0;
        const inSteady = (activeCueAnim.steadyInDur <= 0 || t >= segStart + activeCueAnim.steadyInDur + 0.05)
          && (activeCueAnim.steadyOutDur <= 0 || t <= segEnd - activeCueAnim.steadyOutDur - 0.05);
        if (inSteady) {
          const hasPerWordState = Boolean(
            activeCueVStyle.karaoke_highlight ||
            activeCueVStyle.highlight_enabled ||
            activeCueVStyle.highlight_scale_enabled ||
            activeCueVStyle.dynamic_box ||
            activeCueVStyle.hide_until_spoken ||
            activeCueVStyle.only_show_active_word
          );
          if (!hasPerWordState) {
            frameStateKey = `${activeSegIdx}|${activePlan.code}|steady`;
            if (frameStateKey === prevStateKey && prevFrameBuf) {
              reusedFramesFast++;
              expectedActiveDraws++;
              if (prevFrameNonEmpty) nonEmptyDrawnFrames++;
              if (!ffProc.stdin.write(prevFrameBuf)) {
                await once(ffProc.stdin, 'drain');
              }
              continue;
            }
          } else {
            const wordsInfo = activeSeg.words || [];
            const segWords = wordsInfo.length > 0
              ? wordsInfo
              : String(activeSeg.edited_text || activeSeg.text || '').split(/\s+/).filter(Boolean);
            const totalW = Math.max(1, segWords.length);
            const segDur = Math.max(0.001, segEnd - segStart);
            let activeSpokenIdx = -1;
            let spokenCount = 0;
            for (let wi = 0; wi < totalW; wi++) {
              const wInfo = wi < wordsInfo.length ? wordsInfo[wi] : null;
              const ws = (wInfo && Number.isFinite(Number(wInfo.start))) ? Number(wInfo.start) : (segStart + segDur * (wi / totalW));
              const we = (wInfo && Number.isFinite(Number(wInfo.end))) ? Number(wInfo.end) : (segStart + segDur * ((wi + 1) / totalW));
              if (t >= ws - 1e-6) spokenCount++;
              if (activeSpokenIdx < 0 && t >= ws && (wi === totalW - 1 ? t <= we : t < we)) {
                activeSpokenIdx = wi;
              }
            }
            if (activeSpokenIdx < 0) {
              for (let wi = totalW - 1; wi >= 0; wi--) {
                const wInfo = wi < wordsInfo.length ? wordsInfo[wi] : null;
                const ws = (wInfo && Number.isFinite(Number(wInfo.start))) ? Number(wInfo.start) : (segStart + segDur * (wi / totalW));
                if (t >= ws - 1e-6) { activeSpokenIdx = wi; break; }
              }
              if (activeSpokenIdx < 0) activeSpokenIdx = 0;
            }
            let dynBoxSettled = true;
            if (activeCueVStyle.dyn_box_anim && activeSpokenIdx >= 0) {
              const wInfo = activeSpokenIdx < wordsInfo.length ? wordsInfo[activeSpokenIdx] : null;
              const activeWs = (wInfo && Number.isFinite(Number(wInfo.start))) ? Number(wInfo.start) : (segStart + segDur * (activeSpokenIdx / totalW));
              const dbDur = Number(activeCueVStyle.dyn_box_anim_duration) || 0.15;
              if (t < activeWs + dbDur + 0.03) dynBoxSettled = false;
            }
            if (dynBoxSettled) {
              frameStateKey = `${activeSegIdx}|${activePlan.code}|${activeSpokenIdx}|${spokenCount}`;
              if (frameStateKey === prevStateKey && prevFrameBuf) {
                reusedFramesFast++;
                expectedActiveDraws++;
                if (prevFrameNonEmpty) nonEmptyDrawnFrames++;
                if (!ffProc.stdin.write(prevFrameBuf)) {
                  await once(ffProc.stdin, 'drain');
                }
                continue;
              }
            }
          }
        }
      }

      ctx.clearRect(0, 0, W, bandH);
      ctx.save();
      if (bandY !== 0) ctx.translate(0, -bandY);
      if (needScale) ctx.scale(W / designW, H / designH);

      if (!args.greenClean && activeCueVStyle.global_mask_enabled && Number(activeCueVStyle.global_mask_opacity ?? 0.5) > 0) {
        ctx.save();
        ctx.globalAlpha = Math.max(0, Math.min(1, Number(activeCueVStyle.global_mask_opacity ?? 0.5)));
        ctx.fillStyle = activeCueVStyle.global_mask_color || '#000000';
        ctx.fillRect(0, 0, designW, designH);
        ctx.restore();
      }

      if (activeUseGold) {
        if (activeSeg) frameExpectedActive = true;
        const goldOpts = { greenClean: Boolean(args.greenClean) };
        try {
          if (activePlan.apEngine.kind === 'series') {
            const canonList = seriesCuesByCanon.get(activePlan.apEngine.canon) || [];
            seriesDrawStyle(ctx, activePlan.effStyle, activePlan.apEngine.canon, canonList, activeSegIdx, t, designW, designH, goldOpts);
          } else if (activePlan.apEngine.kind === 'layers') {
            const prevSeg = (activeSegIdx > 0 && cuePlanByIdx[activeSegIdx - 1]?.code === activePlan.code)
              ? segments[activeSegIdx - 1]
              : null;
            const nextSeg = (activeSegIdx >= 0 && activeSegIdx + 1 < segments.length && cuePlanByIdx[activeSegIdx + 1]?.code === activePlan.code)
              ? segments[activeSegIdx + 1]
              : null;
            goldLayersFrame(ctx, activePlan.effStyle, activeSeg, t, designW, designH, napi.createCanvas, prevSeg, nextSeg, goldOpts);
          } else {
            goldRoundFrame(ctx, activePlan.effStyle, activeSeg, t, designW, designH, napi.createCanvas, goldOpts);
          }
        } catch (goldErr) {
          if (activeSeg) {
            const safeStyle = { ...activeCueVStyle, ae_engine_ref: '', anim_in_type: 'none', box_brush_style: 'rect' };
            renderer.renderSubtitle(safeStyle, activeSeg, t, designW, designH, false, false);
          }
        }
      } else {
        renderer.renderAmbientLightingBase?.(activeCueVStyle, designW, designH);
        const hasKinetic = activeCueVStyle.anim_in_type === 'kinetic_glow_stack'
          && typeof renderer.renderKineticGlowBackdrop === 'function';
        if (hasKinetic) {
          renderer.renderKineticGlowBackdrop(activeCueVStyle, designW, designH);
        }
        if (activeSeg) {
          frameExpectedActive = true;
          const activeStyle = (!args.resegment && activeSegIdx >= 0 && segStyleCache[activeSegIdx])
            ? segStyleCache[activeSegIdx]
            : activeCueVStyle;
          const renderSeg = (!args.resegment && activeSegIdx >= 0 && drawSegments[activeSegIdx])
            ? drawSegments[activeSegIdx]
            : activeSeg;
          try {
            renderer.renderSubtitle(activeStyle, renderSeg, t, designW, designH, false, hasKinetic);
          } catch (subDrawErr) {
            if (!styleFallbackUsed) {
              styleFallbackUsed = true;
              styleFallbackReason = String(subDrawErr?.message || subDrawErr);
              process.stderr.write(
                `[vn_sub_render] WARNING: frame draw error on ${item?.id} (${styleFallbackReason}); rendering cue with safe fallback style\n`
              );
            }
            const safeStyle = {
              ...activeStyle,
              ae_engine_ref: '',
              anim_in_type: 'none',
              box_brush_style: 'rect',
              ph_halo_mask_enabled: false,
            };
            renderer.renderSubtitle(safeStyle, renderSeg, t, designW, designH, false, false);
          }
        }
      }
      ctx.restore();
    } else {
      const activeOvs = [];
      const activeKeys = [];
      for (let gi = 0; gi < 2; gi++) {
        const group = gi === 0 ? middleOvs : regularOvs;
        for (let oi = 0; oi < group.length; oi++) {
          const ov = group[oi];
          const ovStart = parseFloat(ov.start || 0);
          const ovEnd = parseFloat(ov.end || 9999);
          if (t >= ovStart && (ov.type === 'scroll' || t <= ovEnd)) {
            activeOvs.push(ov);
            activeKeys.push(`${gi}:${oi}:${ov.id || ov.type || ''}`);
          }
        }
      }
      if (activeOvs.length === 0) {
        emptyFramesFast++;
        prevStateKey = null;
        prevFrameBuf = null;
        if (!ffProc.stdin.write(emptyFrameBuf)) {
          await once(ffProc.stdin, 'drain');
        }
        continue;
      }
      if (activeOvs.every((ov) => isOverlayLayerStaticAt(ov, t))) {
        frameStateKey = `ov|${activeKeys.join(',')}`;
        if (frameStateKey === prevStateKey && prevFrameBuf) {
          reusedFramesFast++;
          expectedActiveDraws++;
          if (prevFrameNonEmpty) nonEmptyDrawnFrames++;
          if (!ffProc.stdin.write(prevFrameBuf)) {
            await once(ffProc.stdin, 'drain');
          }
          continue;
        }
      }

      ctx.clearRect(0, 0, W, bandH);
      ctx.save();
      if (needScale) ctx.scale(W / designW, H / designH);

      if (activeOvs.length > 0) frameExpectedActive = true;
      for (const ov of activeOvs) {
        ov._allOverlays = taskOverlays;
        ov._selected = false;
        ov._exporting = true;
        ov._exportDuration = outputDuration;
        globalThis.ReelsOverlay.drawOverlay(ctx, ov, t, designW, designH);
      }
      ctx.restore();
    }

    const imgData = ctx.getImageData(0, 0, W, bandH);
    const frameBuf = Buffer.from(imgData.data.buffer, imgData.data.byteOffset, imgData.data.byteLength);
    let curNonEmpty = false;
    if (frameExpectedActive) {
      expectedActiveDraws++;
      curNonEmpty = frameBufferHasVisiblePixels(frameBuf);
      if (curNonEmpty) nonEmptyDrawnFrames++;
    }
    if (frameStateKey) {
      prevStateKey = frameStateKey;
      prevFrameBuf = frameBuf;
      prevFrameNonEmpty = curNonEmpty;
    } else {
      prevStateKey = null;
      prevFrameBuf = null;
      prevFrameNonEmpty = false;
    }
    if (!ffProc.stdin.write(frameBuf)) {
      await once(ffProc.stdin, 'drain');
    }
  }

  ffProc.stdin.end();
  const [exitCode] = await once(ffProc, 'close');
  if (exitCode !== 0) {
    throw new Error(`FFmpeg exited with code ${exitCode}:\n${ffStderr}`);
  }
  if (renderCuesPath && styleFallbackUsed && fs.existsSync(renderCuesPath)) {
    try {
      const prevRc = JSON.parse(fs.readFileSync(renderCuesPath, 'utf8'));
      if (!prevRc.fallback_used) {
        prevRc.requested_code = requestedCodeOriginal;
        prevRc.fallback_used = true;
        prevRc.fallback_reason = styleFallbackReason;
        fs.writeFileSync(renderCuesPath, JSON.stringify(prevRc, null, 2), 'utf8');
      }
    } catch {}
  }
  if (expectedActiveDraws > 0 && nonEmptyDrawnFrames === 0) {
    try { fs.rmSync(args.out, { force: true }); } catch {}
    throw new Error(`Render safety gate failed for ${item.id}: ${expectedActiveDraws} active cue frames produced 0 visible pixels (silent blank output blocked)`);
  }
  if (!args.offline && fs.existsSync(args.out) && fs.statSync(args.out).size > 0) {
    await reportTrackUse(args.baseUrl, item.base_id || item.id, 'render_complete');
  }

  const renderSec = (performance.now() - tRender0) / 1000;
  const totalSec = (performance.now() - tStart) / 1000;
  const renderFps = Math.round((totalFrames / Math.max(0.01, renderSec)) * 10) / 10;

  console.log(JSON.stringify({
    ok: true,
    mode: isAdventEngine ? 'advent_skia_lossless' : 'videokit_skia_lossless',
    engine: renderEngineMode,
    non_empty_drawn_frames: nonEmptyDrawnFrames,
    style_source: styleSource,
    offline: Boolean(args.offline),
    encoder: useNvenc ? 'h264_nvenc' : 'libx264',
    code: item.id,
    kind: item.kind,
    locked_mode: !args.resegment,
    scaled_cues_count: scaledCuesCount,
    render_cues_json: renderCuesPath || undefined,
    segments_count: segments.length || undefined,
    frames: totalFrames,
    empty_frames_fast: emptyFramesFast,
    reused_frames_fast: reusedFramesFast,
    roi_band: bandH < H ? { y: bandY, h: bandH } : undefined,
    render_fps: renderFps,
    total_sec: Math.round(totalSec * 100) / 100,
    output: path.resolve(args.out),
  }));
}

export {
  normalizeLangCode,
  resolveDefaultBaseUrlForLang,
  isBurmeseStudioContext,
  getHostCacheDirs,
  parseArgs,
  parseFrameRateExpr,
  resolveVideoFps,
  loadLocalStyleItemFallback,
  resolveStyleItem,
  isOverlayLayerStaticAt,
  detectKernelCapabilities,
  validateRenderCapabilitiesOrThrow,
  buildAdventAdjustments,
  buildAdventInputCues,
  ensureAdventEngineLoaded,
  ensureKernelFiles,
};

function isMainModule() {
  if (!process.argv[1]) return false;
  try {
    return fs.realpathSync(process.argv[1]).toLowerCase() === fs.realpathSync(fileURLToPath(import.meta.url)).toLowerCase();
  } catch {
    return path.resolve(process.argv[1]).toLowerCase() === path.resolve(fileURLToPath(import.meta.url)).toLowerCase();
  }
}

if (isMainModule()) {
  main().catch((err) => {
    console.error(JSON.stringify({ ok: false, error: err?.message || String(err), stack: err?.stack }));
    process.exit(1);
  });
}
