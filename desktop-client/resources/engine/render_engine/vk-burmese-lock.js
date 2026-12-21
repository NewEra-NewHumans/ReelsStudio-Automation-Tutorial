/**
 * Burmese Locked-Cue Subtitle Module (`vk-burmese-lock.js`)
 * Shared by Node renderer (`vn_sub_render.mjs`) and Web preview (`vk-kernel-bridge.js`).
 * Pure ESM, zero DOM dependencies. Preserves code-point sequence 100% without NFC/trim.
 */

export const MM_SYLLABLE_RE =
  /(?:[“"'(（\[【]+)?(?:[\u1000-\u102A\u103F\u104C-\u104F]\u103A\u1039)?[\u1000-\u102A\u103F\u1040-\u1049\u104C-\u104F\uAA60-\uAA76\uAA7A](?:\u1039[\u1000-\u102A\u103F])*(?:[\u102B-\u103E\u1056-\u1059\u105E-\u1060\u1062-\u1064\u1067-\u106D\u1071-\u1074\u1082-\u108D\u108F\u109A-\u109D\uAA70\uAA7B-\uAA7D])*(?:(?![\u1000-\u102A\u103F]\u103A\u1039)[\u1000-\u102A\u103F]\u103A[\u1036-\u1038]*)*(?:[\u104A\u104B”"')\]]+)?|\s+|[^\u1000-\u109F\uAA60-\uAA7F\s]+/g;

export const SRT_TAG_RE = /<\/?(?:b|i|u|font(?:\s+[^>]*)?)>/gi;
const TC_LINE_RE = /^\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})/;
const MM_COMBINING_RE = /^[\u102B-\u103E\u1056-\u1059\u105E-\u1060\u1062-\u1064\u1067-\u106D\u1071-\u1074\u1082-\u108D\u108F\u109A-\u109D\uAA70\uAA7B-\uAA7D]$/;
const XMAS_MIGRATION_BOXES = new Set(['xmas_gingerbread_tag', 'xmas_velvet_gold', 'xmas_pine_snow']);
const EMOJI_STRIP_RE = /[\p{Extended_Pictographic}\u2600-\u27BF\uFE00-\uFE0F\u200D\u20E3\uFFFD]+/gu;
const LEADING_EMOJI_RE = /^[ \t]*[\p{Extended_Pictographic}\u2600-\u27BF\uFE00-\uFE0F\u200D\u20E3\uFFFD]/u;

export function parseHexColor(raw) {
  if (typeof raw !== 'string') return null;
  const s = raw.trim();
  if (!s || s.includes(',')) return null;
  let m = s.match(/^#([0-9a-fA-F]{3})$/);
  if (m) {
    const h = m[1];
    return {
      r: parseInt(h[0] + h[0], 16),
      g: parseInt(h[1] + h[1], 16),
      b: parseInt(h[2] + h[2], 16),
    };
  }
  m = s.match(/^#([0-9a-fA-F]{6})(?:[0-9a-fA-F]{2})?$/);
  if (m) {
    const h = m[1];
    return {
      r: parseInt(h.slice(0, 2), 16),
      g: parseInt(h.slice(2, 4), 16),
      b: parseInt(h.slice(4, 6), 16),
    };
  }
  m = s.match(/^rgba?\(\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)(?:\s*,\s*[\d.]+)?\s*\)$/i);
  if (m) {
    return {
      r: Math.max(0, Math.min(255, Number(m[1]))),
      g: Math.max(0, Math.min(255, Number(m[2]))),
      b: Math.max(0, Math.min(255, Number(m[3]))),
    };
  }
  return null;
}

function srgbChannelToLinear(c8) {
  const c = c8 / 255;
  return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

export function relativeLuminance(rgb) {
  if (!rgb || !Number.isFinite(rgb.r) || !Number.isFinite(rgb.g) || !Number.isFinite(rgb.b)) {
    return NaN;
  }
  return (
    0.2126 * srgbChannelToLinear(rgb.r) +
    0.7152 * srgbChannelToLinear(rgb.g) +
    0.0722 * srgbChannelToLinear(rgb.b)
  );
}

export function wcagContrastRatio(rgbA, rgbB) {
  const lA = relativeLuminance(rgbA);
  const lB = relativeLuminance(rgbB);
  if (!Number.isFinite(lA) || !Number.isFinite(lB)) return 0;
  const hi = Math.max(lA, lB);
  const lo = Math.min(lA, lB);
  return (hi + 0.05) / (lo + 0.05);
}

export function sanitizeDisplayText(text) {
  const raw = String(text ?? '');
  if (!raw) return '';
  const hadLeadingEmoji = LEADING_EMOJI_RE.test(raw);
  let out = raw.replace(EMOJI_STRIP_RE, (match, offset, str) => {
    const prev = offset > 0 ? str[offset - 1] : '';
    const next = offset + match.length < str.length ? str[offset + match.length] : '';
    if (prev && next && !/\s/.test(prev) && !/\s/.test(next)) {
      return ' ';
    }
    return '';
  });
  if (hadLeadingEmoji) {
    out = out.replace(/^[ \t]+/, '');
  }
  if (out !== raw) {
    out = out.replace(/ {2,}/g, ' ');
  }
  return out;
}

function tcPartsToSec(h, m, s, ms) {
  return ((Number(h) * 3600 + Number(m) * 60 + Number(s)) * 1000 + Number(ms)) / 1000;
}

export function parseLockedSrt(srtText) {
  let raw = String(srtText ?? '');
  if (raw.startsWith('\uFEFF')) raw = raw.slice(1);
  const rawLines = raw.split('\n').map((ln) => (ln.endsWith('\r') ? ln.slice(0, -1) : ln));

  const blocks = [];
  let cur = [];
  for (const ln of rawLines) {
    if (/^\s*$/.test(ln)) {
      if (cur.length > 0) {
        blocks.push(cur);
        cur = [];
      }
    } else {
      cur.push(ln);
    }
  }
  if (cur.length > 0) blocks.push(cur);

  const cues = [];
  for (const lines of blocks) {
    let ti = -1;
    if (lines.length >= 2 && lines[1].includes('-->')) ti = 1;
    else if (lines[0].includes('-->')) ti = 0;
    else continue;

    const m = lines[ti].match(TC_LINE_RE);
    if (!m) continue;
    const text = lines.slice(ti + 1).join('\n').replace(SRT_TAG_RE, '');
    if (text === '') continue;

    const index = (ti === 1 && /^\d+$/.test(lines[0].trim())) ? parseInt(lines[0].trim(), 10) : (cues.length + 1);
    cues.push({
      index,
      start: tcPartsToSec(m[1], m[2], m[3], m[4]),
      end: tcPartsToSec(m[5], m[6], m[7], m[8]),
      text,
      _timeUnit: 'sec',
    });
  }
  return cues;
}

function distributeTokens(tokens, start, end) {
  const n = tokens.length;
  if (n === 0) return [];
  const dur = Math.max(0, end - start);
  return tokens.map((tok, i) => ({
    word: tok,
    start: start + (dur * i) / n,
    end: start + (dur * (i + 1)) / n,
  }));
}

export function buildLockedSegments(cues) {
  return (cues || []).map((cue, idx) => {
    const start = Number(cue.start) || 0;
    const end = Number(cue.end) || 0;
    const text = String(cue.text ?? '');
    const display_text = sanitizeDisplayText(text);
    // Kernel joins segment.words with ' ' when rendering; never split spaceless Burmese into syllables here.
    const wordTokens = text.match(/\S+/g) || [];
    const syllableTokens = (text.match(MM_SYLLABLE_RE) || []).filter((t) => !/^\s+$/.test(t));
    return {
      index: cue.index ?? (idx + 1),
      start,
      end,
      text,
      display_text,
      lines: [text],
      words: distributeTokens(wordTokens, start, end),
      syllables: distributeTokens(syllableTokens, start, end),
    };
  });
}

const WHOLE_PAGE_STACK_ANIMS = new Set([
  'rolling_rainbow_karaoke',
  'rolling_quill_karaoke',
  'three_word_focus_stack',
  'kinetic_glow_stack',
]);

export function neutralizeStyleForLockedCues(style, opts = {}) {
  const out = { ...(style || {}) };

  // 1. Single-line locked cue segmentation invariants
  out.auto_wrap = false;
  out.wrap_lines = 1;
  out.max_words_per_segment = 0;
  out.max_words_per_line = 0;
  out.balanced_two_line_wrap = false;
  out.active_line_focus_enabled = false;

  // Bypass kernel legacy xmas migration (reels-canvas-renderer.js:1021) that resets wrap_lines=2
  if (XMAS_MIGRATION_BOXES.has(out.box_brush_style) && out.anim_in_type === 'typewriter' && out.hide_until_spoken === true) {
    out.hide_until_spoken = false;
    out.unread_opacity = 100;
  }

  // Disable whole-page / multi-line stack modes incompatible with single-line locked cues
  out.fullpage_typewriter = false;
  out.scrolling_mode = false;
  out.mixed_layout = 'none';
  if (WHOLE_PAGE_STACK_ANIMS.has(out.anim_in_type)) {
    out.anim_in_type = 'fade';
  }

  // 2. Disable full-frame background masks/glows that pollute #00FF00 green-screen chroma key
  out.global_mask_enabled = false;
  out.global_mask_opacity = 0;
  out.ambient_lighting_enabled = false;
  out.ambient_glow_enabled = false;
  out.spectrum_enabled = false;

  // 3. Preserve authentic typography, sizing, and wrap width
  const fsRaw = Number(out.fontsize);
  if (!Number.isFinite(fsRaw) || fsRaw <= 0) {
    out.fontsize = 96;
  } else {
    out.fontsize = fsRaw;
  }
  const wrapRaw = Number(out.wrap_width_percent);
  out.wrap_width_percent = (Number.isFinite(wrapRaw) && wrapRaw >= 50 && wrapRaw <= 100)
    ? wrapRaw
    : 88;

  // 4. pos_y placement: honor explicit --dy / C-code DY; snap default/face-zone (<0.68 or >0.85) into chest-safe [0.68, 0.85]
  const posYNum = Number(out.pos_y);
  if (opts && opts.hasExplicitDy) {
    out.pos_y = Number.isFinite(posYNum)
      ? Math.max(0.10, Math.min(0.90, posYNum))
      : 0.72;
  } else if (
    !Number.isFinite(posYNum) ||
    Math.abs(posYNum - 0.5) < 1e-6 ||
    posYNum < 0.68
  ) {
    out.pos_y = 0.72;
  } else if (posYNum > 0.85) {
    out.pos_y = 0.85;
  } else {
    out.pos_y = posYNum;
  }

  // 5. Minimal emergency fallback shadow ONLY when style has NO box, NO stroke, and NO shadow
  const hasBox = Boolean(out.use_box || out.bg_enabled || out.dynamic_box);
  const hasStroke = !(
    out.use_stroke === false ||
    out.stroke === false ||
    !(Number(out.border_width ?? out.stroke_width) > 0)
  );
  const hasShadow = out.use_shadow !== false && out.shadow !== false && Number(out.shadow_blur) > 0;
  if (!hasBox && !hasStroke && !hasShadow) {
    if (out.use_shadow === false) out.use_shadow = true;
    if (out.shadow === false) out.shadow = true;
    out.color_shadow = '#1A0508';
    out.shadow_blur = 8;
    out.opacity_shadow = 200;
    out.shadow_offset_y = 3;
  }

  if (opts && opts.wordSpacing !== undefined && opts.wordSpacing !== null && opts.wordSpacing !== '' && Number.isFinite(Number(opts.wordSpacing))) {
    out.word_spacing = Number(opts.wordSpacing);
  }
  return out;
}

function measureDisplayWidth(ctx, s, displayText, fs, wordSpacing) {
  const spaceCount = (displayText.match(/ /g) || []).length;
  const wsExtra = wordSpacing > 0 ? spaceCount * wordSpacing : 0;
  if (ctx && typeof ctx.measureText === 'function') {
    const family = s.font_family || 'Arial';
    const isSerif = /serif|times|georgia|playfair|crimson|lora|gelasio|caslon|vidaloka|yeseva|song|ming|mincho/i.test(family);
    const weight = Math.max(100, Math.min(900, parseInt(s.font_weight || (s.bold !== false ? 700 : 400), 10) || 700));
    if (typeof ctx.save === 'function') ctx.save();
    if ('letterSpacing' in ctx) ctx.letterSpacing = '0px';
    ctx.font = `${s.italic ? 'italic ' : ''}${weight} ${fs}px "${family}", ${isSerif ? 'serif' : 'sans-serif'}`;
    const w = (Number(ctx.measureText(displayText)?.width) || 0) + wsExtra;
    if (typeof ctx.restore === 'function') ctx.restore();
    return w;
  }
  let est = 0;
  for (const ch of Array.from(displayText)) {
    const cp = ch.codePointAt(0) || 0;
    if (ch === ' ') est += fs * 0.28;
    else if (MM_COMBINING_RE.test(ch)) est += 0;
    else if (cp > 0xFFFF) est += fs;
    else est += fs * 0.6;
  }
  return est + wsExtra;
}

export function fitFontSizeForCue(ctx, style, text, designW = 1080) {
  const s = style || {};
  const baseFs = Math.max(1, Number(s.fontsize) || 74);
  const wrapPercent = Math.max(20, Math.min(120, Number(s.wrap_width_percent) || 100));
  const baseW = Math.max(200, designW - 200);
  const maxW = s.advanced_textbox_enabled && Number(s.advanced_textbox_w) > 0
    ? Math.max(80, Number(s.advanced_textbox_w))
    : Math.max(200, Math.round(baseW * (wrapPercent / 100)));

  const strokeOn = s.use_stroke !== false && s.stroke !== false;
  const strokeW = strokeOn ? Math.max(0, Number(s.border_width ?? s.stroke_width ?? 0)) : 0;
  const boxOn = Boolean(s.use_box || s.bg_enabled);
  const boxPadX = boxOn ? Math.max(0, Number(s.box_padding_x ?? s.bg_padding_x ?? 0)) : 0;
  const availWidth = Math.max(80, maxW - 2 * strokeW - 2 * boxPadX);

  const displayText = String(text ?? '').trim().replace(/\s+/g, ' ');
  const wordSpacing = Number.isFinite(Number(s.word_spacing)) ? Number(s.word_spacing) : 0;
  const measuredWidth = measureDisplayWidth(ctx, s, displayText, baseFs, wordSpacing);

  if (measuredWidth <= availWidth) {
    return { fontSize: baseFs, baseFontSize: baseFs, scaled: false, scaleRatio: 1, measuredWidth, finalWidth: measuredWidth, availWidth, warning: null };
  }

  const minFs = Math.max(12, Math.floor(baseFs * 0.6));
  const rawTarget = Math.floor(baseFs * (availWidth / measuredWidth));
  const fontSize = Math.max(minFs, Math.min(baseFs, rawTarget));
  const finalWidth = measureDisplayWidth(ctx, s, displayText, fontSize, wordSpacing);
  const warning = (rawTarget < minFs || finalWidth > availWidth)
    ? `Cue "${displayText.slice(0, 20)}" reached 60% floor (${fontSize}px) and still exceeds availWidth (${finalWidth.toFixed(1)} > ${availWidth}px); kept single-line`
    : null;

  return { fontSize, baseFontSize: baseFs, scaled: fontSize < baseFs, scaleRatio: fontSize / baseFs, measuredWidth, finalWidth, availWidth, warning };
}

export function verifyRenderedSegments(cues, segments, toleranceSec = 0.001) {
  if (!Array.isArray(cues) || !Array.isArray(segments)) throw new Error('cues and segments must be arrays');
  if (cues.length !== segments.length) throw new Error(`Count mismatch: SRT=${cues.length}, rendered=${segments.length}`);

  for (let i = 0; i < cues.length; i++) {
    const c = cues[i], seg = segments[i], num = c.index ?? (i + 1);
    if (seg.text !== c.text) throw new Error(`Cue #${num} text mismatch: expected ${JSON.stringify(c.text)}, got ${JSON.stringify(seg.text)}`);
    if (Math.abs(Number(seg.start) - Number(c.start)) > toleranceSec + 1e-9 || Math.abs(Number(seg.end) - Number(c.end)) > toleranceSec + 1e-9) {
      throw new Error(`Cue #${num} timing mismatch: expected [${c.start}, ${c.end}], got [${seg.start}, ${seg.end}]`);
    }
    if (Array.isArray(seg.lines) && (seg.lines.length !== 1 || seg.lines[0] !== c.text)) {
      throw new Error(`Cue #${num} lines mismatch: expected single exact line`);
    }
  }
  return { ok: true, count: cues.length };
}
