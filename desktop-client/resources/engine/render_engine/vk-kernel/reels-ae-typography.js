/**
 * VideoKit AE Kinetic Typography & Vietnamese Particle Kernel (`reels-ae-typography.js`)
 * - 9 AE-grade Vietnamese subtitle engines compiled to pure HTML5 Canvas 2D
 * - Runs identically in Browser (<script defer>) and headless Node VM (@napi-rs/canvas)
 * - Enforces:
 *   1. Stroke before fill (lineJoin='round', miterLimit=2) — never chokes e/a/o/ê/ộ counters
 *   2. Vietnamese NFC normalization + generous ±32% vertical headroom for stacked diacritics
 *   3. Zero pure black (#000000) in strokes/shadows/3D extrusion unless explicitly set via adj.sc
 *   4. Full VideoKit slider parity (fontsize, pos_x/y, letter_spacing, line_spacing/_lh_scale, stroke, box, dynamic_box)
 */
(function (root, factory) {
  var api = factory(root);
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.ReelsAeTypography = api;
  }
  if (typeof window !== 'undefined') {
    window.ReelsAeTypography = api;
  }
})(
  typeof globalThis !== 'undefined'
    ? globalThis
    : (typeof window !== 'undefined' ? window : this),
  function (global) {
    'use strict';

    var VERSION = '4.9.6-mm';
    function _safeNfc(v) { const s = String(v ?? ''); return /[\u1000-\u109F]/.test(s) ? s : _safeNfc(s); }
    var ENGINES = [
      'particle_morph_gold',
      'extruded_3d_gold',
      'saber_light_trace',
      'liquid_molten_gold',
      'magnetic_wave_karaoke',
      'gold_foil_emboss_card',
      'motion_blur_whip_slam',
      'underline_brush_draw',
      'sticker_word_zoom',
      'aura_cloud_glow',
      'neon_flip_bloom',
      'whip_streak_sticker',
      'gold_bar_editorial_pop',
      'word_stack_radiant',
      'ae_jelly_cascade',
      'ae_split_curtain',
      'ae_swing_drop',
      'ae_prism_wave',
      'fb_whip_blur_sticker',
      'fb_cloud_feather_wipe',
    ];
    var ENGINE_SET = new Set(ENGINES);
    var SACRED_WORD_RE = /^(Thiên|Chúa|Ngài|Giê-su|Ki-tô|Amen|Đức|Mẹ|Thánh|Phúc|Ân|Lạy)$/i;
    var SERIF_HINTS = [
      'serif', 'times', 'georgia', 'playfair', 'crimson', 'lora', 'gelasio',
      'caslon', 'vidaloka', 'yeseva', 'dm serif', 'young serif', 'rye',
      'cormorant', 'prata', 'merriweather', 'source serif', 'tapestry',
    ];

    var SAMPLE_CACHE = new Map();
    var MAX_SAMPLE_CACHE = 120;
    var fontListenersBound = false;

    function bindFontCacheInvalidation() {
      if (fontListenersBound) return;
      if (typeof document === 'undefined' || !document.fonts) return;
      fontListenersBound = true;
      try {
        if (typeof document.fonts.addEventListener === 'function') {
          document.fonts.addEventListener('loadingdone', function () {
            SAMPLE_CACHE.clear();
          });
        }
        if (document.fonts.ready && typeof document.fonts.ready.then === 'function') {
          document.fonts.ready.then(function () {
            SAMPLE_CACHE.clear();
          });
        }
      } catch (_) {}
    }

    function clearCache() {
      SAMPLE_CACHE.clear();
    }

    function clamp01(v) {
      return v < 0 ? 0 : (v > 1 ? 1 : v);
    }

    function lerp(t, a, b) {
      return a + (b - a) * t;
    }

    function easeOutCubic(t) {
      var u = clamp01(t);
      return 1 - Math.pow(1 - u, 3);
    }

    function easeInCubic(t) {
      var u = clamp01(t);
      return u * u * u;
    }

    function easeInQuad(t) {
      var u = clamp01(t);
      return u * u;
    }

    function cubicBezierY(t, p1x, p1y, p2x, p2y) {
      var u = clamp01(t);
      // Fast Newton/bisection solve for x(s)=u, then evaluate y(s)
      var lo = 0;
      var hi = 1;
      var s = u;
      for (var i = 0; i < 8; i++) {
        var inv = 1 - s;
        var x = 3 * inv * inv * s * p1x + 3 * inv * s * s * p2x + s * s * s;
        if (Math.abs(x - u) < 1e-4) break;
        if (x < u) lo = s; else hi = s;
        s = (lo + hi) * 0.5;
      }
      var invS = 1 - s;
      return 3 * invS * invS * s * p1y + 3 * invS * s * s * p2y + s * s * s;
    }

    function seeded(seed) {
      var x = Math.sin(seed * 91.3458 + 47.123) * 47453.5453;
      return x - Math.floor(x);
    }

    /** Deterministic damped spring solver matching Remotion physics at 60Hz sub-steps. */
    function evalSpring(dtSec, cfg) {
      if (!(dtSec > 0)) return 0;
      if (dtSec >= 1.6) return 1;
      var damping = (cfg && cfg.damping) || 12;
      var stiffness = (cfg && cfg.stiffness) || 180;
      var mass = (cfg && cfg.mass) || 0.8;
      var steps = Math.min(120, Math.max(1, Math.ceil(dtSec * 60)));
      var h = dtSec / steps;
      var x = 0;
      var v = 0;
      for (var i = 0; i < steps; i++) {
        var a = (-stiffness * (x - 1) - damping * v) / mass;
        v += a * h;
        x += v * h;
      }
      return x;
    }

    function parseColorRgb(raw) {
      var s = String(raw || '').trim();
      var m6 = s.match(/^#?([0-9a-fA-F]{6})/);
      if (m6) {
        var h6 = m6[1];
        return [
          parseInt(h6.slice(0, 2), 16),
          parseInt(h6.slice(2, 4), 16),
          parseInt(h6.slice(4, 6), 16),
        ];
      }
      var m3 = s.match(/^#?([0-9a-fA-F]{3})$/);
      if (m3) {
        var h3 = m3[1];
        return [
          parseInt(h3[0] + h3[0], 16),
          parseInt(h3[1] + h3[1], 16),
          parseInt(h3[2] + h3[2], 16),
        ];
      }
      var mRgb = s.match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i);
      if (mRgb) {
        return [Number(mRgb[1]) || 0, Number(mRgb[2]) || 0, Number(mRgb[3]) || 0];
      }
      return null;
    }

    function hexWithAlpha(hex, alpha01) {
      var rgb = parseColorRgb(hex) || [142, 16, 34];
      var a = clamp01(Number.isFinite(alpha01) ? alpha01 : 1);
      return 'rgba(' + rgb[0] + ',' + rgb[1] + ',' + rgb[2] + ',' + a.toFixed(3) + ')';
    }

    function isNearBlackColor(col) {
      var rgb = parseColorRgb(col);
      if (!rgb) return false;
      return Math.max(rgb[0], rgb[1], rgb[2]) < 40;
    }

    function parseColorList(raw, fallbackArr) {
      var list = [];
      if (Array.isArray(raw)) {
        list = raw.map(function (c) { return String(c || '').trim(); }).filter(Boolean);
      } else if (typeof raw === 'string' && raw.trim()) {
        list = raw.split(',').map(function (c) { return c.trim(); }).filter(Boolean);
      }
      return list.length > 0 ? list : (fallbackArr || []).slice();
    }

    function isUntouchedDefaultStroke(s) {
      if (!s) return true;
      var bw = Number(s.border_width);
      var co = String(s.color_outline || '').trim().toUpperCase();
      return (!co || co === '#3E2723') && (!Number.isFinite(bw) || bw === 3);
    }

    function hasExplicitStrokeColorOverride(s) {
      if (!s || !s.color_outline) return false;
      var co = String(s.color_outline).trim().toUpperCase();
      var sc = String(s.stroke_color || '').trim().toUpperCase();
      var tw = String(s.tw_revealed_stroke_color || '').trim().toUpperCase();
      // mergeStyleWithOverrides / buildEffectiveSubtitleStyle set all three identically when adj.sc is passed
      return Boolean(co && sc === co && tw === co);
    }

    /** Enforce Red Line 3: replace pure/near-black or VideoKit #3E2723 default with liturgical fallback. */
    function resolveSafeOutlineColor(s, fallbackHex) {
      var raw = s && s.color_outline ? String(s.color_outline).trim() : '';
      if (!raw) return fallbackHex;
      if (hasExplicitStrokeColorOverride(s)) return raw;
      if (raw.toUpperCase() === '#3E2723' || isNearBlackColor(raw)) return fallbackHex;
      return raw;
    }

    function resolveSafeShadowColor(s, fallbackHex) {
      var raw = s && s.color_shadow ? String(s.color_shadow).trim() : '';
      if (!raw || isNearBlackColor(raw)) return fallbackHex;
      return raw;
    }

    function isSacredVietnameseWord(word) {
      var clean = _safeNfc(word || '').replace(/[.,!?;:"'()…]/g, '');
      return SACRED_WORD_RE.test(clean);
    }

    function resolveGenericFallback(fontFamily) {
      var f = String(fontFamily || '').toLowerCase();
      for (var i = 0; i < SERIF_HINTS.length; i++) {
        if (f.indexOf(SERIF_HINTS[i]) !== -1) return 'serif';
      }
      return 'sans-serif';
    }

    function buildFontString(s, fontSize) {
      var family = String((s && s.font_family) || 'Be Vietnam Pro').trim() || 'Be Vietnam Pro';
      var rawWeight = parseInt(s && s.font_weight, 10);
      var weight = (s && s.bold === false)
        ? 400
        : (Number.isFinite(rawWeight) ? Math.max(100, Math.min(900, rawWeight)) : 900);
      var lt = typeof globalThis !== 'undefined' ? globalThis.ReelsLocaleText : null;
      if (lt && typeof lt.resolveStaticFontWeight === 'function') {
        weight = lt.resolveStaticFontWeight(family, weight);
      }
      var italic = Boolean(s && s.italic);
      var fallback = resolveGenericFallback(family);
      return (italic ? 'italic ' : '') + weight + ' ' + Math.round(fontSize) + 'px "' + family + '", ' + fallback;
    }

    function _splitAeWordsWithSpace(text) {
      var str = String(text || '');
      if (!str.trim()) return [];
      var lt = typeof globalThis !== 'undefined' ? globalThis.ReelsLocaleText : null;
      if (lt && lt.hasKhmer(str)) {
        var raw = lt.splitWords(str);
        var outKm = [];
        for (var i = 0; i < raw.length; i++) {
          var tok = String(raw[i] || '');
          var core = tok.trim();
          if (!core) continue;
          outKm.push({ word: core, hasSpaceAfter: /\s$/.test(tok) });
        }
        return outKm;
      }
      var rawLat = str.split(/\s+/).filter(Boolean);
      var outLat = [];
      for (var j = 0; j < rawLat.length; j++) {
        outLat.push({ word: rawLat[j], hasSpaceAfter: j < rawLat.length - 1 });
      }
      return outLat;
    }

    function _joinAeTokenSlice(tokObjs) {
      var out = '';
      for (var i = 0; i < tokObjs.length; i++) {
        out += tokObjs[i].word;
        if (i < tokObjs.length - 1 && tokObjs[i].hasSpaceAfter) out += ' ';
      }
      return out;
    }

    function applyCtxLetterSpacing(ctx, lsPx) {
      if ('letterSpacing' in ctx || typeof ctx.letterSpacing === 'string') {
        ctx.letterSpacing = (lsPx || 0).toFixed(2) + 'px';
      }
    }

    function measureTextVisualWidth(ctx, text, letterSpacing) {
      var w = ctx.measureText(text).width;
      if (letterSpacing && text && text.length > 0 && ('letterSpacing' in ctx || typeof ctx.letterSpacing === 'string')) {
        // Native Canvas2D letterSpacing appends one trailing spacing unit after the final char
        w = Math.max(0, w - letterSpacing);
      }
      return w;
    }

    /** Wrap Vietnamese NFC text into max 2 balanced lines without breaking words. */
    function wrapVietnameseLines(text, maxCharsPerLine) {
      var limit = maxCharsPerLine || 20;
      var clean = _safeNfc(text || '').trim();
      if (!clean) return [];
      if (clean.indexOf('\n') !== -1) {
        return clean.split(/\n+/).map(function (ln) { return ln.trim(); }).filter(Boolean);
      }
      var lt = typeof globalThis !== 'undefined' ? globalThis.ReelsLocaleText : null;
      var isKm = Boolean(lt && lt.hasKhmer(clean));
      var words = isKm ? lt.splitWords(clean) : clean.split(/\s+/).filter(Boolean);
      var joiner = isKm ? '' : ' ';
      if (clean.length <= limit || words.length <= 2) return [clean];
      var bestIdx = Math.ceil(words.length / 2);
      var bestDiff = 999999;
      for (var i = 1; i < words.length; i++) {
        var l1 = words.slice(0, i).join(joiner).length;
        var l2 = words.slice(i).join(joiner).length;
        var diff = Math.abs(l1 - l2);
        // Slightly favor line 1 >= line 2 when ties occur
        if (diff < bestDiff || (diff === bestDiff && l1 >= l2)) {
          bestDiff = diff;
          bestIdx = i;
        }
      }
      return [words.slice(0, bestIdx).join(joiner), words.slice(bestIdx).join(joiner)];
    }

    /** Pixel-aware wrapper: balances up to 2 lines cleanly, wraps further only if maxWidth requires it. */
    function wrapLinesToMaxWidth(ctx, text, fontSize, maxWidth, letterSpacing) {
      var clean = _safeNfc(text || '').trim();
      if (!clean) return [];
      if (clean.indexOf('\n') !== -1) {
        return clean.split(/\n+/).map(function (ln) { return ln.trim(); }).filter(Boolean);
      }
      var lt = typeof globalThis !== 'undefined' ? globalThis.ReelsLocaleText : null;
      var isKm = Boolean(lt && lt.hasKhmer(clean));
      var joiner = isKm ? '' : ' ';
      var maxChars = fontSize >= 84 ? 17 : 21;
      var balanced = wrapVietnameseLines(clean, maxChars);
      var allFit = balanced.every(function (ln) {
        return measureTextVisualWidth(ctx, ln, letterSpacing) <= maxWidth;
      });
      if (allFit) return balanced;

      var words = isKm ? lt.splitWords(clean) : clean.split(/\s+/).filter(Boolean);
      if (words.length >= 2 && balanced.length === 1) {
        var split2 = wrapVietnameseLines(clean, 1);
        if (split2.every(function (ln) { return measureTextVisualWidth(ctx, ln, letterSpacing) <= maxWidth; })) {
          return split2;
        }
      }

      // Greedy pixel wrap fallback for long phrases or scaled-up text
      var out = [];
      var cur = '';
      for (var i = 0; i < words.length; i++) {
        var cand = cur ? (cur + joiner + words[i]) : words[i];
        if (cur && measureTextVisualWidth(ctx, cand, letterSpacing) > maxWidth) {
          out.push(cur);
          cur = words[i];
        } else {
          cur = cand;
        }
      }
      if (cur) out.push(cur);
      return out.length > 0 ? out : [clean];
    }

    function computeLineHeight(s, fontSize, defaultSpacing) {
      var rawLs = Number(s && s.line_spacing);
      var lhScale = (s && Number.isFinite(Number(s._lh_scale)) && Number(s._lh_scale) > 0)
        ? Math.max(0.6, Math.min(2.0, Number(s._lh_scale)))
        : 1.0;
      var baseH;
      if (Number.isFinite(rawLs) && rawLs > 0 && rawLs <= 4) {
        baseH = Math.max(fontSize * 1.32, fontSize * rawLs);
      } else if (Number.isFinite(rawLs) && rawLs >= 0) {
        baseH = Math.max(fontSize * 1.32, fontSize + rawLs);
      } else {
        baseH = Math.max(fontSize * 1.32, fontSize + (defaultSpacing || 40));
      }
      // Avoid double-scaling when caller already applied lh onto pixel line_spacing
      if (lhScale !== 1 && !(Number.isFinite(rawLs) && rawLs > 4)) {
        baseH = Math.max(fontSize * 1.24, baseH * lhScale);
      }
      if (s && /[\u1000-\u109F]|Myanmar|Padauk|Masterpiece|Yaung|Gantgaw|UniBurma|Pyidaungsu|YoeYar/i.test(String(s.font_family || ''))) {
        baseH = Math.max(baseH, Math.round(fontSize * 1.56));
      }
      return baseH;
    }

    function resolveSegmentWords(segment, rawText, segStart, segEnd, renderer, s) {
      var lt = typeof globalThis !== 'undefined' ? globalThis.ReelsLocaleText : null;
      var cleanRaw = _safeNfc(rawText || '').trim();
      // Use Khmer-aware word segmentation when Khmer glyphs are present so
      // `p.words` matches `_splitAeWordsWithSpace` / `layoutWordGrid` token-for-token.
      var tokens = (lt && typeof lt.hasKhmer === 'function' && lt.hasKhmer(cleanRaw))
        ? _splitAeWordsWithSpace(cleanRaw).map(function (t) { return t.word; })
        : cleanRaw.split(/\s+/).filter(Boolean);
      var segDur = Math.max(0.1, segEnd - segStart);
      if (tokens.length === 0) return [];

      var rawWords = Array.isArray(segment && segment.words) ? segment.words : [];
      var aligned = rawWords.length === tokens.length && rawWords.length > 0;
      if (aligned) {
        for (var i = 0; i < rawWords.length; i++) {
          var ws = Number(rawWords[i] && rawWords[i].start);
          var we = Number(rawWords[i] && rawWords[i].end);
          if (!Number.isFinite(ws) || !Number.isFinite(we) || we < ws || we < segStart - 0.25 || ws > segEnd + 0.25) {
            aligned = false;
            break;
          }
        }
      }

      if (aligned) {
        return tokens.map(function (tok, idx) {
          var rw = rawWords[idx];
          var wText = renderer && typeof renderer._applyTextTransform === 'function'
            ? renderer._applyTextTransform(tok, s)
            : tok;
          return {
            word: _safeNfc(wText),
            start: Math.max(segStart, Number(rw.start)),
            end: Math.min(segEnd, Math.max(Number(rw.start) + 0.04, Number(rw.end))),
            isSacred: isSacredVietnameseWord(wText),
          };
        });
      }

      // Proportional speech-length fallback across [segStart, segEnd]
      var weights = tokens.map(function (tok) {
        return Math.max(1.5, tok.replace(/[.,!?;:"'()…]/g, '').length + 1.5);
      });
      var sumW = weights.reduce(function (a, b) { return a + b; }, 0) || 1;
      var cursor = segStart;
      return tokens.map(function (tok, idx) {
        var dur = segDur * (weights[idx] / sumW);
        var ws = cursor;
        var we = idx === tokens.length - 1 ? segEnd : cursor + dur;
        cursor = we;
        return {
          word: tok,
          start: ws,
          end: Math.max(ws + 0.04, we),
          isSacred: isSacredVietnameseWord(tok),
        };
      });
    }

    function findActiveWordIdx(words, t, segEnd) {
      if (!words || words.length === 0) return -1;
      for (var i = 0; i < words.length; i++) {
        var w = words[i];
        var isLast = i === words.length - 1;
        if (t >= w.start && (isLast ? t <= Math.max(w.end, segEnd) : t < w.end)) {
          return i;
        }
      }
      for (var k = words.length - 1; k >= 0; k--) {
        if (t >= words[k].start - 1e-6) return k;
      }
      return 0;
    }

    function createOffscreenCanvas(w, h) {
      if (typeof global.__vnCreateCanvas === 'function') {
        return global.__vnCreateCanvas(w, h);
      }
      if (typeof document !== 'undefined' && typeof document.createElement === 'function') {
        var c = document.createElement('canvas');
        c.width = w;
        c.height = h;
        return c;
      }
      return null;
    }

    function resolveAeEngine(style) {
      if (!style || typeof style !== 'object') return null;
      var anim = String(style.anim_in_type || '').trim();
      var ref = String(style.ae_engine_ref || '').trim();
      var noAnim = anim === '' || anim === 'default';

      if (anim === 'particle_morph_gold' || anim === 'ae_particle_sparkle' || (noAnim && ref === 'particle_morph_gold')) {
        return { engine: 'particle_morph_gold', isStaticHold: false };
      }
      if (anim === 'extruded_3d_gold' || anim === 'extruded_3d_flip' || anim === 'ae_3d_extrude' || (noAnim && ref === 'extruded_3d_gold')) {
        return { engine: 'extruded_3d_gold', isStaticHold: false };
      }
      if (anim === 'saber_light_trace' || anim === 'ae_saber_glow' || (noAnim && ref === 'saber_light_trace')) {
        return { engine: 'saber_light_trace', isStaticHold: false };
      }
      if (anim === 'liquid_molten_gold' || anim === 'ae_gold_sweep' || (noAnim && ref === 'liquid_molten_gold')) {
        return { engine: 'liquid_molten_gold', isStaticHold: false };
      }
      if (anim === 'magnetic_wave_karaoke' || anim === 'ae_magnetic_karaoke' || (noAnim && ref === 'magnetic_wave_karaoke')) {
        return { engine: 'magnetic_wave_karaoke', isStaticHold: false };
      }
      if (anim === 'gold_foil_emboss_card' || (ref === 'gold_foil_emboss_card' && (noAnim || anim === 'pop'))) {
        return { engine: 'gold_foil_emboss_card', isStaticHold: false };
      }
      if (anim === 'motion_blur_whip_slam' || anim === 'ae_whip_slam' || (noAnim && ref === 'motion_blur_whip_slam')) {
        return { engine: 'motion_blur_whip_slam', isStaticHold: false };
      }
      if (anim === 'underline_brush_draw' || anim === 'underline_sweep' || anim === 'ae_brush_reveal' || anim === 'ae_holy_rays' || (noAnim && ref === 'underline_brush_draw')) {
        return { engine: 'underline_brush_draw', isStaticHold: false };
      }
      if (anim === 'sticker_word_zoom' || anim === 'ae_sticker_zoom' || (noAnim && ref === 'sticker_word_zoom')) {
        return { engine: 'sticker_word_zoom', isStaticHold: false };
      }
      if (anim === 'aura_cloud_glow' || anim === 'ae_aura_cloud' || anim === 'fb_cloud_feather_wipe' || (noAnim && (ref === 'aura_cloud_glow' || ref === 'fb_cloud_feather_wipe'))) {
        return { engine: 'aura_cloud_glow', isStaticHold: false };
      }
      if (anim === 'neon_flip_bloom' || anim === 'ae_neon_flip' || (noAnim && ref === 'neon_flip_bloom')) {
        return { engine: 'neon_flip_bloom', isStaticHold: false };
      }
      if (anim === 'whip_streak_sticker' || anim === 'ae_whip_streak' || anim === 'fb_whip_blur_sticker' || (noAnim && (ref === 'whip_streak_sticker' || ref === 'fb_whip_blur_sticker'))) {
        return { engine: 'whip_streak_sticker', isStaticHold: false };
      }
      if (anim === 'gold_bar_editorial_pop' || anim === 'ae_gold_bar' || (noAnim && ref === 'gold_bar_editorial_pop')) {
        return { engine: 'gold_bar_editorial_pop', isStaticHold: false };
      }
      if (anim === 'word_stack_radiant' || anim === 'ae_word_stack' || (noAnim && ref === 'word_stack_radiant')) {
        return { engine: 'word_stack_radiant', isStaticHold: false };
      }
      if (anim === 'ae_jelly_cascade' || (noAnim && ref === 'ae_jelly_cascade')) {
        return { engine: 'ae_jelly_cascade', isStaticHold: false };
      }
      if (anim === 'ae_split_curtain' || (noAnim && ref === 'ae_split_curtain')) {
        return { engine: 'ae_split_curtain', isStaticHold: false };
      }
      if (anim === 'ae_swing_drop' || (noAnim && ref === 'ae_swing_drop')) {
        return { engine: 'ae_swing_drop', isStaticHold: false };
      }
      if (anim === 'ae_prism_wave' || (noAnim && ref === 'ae_prism_wave')) {
        return { engine: 'ae_prism_wave', isStaticHold: false };
      }
      if (anim === 'none' && ENGINE_SET.has(ref)) {
        return { engine: ref, isStaticHold: true, basicAnim: 'none' };
      }
      if (ENGINE_SET.has(ref)) {
        return { engine: ref, isStaticHold: false, basicAnim: anim };
      }
      return null;
    }

    function isAeStyle(style) {
      return resolveAeEngine(style) !== null;
    }

    function isTimeVaryingAeStyle(style) {
      var res = resolveAeEngine(style);
      return Boolean(res && !res.isStaticHold);
    }

    function resolveCommonParams(ctx, s, segment, rawText, currentTime, videoW, videoH, defaults, renderer) {
      var fontSize = Math.max(18, Number(s.fontsize) || defaults.fontSize || 84);
      var posXRaw = s.pos_x !== undefined && s.pos_x !== null ? Number(s.pos_x) : 0.5;
      var posYRaw = s.pos_y !== undefined && s.pos_y !== null ? Number(s.pos_y) : 0.68;
      var cx = Number.isFinite(posXRaw) ? (posXRaw <= 1 ? posXRaw * videoW : posXRaw) : videoW * 0.5;
      var cy = Number.isFinite(posYRaw) ? (posYRaw <= 1 ? posYRaw * videoH : posYRaw) : videoH * 0.68;

      var wrapPct = Math.max(32, Math.min(96, Number(s.wrap_width_percent) || 84));
      var maxWidth = Math.max(240, Math.min(videoW - 64, videoW * (wrapPct / 100)));
      var _ltCommon = typeof globalThis !== 'undefined' ? globalThis.ReelsLocaleText : null;
      var _isKmCommon = Boolean(_ltCommon && _ltCommon.hasKhmer(rawText));
      var letterSpacing = _isKmCommon ? 0 : (Number(s.letter_spacing) || 0);

      var fontStr = buildFontString(s, fontSize);
      ctx.font = fontStr;
      applyCtxLetterSpacing(ctx, letterSpacing);

      var lines = wrapLinesToMaxWidth(ctx, rawText, fontSize, maxWidth, letterSpacing);
      if (lines.length === 0) return null;

      // Horizontal safety auto-fit so wide single tokens / scaled text never clip viewport edges
      var maxLineW = 0;
      for (var i = 0; i < lines.length; i++) {
        maxLineW = Math.max(maxLineW, measureTextVisualWidth(ctx, lines[i], letterSpacing));
      }
      var safeFit = maxLineW > (videoW - 64) && maxLineW > 0 ? (videoW - 64) / maxLineW : 1;
      if (safeFit < 0.995) {
        fontSize = Math.max(18, Math.floor(fontSize * safeFit));
        fontStr = buildFontString(s, fontSize);
        ctx.font = fontStr;
        letterSpacing *= safeFit;
        applyCtxLetterSpacing(ctx, letterSpacing);
        maxLineW = 0;
        for (var j = 0; j < lines.length; j++) {
          maxLineW = Math.max(maxLineW, measureTextVisualWidth(ctx, lines[j], letterSpacing));
        }
      }

      var lineH = computeLineHeight(s, fontSize, defaults.lineSpacing || 40);
      if (_isKmCommon) {
        lineH = Math.max(lineH, Math.round(fontSize * 1.56));
      }
      var segStart = Number(segment.start) || 0;
      var segEnd = Number(segment.end) || (segStart + 2.5);
      var totalDur = Math.max(0.2, segEnd - segStart);
      var localT = Math.max(0, currentTime - segStart);

      var rawBw = s.border_width !== undefined && s.border_width !== null ? Number(s.border_width) : NaN;
      var outlineAlpha = s.opacity_outline !== undefined && s.opacity_outline !== null ? clamp01(Number(s.opacity_outline) / 255) : 1;
      var defBw = defaults.borderWidth !== undefined ? defaults.borderWidth : 9;
      var useStroke = s.use_stroke !== false && outlineAlpha > 0.01 && !(Number.isFinite(rawBw) && rawBw <= 0) && !(defBw === 0 && !hasExplicitStrokeColorOverride(s) && rawBw <= 3 && String(s.color_outline || '').toUpperCase() === '#3E2723');
      var borderW = useStroke ? (Number.isFinite(rawBw) && rawBw > 0 ? rawBw : defBw) : 0;
      var strokeW = borderW * 2;
      var outlineColor = resolveSafeOutlineColor(s, defaults.outlineColor || '#8E1022');
      var shadowColor = resolveSafeShadowColor(s, defaults.shadowColor || '#F59E0B');

      var rawOp = s.opacity_text_global !== undefined ? Number(s.opacity_text_global) : 1;
      var globalAlpha = Number.isFinite(rawOp) ? (rawOp <= 1 && rawOp >= 0 ? rawOp : clamp01(rawOp / 255)) : 1;

      var words = resolveSegmentWords(segment, _isKmCommon ? lines.join('\n') : rawText, segStart, segEnd, renderer, s);
      var highlightEnabled = s.highlight_enabled !== false && s.karaoke_highlight !== false;

      return {
        videoW: videoW,
        videoH: videoH,
        fontSize: fontSize,
        fontStr: fontStr,
        letterSpacing: letterSpacing,
        cx: cx,
        cy: cy,
        maxWidth: maxWidth,
        lines: lines,
        maxLineW: maxLineW,
        lineH: lineH,
        segStart: segStart,
        segEnd: segEnd,
        totalDur: totalDur,
        localT: localT,
        useStroke: useStroke,
        borderW: borderW,
        strokeW: strokeW,
        outlineColor: outlineColor,
        outlineAlpha: outlineAlpha,
        shadowColor: shadowColor,
        textColor: (s.color_text && String(s.color_text).trim()) || defaults.textColor || '#FFFFFF',
        highColor: (s.color_high && String(s.color_high).trim()) || defaults.highColor || '#FFE84D',
        globalAlpha: globalAlpha,
        words: words,
        highlightEnabled: highlightEnabled,
      };
    }

    /** Layout every word across lines with exact x/y/w measurements. */
    function layoutWordGrid(ctx, p, extraWordGap) {
      var spaceW = ctx.measureText(' ').width + (Number(extraWordGap) || 0);
      var allWords = [];
      var lineLayouts = [];
      var wordCursor = 0;

      for (var li = 0; li < p.lines.length; li++) {
        var tokens = _splitAeWordsWithSpace(p.lines[li]);
        var rowW = 0;
        var rowItems = [];
        for (var ti = 0; ti < tokens.length; ti++) {
          var tokMeta = tokens[ti];
          var rawObj = p.words[wordCursor];
          var wWord = tokMeta.word;
          var wObj = rawObj ? {
            word: wWord,
            start: rawObj.start,
            end: rawObj.end,
            isSacred: rawObj.isSacred,
          } : {
            word: tokMeta.word,
            start: p.segStart,
            end: p.segEnd,
            isSacred: isSacredVietnameseWord(tokMeta.word),
          };
          var ww = measureTextVisualWidth(ctx, wObj.word, p.letterSpacing);
          rowItems.push({
            idx: wordCursor,
            lineIdx: li,
            word: wObj.word,
            start: wObj.start,
            end: wObj.end,
            isSacred: wObj.isSacred,
            hasSpaceAfter: Boolean(tokMeta.hasSpaceAfter),
            w: ww,
            xRel: rowW,
          });
          rowW += ww + (ti < tokens.length - 1 && tokMeta.hasSpaceAfter ? spaceW : 0);
          wordCursor++;
        }
        var yRel = (li - (p.lines.length - 1) / 2) * p.lineH;
        for (var ri = 0; ri < rowItems.length; ri++) {
          var item = rowItems[ri];
          item.cxRel = item.xRel - rowW / 2 + item.w / 2;
          item.cyRel = yRel;
          allWords.push(item);
        }
        lineLayouts.push({ text: p.lines[li], w: rowW, yRel: yRel, items: rowItems });
      }
      var maxRowW = lineLayouts.reduce(function (m, ln) { return Math.max(m, ln.w); }, 0);
      return { allWords: allWords, lineLayouts: lineLayouts, maxRowW: maxRowW, spaceW: spaceW };
    }

    /** Uniformly scale around (p.cx, p.cy) only when row content + stroke/pop would clip viewport edges. */
    function applySafeRowStageScale(ctx, p, maxHalfExtent, marginPx) {
      var margin = Number.isFinite(Number(marginPx)) ? Number(marginPx) : 16;
      var vw = (p && p.videoW) || 1080;
      var cx = (p && p.cx) || (vw * 0.5);
      var availHalf = Math.max(80, Math.min(cx - margin, vw - cx - margin));
      if (maxHalfExtent > availHalf && maxHalfExtent > 0) {
        var fit = Math.max(0.25, availHalf / maxHalfExtent);
        ctx.scale(fit, fit);
        return fit;
      }
      return 1;
    }

    /** Push same-line neighbors outward on flush/Khmer rows when active spoken word zooms > 1.0x. */
    function applyActiveWordPushForLine(grid, activeIdx, activeScale, extraBreathPx, p) {
      var all = grid && grid.allWords;
      if (!all || !all.length) return 0;
      for (var z = 0; z < all.length; z++) all[z]._pushX = 0;
      var activeWord = activeIdx >= 0 ? all[activeIdx] : null;
      var lineItems = (activeWord && grid.lineLayouts && grid.lineLayouts[activeWord.lineIdx])
        ? grid.lineLayouts[activeWord.lineIdx].items
        : null;
      if (!activeWord || !(activeScale > 1.001) || !lineItems || lineItems.length <= 1) {
        return 0;
      }
      var ltPush = typeof globalThis !== 'undefined' ? globalThis.ReelsLocaleText : null;
      var lineText = (p && p.lines && p.lines[activeWord.lineIdx]) || '';
      var hasZeroSpaceRow = lineItems.some(function (it, idx) {
        return idx < lineItems.length - 1 && it.hasSpaceAfter === false;
      }) || Boolean(ltPush && typeof ltPush.hasKhmer === 'function' && ltPush.hasKhmer(lineText));
      if (!hasZeroSpaceRow) return 0;

      var expandHalf = Math.max(0, (activeScale - 1.0) * activeWord.w * 0.5) + Math.max(0, Number(extraBreathPx) || 0);
      if (expandHalf <= 0.1) return 0;
      for (var i = 0; i < lineItems.length; i++) {
        var it = lineItems[i];
        if (it.idx < activeWord.idx) it._pushX = -expandHalf;
        else if (it.idx > activeWord.idx) it._pushX = expandHalf;
      }
      return expandHalf;
    }

    /** Optional user-toggled background box for the 7 non-card engines. */
    function drawOptionalUserBox(ctx, s, p, boxW, boxH) {
      if (!s || !s.use_box) return;
      var padX = Number.isFinite(Number(s.box_padding_x)) ? Number(s.box_padding_x) : 26;
      var padY = Number.isFinite(Number(s.box_padding_y)) ? Number(s.box_padding_y) : 16;
      var rad = Number.isFinite(Number(s.box_radius)) ? Math.max(0, Number(s.box_radius)) : 20;
      var op255 = Number.isFinite(Number(s.opacity_bg)) ? Number(s.opacity_bg) : 210;
      var alpha = clamp01(op255 / 255);
      if (alpha <= 0.01) return;

      var rawBg = s.color_bg ? String(s.color_bg).trim() : '';
      var isExplicitBg = rawBg && s.bg_color && String(s.bg_color).trim().toUpperCase() === rawBg.toUpperCase();
      var safeBg = (!rawBg || (!isExplicitBg && isNearBlackColor(rawBg))) ? '#7F1D1D' : rawBg;

      var totalW = Math.min(1064, boxW + padX * 2 + p.borderW * 1.4);
      var totalH = boxH + padY * 2 + p.borderW * 1.2;

      ctx.save();
      ctx.globalAlpha *= alpha;
      ctx.fillStyle = safeBg;
      ctx.beginPath();
      if (typeof ctx.roundRect === 'function') {
        ctx.roundRect(-totalW / 2, -totalH / 2, totalW, totalH, Math.min(rad, totalW / 2, totalH / 2));
      } else {
        ctx.rect(-totalW / 2, -totalH / 2, totalW, totalH);
      }
      ctx.fill();
      ctx.restore();
    }

    function drawDynamicActivePill(ctx, s, wx, wy, wWidth, fontSize, scale) {
      if (!s || !s.dynamic_box) return;
      var padX = Math.max(10, Number(s.high_padding) || 12);
      var padY = Math.max(6, Math.round(fontSize * 0.14));
      var pw = wWidth * scale + padX * 2;
      var ph = fontSize * 1.18 * scale + padY * 2;
      var rad = Math.min(ph / 2, Number.isFinite(Number(s.dynamic_radius)) ? Number(s.dynamic_radius) : 14);
      var bgHex = (s.color_high_bg && !isNearBlackColor(s.color_high_bg)) ? s.color_high_bg : '#B91C1C';
      var opRaw = s.opacity_high_bg;
      var op = opRaw === undefined ? 0.92 : (Number(opRaw) > 1 ? clamp01(Number(opRaw) / 255) : clamp01(Number(opRaw)));

      ctx.save();
      ctx.globalAlpha *= op;
      ctx.fillStyle = bgHex;
      drawRoundRectPath(ctx, wx - pw / 2, wy - ph / 2, pw, ph, rad);
      ctx.fill();
      ctx.restore();
    }

    function drawRoundRectPath(ctx, x, y, w, h, r) {
      ctx.beginPath();
      if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(w) || !Number.isFinite(h) || w <= 0 || h <= 0) {
        return;
      }
      var safeR = Number.isFinite(r) ? r : 0;
      var rr = Math.max(0, Math.min(safeR, w / 2, h / 2));
      if (typeof ctx.roundRect === 'function') {
        ctx.roundRect(x, y, w, h, rr);
      } else {
        ctx.moveTo(x + rr, y);
        ctx.lineTo(x + w - rr, y);
        ctx.quadraticCurveTo(x + w, y, x + w, y + rr);
        ctx.lineTo(x + w, y + h - rr);
        ctx.quadraticCurveTo(x + w, y + h, x + w - rr, y + h);
        ctx.lineTo(x + rr, y + h);
        ctx.quadraticCurveTo(x, y + h, x, y + h - rr);
        ctx.lineTo(x, y + rr);
        ctx.quadraticCurveTo(x, y, x + rr, y);
        ctx.closePath();
      }
    }

    function drawStrokeBeforeFill(ctx, text, x, y, p, overrideStrokeColor, overrideStrokeW, fillStyle) {
      ctx.lineJoin = 'round';
      ctx.miterLimit = 2;
      if (p.useStroke && (overrideStrokeW || p.strokeW) > 0) {
        ctx.save();
        ctx.globalAlpha *= p.outlineAlpha;
        ctx.lineWidth = overrideStrokeW || p.strokeW;
        ctx.strokeStyle = overrideStrokeColor || p.outlineColor;
        ctx.strokeText(text, x, y);
        ctx.restore();
      }
      ctx.fillStyle = fillStyle;
      ctx.fillText(text, x, y);
    }

    function computeFadeExit(s, p, defaultExitDur, isStaticHold) {
      if (isStaticHold || s.anim_out_type === 'none') return 0;
      var outDur = Math.min(Number(s.anim_out_duration) || defaultExitDur, p.totalDur * 0.35);
      if (outDur <= 0) return 0;
      return easeInCubic(clamp01((p.localT - (p.totalDur - outDur)) / outDur));
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 1: particle_morph_gold (Curl-Noise Golden Stardust Assemble/Dissolve)
    // ─────────────────────────────────────────────────────────────────────
    function sampleParticlePixels(p, s, boxW, boxH) {
      bindFontCacheInvalidation();
      var fontCheckKey = 'node';
      if (typeof document !== 'undefined' && document.fonts) {
        var checked = typeof document.fonts.check === 'function' ? document.fonts.check(p.fontStr) : true;
        fontCheckKey = String(checked) + ':' + String(document.fonts.size || 0);
      }
      var key = [
        p.lines.join('\n'),
        Math.round(p.fontSize),
        p.fontStr,
        p.letterSpacing.toFixed(1),
        Math.round(p.lineH),
        boxW + 'x' + boxH,
        fontCheckKey,
      ].join('|');

      var cached = SAMPLE_CACHE.get(key);
      if (cached) return cached;

      var off = createOffscreenCanvas(boxW, boxH);
      if (!off) return [];
      var octx = off.getContext('2d', { willReadFrequently: true }) || off.getContext('2d');
      if (!octx) return [];

      octx.clearRect(0, 0, boxW, boxH);
      octx.font = p.fontStr;
      octx.textAlign = 'center';
      octx.textBaseline = 'middle';
      octx.fillStyle = '#FFFFFF';
      applyCtxLetterSpacing(octx, p.letterSpacing);

      var startY = boxH / 2 - ((p.lines.length - 1) * p.lineH) / 2;
      var xMid = boxW / 2 + p.letterSpacing * 0.5;
      for (var li = 0; li < p.lines.length; li++) {
        octx.fillText(p.lines[li], xMid, startY + li * p.lineH);
      }

      var img = octx.getImageData(0, 0, boxW, boxH).data;
      var pts = [];
      var step = 4;
      var id = 1;
      for (var y = 0; y < boxH; y += step) {
        for (var x = 0; x < boxW; x += step) {
          var a = img[(y * boxW + x) * 4 + 3];
          if (a > 135) {
            var s1 = seeded(id * 7 + 1);
            var s2 = seeded(id * 7 + 2);
            var s3 = seeded(id * 7 + 3);
            pts.push({
              tx: x,
              ty: y,
              normX: x / boxW,
              rx: (s1 - 0.5) * 2,
              ry: (s2 - 0.5) * 2,
              seed: s3 * Math.PI * 2,
              size: 1.9 + s3 * 2.5,
              colorIdx: id % 3,
            });
            id++;
          }
        }
      }

      if (SAMPLE_CACHE.size >= MAX_SAMPLE_CACHE) SAMPLE_CACHE.clear();
      SAMPLE_CACHE.set(key, pts);
      return pts;
    }

    function renderParticleMorphGold(ctx, s, p, isStaticHold) {
      var boxW = Math.max(1040, Math.ceil(p.maxLineW + 180));
      var boxH = Math.max(420, Math.ceil(p.lines.length * p.lineH + p.fontSize * 1.35));
      var pts = sampleParticlePixels(p, s, boxW, boxH);

      var enterDur = Math.min(Number(s.anim_in_duration) || 0.52, p.totalDur * 0.45);
      var exitDur = (s.anim_out_type === 'none') ? 0 : Math.min(Number(s.anim_out_duration) || 0.48, p.totalDur * 0.35);
      var enterRaw = isStaticHold ? 1 : clamp01(p.localT / Math.max(0.12, enterDur));
      var exitRaw = (isStaticHold || exitDur <= 0) ? 0 : clamp01((p.localT - (p.totalDur - exitDur)) / exitDur);

      ctx.save();
      ctx.translate(p.cx, p.cy);
      if (s.rotation) ctx.rotate((Number(s.rotation) || 0) * Math.PI / 180);
      applySafeRowStageScale(ctx, p, p.maxLineW * 0.5 + (p.strokeW || 0) * 0.5 + 8);
      ctx.globalAlpha *= p.globalAlpha;

      drawOptionalUserBox(ctx, s, p, p.maxLineW, p.lines.length * p.lineH);

      // Translate into box-local coordinates (0..boxW, 0..boxH)
      ctx.translate(-boxW / 2, -boxH / 2);

      var revealT = cubicBezierY(clamp01((enterRaw - 0.15) / 0.83), 0.22, 1, 0.36, 1);
      var revealX = isStaticHold ? (boxW + 120) : lerp(revealT, 0, boxW + 120);
      var eraseT = cubicBezierY(clamp01(exitRaw / 0.85), 0.4, 0, 0.8, 1);
      var eraseX = (isStaticHold || exitDur <= 0) ? -80 : lerp(eraseT, -80, boxW + 120);

      var startY = boxH / 2 - ((p.lines.length - 1) * p.lineH) / 2;
      var xMid = boxW / 2 + p.letterSpacing * 0.5;

      // 1. Solid vector text pass clipped L->R behind stardust frontier
      if (revealX > eraseX + 4) {
        ctx.save();
        var clipLeft = Math.max(0, eraseX);
        ctx.beginPath();
        ctx.rect(clipLeft, 0, Math.max(0, revealX - clipLeft), boxH);
        ctx.clip();

        ctx.font = p.fontStr;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.lineJoin = 'round';
        ctx.miterLimit = 2;
        applyCtxLetterSpacing(ctx, p.letterSpacing);

        if (!s._ambient_text_final_pass) {
          ctx.shadowColor = 'rgba(255, 224, 90, 0.85)';
          ctx.shadowBlur = 22;
        }

        if (p.useStroke && p.strokeW > 0) {
          ctx.save();
          ctx.globalAlpha *= p.outlineAlpha;
          ctx.lineWidth = p.strokeW;
          ctx.strokeStyle = p.outlineColor;
          for (var i = 0; i < p.lines.length; i++) {
            ctx.strokeText(p.lines[i], xMid, startY + i * p.lineH);
          }
          ctx.shadowBlur = 0;
          ctx.lineWidth = Math.max(3, Math.min(10, p.strokeW * 0.45));
          ctx.strokeStyle = '#D97706';
          for (var j = 0; j < p.lines.length; j++) {
            ctx.strokeText(p.lines[j], xMid, startY + j * p.lineH);
          }
          ctx.restore();
        }

        ctx.shadowBlur = 0;
        var hasCustomText = s.color_text && !/^#(FFFDF5|FFFFFF)$/i.test(String(s.color_text).trim());
        var fillGrad = ctx.createLinearGradient(0, startY - p.fontSize * 0.6, 0, startY + (p.lines.length - 0.3) * p.lineH);
        if (hasCustomText) {
          fillGrad.addColorStop(0, '#FFFFFF');
          fillGrad.addColorStop(0.5, p.textColor);
          fillGrad.addColorStop(1, p.highColor);
        } else {
          fillGrad.addColorStop(0, '#FFFFFF');
          fillGrad.addColorStop(0.45, '#FFF7B2');
          fillGrad.addColorStop(1, '#FFE047');
        }
        ctx.fillStyle = fillGrad;
        for (var k = 0; k < p.lines.length; k++) {
          ctx.fillText(p.lines[k], xMid, startY + k * p.lineH);
        }
        ctx.restore();
      }

      // 2. Curl-Noise Golden Stardust Particles (Enter swirl, Hold micro-peel, Wind exit)
      if (!isStaticHold && pts.length > 0) {
        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        for (var pi = 0; pi < pts.length; pi++) {
          var pt = pts[pi];
          var pEnter = clamp01(enterRaw * 1.48 - pt.normX * 0.48);
          var pExit = exitDur > 0 ? clamp01(exitRaw * 1.55 - pt.normX * 0.55) : 0;

          if (pEnter >= 1 && pExit <= 0) {
            if (pi % 15 !== 0) continue;
            var microLife = (p.localT * 1.15 + pt.seed) % 1;
            var mpx = pt.tx + Math.sin(p.localT * 3 + pt.seed) * 14 * microLife;
            var mpy = pt.ty - microLife * 42;
            var ma = Math.sin(microLife * Math.PI) * 0.72;
            if (ma > 0.02) {
              ctx.fillStyle = 'rgba(255, 245, 180, ' + ma.toFixed(3) + ')';
              ctx.beginPath();
              ctx.arc(mpx, mpy, pt.size * 0.85, 0, Math.PI * 2);
              ctx.fill();
            }
            continue;
          }

          var isExiting = pExit > 0;
          var scatter = isExiting ? Math.pow(pExit, 1.65) : Math.pow(1 - pEnter, 2.2);
          var swirlAngle = pt.seed + scatter * 4.8 * (isExiting ? 1 : -1);
          var windX = isExiting ? scatter * (240 + pt.rx * 130) : -scatter * (220 + pt.rx * 140);
          var windY = isExiting
            ? -scatter * (135 + Math.abs(pt.ry) * 120) + Math.sin(swirlAngle) * 48 * scatter
            : scatter * (pt.ry * 160) + Math.cos(swirlAngle) * 52 * scatter;
          var alpha = isExiting
            ? Math.max(0, (1 - pExit * 1.05) * 1.15)
            : Math.max(0, Math.sin(pEnter * Math.PI) * 1.25 + (1 - pEnter) * 0.6);
          if (alpha <= 0.02) continue;

          var r = pt.size * (0.7 + scatter * 1.45);
          if (pt.colorIdx === 0) {
            ctx.fillStyle = 'rgba(255, 255, 245, ' + Math.min(1, alpha).toFixed(3) + ')';
          } else if (pt.colorIdx === 1) {
            ctx.fillStyle = 'rgba(255, 232, 77, ' + Math.min(1, alpha * 0.95).toFixed(3) + ')';
          } else {
            ctx.fillStyle = 'rgba(255, 178, 36, ' + Math.min(1, alpha * 0.88).toFixed(3) + ')';
          }
          ctx.beginPath();
          ctx.arc(pt.tx + windX, pt.ty + windY, r, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      }
      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 2: extruded_3d_gold (12-Layer 3D Metallic Extrusion + Specular Gleam)
    // ─────────────────────────────────────────────────────────────────────
    function renderExtruded3dGold(ctx, s, p, isStaticHold, currentTime) {
      var grid = layoutWordGrid(ctx, p, 4);
      var exitP = computeFadeExit(s, p, 0.22, isStaticHold);
      var activeIdx = findActiveWordIdx(p.words, currentTime, p.segEnd);

      var extPalette = ['#F59E0B', '#C8192E', '#8E1022'];
      if (typeof s.extrude_3d_colors === 'string' && s.extrude_3d_colors.indexOf(',') !== -1) {
        var parts = s.extrude_3d_colors.split(',').map(function (c) { return c.trim(); }).filter(Boolean);
        if (parts.length >= 3 && !parts.some(isNearBlackColor)) extPalette = parts;
      }

      var baseFaceColor = (s.color_text && !/^#(FFFDF5|FFFFFF)$/i.test(String(s.color_text).trim()))
        ? s.color_text
        : '#FFE84D';
      var gleamNorm = isStaticHold ? -1 : ((p.localT % 1.8) / 1.8);
      var gleamXCenter = lerp(gleamNorm, -grid.maxRowW * 0.65, grid.maxRowW * 0.65);

      ctx.save();
      ctx.translate(p.cx, p.cy + (isStaticHold ? 0 : -exitP * 28));
      if (s.rotation) ctx.rotate((Number(s.rotation) || 0) * Math.PI / 180);
      var exitScale = isStaticHold ? 1 : (1 - exitP * 0.08);
      ctx.scale(exitScale, exitScale);
      applySafeRowStageScale(ctx, p, grid.maxRowW * 0.5 + 14 + (p.strokeW || 0) * 0.5);
      ctx.globalAlpha *= p.globalAlpha * (1 - exitP);

      drawOptionalUserBox(ctx, s, p, grid.maxRowW, p.lines.length * p.lineH);

      ctx.font = p.fontStr;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.miterLimit = 2;
      applyCtxLetterSpacing(ctx, p.letterSpacing);

      for (var i = 0; i < grid.allWords.length; i++) {
        var wd = grid.allWords[i];
        var sp = isStaticHold ? 1 : evalSpring(p.localT - wd.idx * 0.06, { damping: 12, stiffness: 175, mass: 0.8 });
        var wAlpha = isStaticHold ? 1 : clamp01(sp * 2.2);
        if (wAlpha <= 0.01) continue;

        var scaleYFlip = isStaticHold ? 1 : lerp(clamp01(sp), 0.25, 1.0);
        var scaleWord = isStaticHold ? 1 : (0.84 + 0.16 * sp);
        var ty = isStaticHold ? 0 : ((1 - sp) * 44 + Math.sin(currentTime * 3.2 + wd.idx * 0.5) * 2.5);
        var xAnchor = wd.cxRel + p.letterSpacing * 0.5;
        var yAnchor = wd.cyRel + ty;
        var isSpoken = p.highlightEnabled && wd.idx === activeIdx;

        ctx.save();
        ctx.globalAlpha *= wAlpha;
        drawDynamicActivePill(ctx, s, wd.cxRel, yAnchor, wd.w, p.fontSize, scaleWord);

        ctx.translate(xAnchor, yAnchor);
        ctx.scale(scaleWord, scaleWord * scaleYFlip);
        if (!isStaticHold && sp < 0.99) {
          ctx.transform(1, (1 - sp) * 0.08, 0, 1, 0, 0);
        }

        // 12-Layer cascading 3D metallic crimson-gold extrusion (ZERO pure black!)
        for (var step = 12; step >= 1; step--) {
          var dx = step * 0.85;
          var dy = step * 1.35;
          var col = step <= 3 ? extPalette[0] : (step <= 7 ? extPalette[1] : extPalette[2]);
          ctx.save();
          if (step === 12 && !s._ambient_text_final_pass) {
            ctx.shadowColor = 'rgba(185, 28, 28, 0.52)';
            ctx.shadowBlur = 16;
            ctx.shadowOffsetY = 6;
          }
          if (p.useStroke && p.strokeW > 0) {
            ctx.lineWidth = Math.max(8, p.strokeW * 0.85);
            ctx.strokeStyle = p.outlineColor;
            ctx.strokeText(wd.word, dx, dy);
          }
          ctx.shadowBlur = 0;
          ctx.shadowOffsetY = 0;
          ctx.fillStyle = col;
          ctx.fillText(wd.word, dx, dy);
          ctx.restore();
        }

        // Crisp front stroke + #FFFDF5 rim
        if (p.useStroke && p.strokeW > 0) {
          ctx.save();
          ctx.globalAlpha *= p.outlineAlpha;
          ctx.lineWidth = p.strokeW;
          ctx.strokeStyle = p.outlineColor;
          ctx.strokeText(wd.word, 0, 0);
          ctx.restore();
        }
        ctx.lineWidth = 3;
        ctx.strokeStyle = '#FFFDF5';
        ctx.strokeText(wd.word, 0, 0);

        // Luminous gold foil face + continuous 45° white specular gleam
        var faceFill = baseFaceColor;
        if (isSpoken) {
          faceFill = p.highColor;
        } else if (!isStaticHold) {
          var gHalf = Math.max(48, wd.w * 0.65);
          var gOff = gleamXCenter - wd.cxRel;
          if (Math.abs(gOff) < wd.w + 180) {
            var grad = ctx.createLinearGradient(gOff - gHalf, -p.fontSize * 0.5, gOff + gHalf, p.fontSize * 0.5);
            grad.addColorStop(0, baseFaceColor);
            grad.addColorStop(0.38, baseFaceColor);
            grad.addColorStop(0.5, '#FFFFFF');
            grad.addColorStop(0.62, baseFaceColor);
            grad.addColorStop(1, baseFaceColor);
            faceFill = grad;
          }
        }
        if (!s._ambient_text_final_pass) {
          ctx.shadowColor = 'rgba(255, 232, 77, 0.78)';
          ctx.shadowBlur = 16;
        }
        ctx.fillStyle = faceFill;
        ctx.fillText(wd.word, 0, 0);
        ctx.restore();
      }
      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 3: saber_light_trace (AE Saber Laser Outline Trace -> Burst Fill)
    // ─────────────────────────────────────────────────────────────────────
    function renderSaberLightTrace(ctx, s, p, isStaticHold) {
      var exitP = computeFadeExit(s, p, 0.24, isStaticHold);
      var traceDur = Math.max(0.38, Number(s.anim_in_duration) || 0.58);
      var dashP = isStaticHold ? 1 : cubicBezierY(clamp01(p.localT / traceDur), 0.22, 1, 0.36, 1);
      var fillOp = isStaticHold ? 1 : easeOutCubic(clamp01((p.localT - 0.34) / 0.28));
      var popWave = isStaticHold ? 0 : Math.sin(clamp01((p.localT - 0.34) / 0.38) * Math.PI) * 0.055;
      var blockScale = (1 + popWave) * (1 - exitP * 0.08);

      var shieldWEst = p.useStroke ? Math.max(12, p.strokeW || 20) : 0;

      ctx.save();
      ctx.translate(p.cx, p.cy);
      if (s.rotation) ctx.rotate((Number(s.rotation) || 0) * Math.PI / 180);
      ctx.scale(blockScale, blockScale);
      applySafeRowStageScale(ctx, p, p.maxLineW * 0.5 * blockScale + shieldWEst * 0.5 + 6);
      ctx.globalAlpha *= p.globalAlpha * (1 - exitP);

      drawOptionalUserBox(ctx, s, p, p.maxLineW, p.lines.length * p.lineH);

      ctx.font = p.fontStr;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.miterLimit = 2;
      applyCtxLetterSpacing(ctx, p.letterSpacing);

      var startY = -((p.lines.length - 1) * p.lineH) / 2;
      var xMid = p.letterSpacing * 0.5;
      var shieldColor = resolveSafeOutlineColor(s, '#991124');
      var shieldW = p.useStroke ? Math.max(12, p.strokeW || 20) : 0;

      for (var li = 0; li < p.lines.length; li++) {
        var ln = p.lines[li];
        var ly = startY + li * p.lineH;

        // 1. Crimson backing shield + Luminous white-gold gradient fill flash-in at 0.34..0.62s
        if (fillOp > 0.01) {
          ctx.save();
          ctx.globalAlpha *= fillOp;
          var fillGrad = ctx.createLinearGradient(0, ly - p.fontSize * 0.5, 0, ly + p.fontSize * 0.5);
          fillGrad.addColorStop(0, '#FFFFFF');
          fillGrad.addColorStop(0.55, '#FFF7C2');
          fillGrad.addColorStop(1, '#FFE047');
          drawStrokeBeforeFill(ctx, ln, xMid, ly, p, shieldColor, shieldW, fillGrad);
          ctx.restore();
        }

        // 2. Multi-stage AE Saber optical glow perimeter trace via setLineDash
        // Canvas resets dash phase per glyph subpath (~3.8 * fontSize perimeter per glyph)
        var perimEst = Math.max(220, Math.round(p.fontSize * 3.8));
        var dashOffset = (1 - dashP) * perimEst;
        ctx.save();
        ctx._vkDisableSyntheticBold = true;
        ctx.setLineDash([perimEst, perimEst]);
        ctx.lineDashOffset = dashOffset;

        // Stage A: Wide warm amber aura
        ctx.strokeStyle = '#F59E0B';
        ctx.lineWidth = 10;
        if (!s._ambient_text_final_pass) {
          ctx.shadowColor = '#F59E0B';
          ctx.shadowBlur = 22;
        }
        ctx.strokeText(ln, xMid, ly);

        // Stage B: Mid bright plasma beam
        ctx.strokeStyle = '#FFE84D';
        ctx.lineWidth = 5.5;
        if (!s._ambient_text_final_pass) {
          ctx.shadowColor = '#FFE84D';
          ctx.shadowBlur = 11;
        }
        ctx.strokeText(ln, xMid, ly);

        // Stage C: Hot white laser core
        ctx.strokeStyle = '#FFFFFF';
        ctx.lineWidth = 2.2;
        ctx.shadowBlur = 0;
        ctx.globalAlpha *= 0.92;
        ctx.strokeText(ln, xMid, ly);

        ctx.setLineDash([]);
        ctx.restore();
      }
      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 4: liquid_molten_gold (Flowing Multi-Stop Diagonal Metallic Gold)
    // ─────────────────────────────────────────────────────────────────────
    function renderLiquidMoltenGold(ctx, s, p, isStaticHold, currentTime) {
      var enter = isStaticHold ? 1 : evalSpring(p.localT, { damping: 12, stiffness: 165, mass: 0.85 });
      var exitP = computeFadeExit(s, p, 0.22, isStaticHold);
      var scale = isStaticHold ? 1 : (0.76 + 0.24 * enter) * (1 - exitP * 0.1);
      var ty = isStaticHold ? 0 : (1 - enter) * 36;
      var alpha = isStaticHold ? 1 : clamp01(enter * 2) * (1 - exitP);

      var outerWEst = p.useStroke ? Math.max(14, p.strokeW || 22) : 0;

      ctx.save();
      ctx.translate(p.cx, p.cy + ty);
      if (s.rotation) ctx.rotate((Number(s.rotation) || 0) * Math.PI / 180);
      ctx.scale(scale, scale);
      applySafeRowStageScale(ctx, p, p.maxLineW * 0.5 * scale + outerWEst * 0.5 + 6);
      ctx.globalAlpha *= p.globalAlpha * alpha;

      drawOptionalUserBox(ctx, s, p, p.maxLineW, p.lines.length * p.lineH);

      ctx.font = p.fontStr;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.miterLimit = 2;
      applyCtxLetterSpacing(ctx, p.letterSpacing);

      var startY = -((p.lines.length - 1) * p.lineH) / 2;
      var xMid = p.letterSpacing * 0.5;
      var outerRim = resolveSafeOutlineColor(s, '#991124');
      var outerW = p.useStroke ? Math.max(14, p.strokeW || 22) : 0;
      var innerGoldW = p.useStroke ? Math.max(4, Math.round(outerW * 0.32)) : 0;
      var flowShift = isStaticHold ? 0 : Math.sin(currentTime * 2.2) * Math.max(140, p.maxLineW * 0.32);
      var flowShiftY = isStaticHold ? 0 : Math.cos(currentTime * 1.7) * 28;

      for (var li = 0; li < p.lines.length; li++) {
        var ln = p.lines[li];
        var ly = startY + li * p.lineH;
        var span = Math.max(220, measureTextVisualWidth(ctx, ln, p.letterSpacing) * 0.58);

        if (p.useStroke && outerW > 0) {
          ctx.save();
          ctx.globalAlpha *= p.outlineAlpha;
          if (!s._ambient_text_final_pass) {
            ctx.shadowColor = 'rgba(245, 158, 11, 0.78)';
            ctx.shadowBlur = 14 + (isStaticHold ? 0 : Math.sin(currentTime * 3.4) * 4);
          }
          ctx.lineWidth = outerW;
          ctx.strokeStyle = outerRim;
          ctx.strokeText(ln, xMid, ly);

          ctx.shadowBlur = 0;
          ctx.lineWidth = innerGoldW;
          ctx.strokeStyle = '#FFE84D';
          ctx.strokeText(ln, xMid, ly);
          ctx.restore();
        }

        // Animated multi-stop diagonal metallic molten-gold gradient
        var grad = ctx.createLinearGradient(
          -span + flowShift,
          ly - p.fontSize * 0.55 + flowShiftY,
          span + flowShift,
          ly + p.fontSize * 0.55 - flowShiftY
        );
        grad.addColorStop(0.00, '#FFF7B2');
        grad.addColorStop(0.20, '#FFE84D');
        grad.addColorStop(0.38, '#FBBF24');
        grad.addColorStop(0.52, '#FFFFFF');
        grad.addColorStop(0.72, '#D97706');
        grad.addColorStop(1.00, '#FBBF24');

        ctx.fillStyle = grad;
        ctx.fillText(ln, xMid, ly);
      }
      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 5: magnetic_wave_karaoke (Neighbor-Push Physics + Shockwave Sparks)
    // ─────────────────────────────────────────────────────────────────────
    function renderMagneticWaveKaraoke(ctx, s, p, isStaticHold, currentTime) {
      var grid = layoutWordGrid(ctx, p, 12);
      var exitP = computeFadeExit(s, p, 0.18, isStaticHold);
      var activeIdx = findActiveWordIdx(p.words, currentTime, p.segEnd);
      var activeWord = activeIdx >= 0 ? grid.allWords[activeIdx] : null;
      var activePop = (activeWord && !isStaticHold)
        ? evalSpring(currentTime - activeWord.start, { damping: 12, stiffness: 200, mass: 0.7 })
        : (isStaticHold ? 0.5 : 0);

      // Adapt horizontal repulsion smoothly so wide scaled words never collide
      var activeHalfExpand = activeWord ? activeWord.w * 0.10 : 0;
      var basePush = Math.max(16, Math.round(activeHalfExpand * 0.8));
      var magWorstHalf = grid.maxRowW * 0.5 + (p.strokeW || 0) * 0.5 + 6;
      for (var mwi = 0; mwi < grid.allWords.length; mwi++) {
        var mwd = grid.allWords[mwi];
        var mMaxSc = (p.highlightEnabled && mwd.idx === activeIdx) ? (isStaticHold ? 1.10 : 1.20) : 1.0;
        var mEdge = Math.abs(mwd.cxRel) + (isStaticHold ? 0 : basePush * activePop) + mwd.w * 0.5 * mMaxSc + (p.strokeW || 0) * 0.5 + 6;
        if (mEdge > magWorstHalf) magWorstHalf = mEdge;
      }

      ctx.save();
      ctx.translate(p.cx, p.cy);
      if (s.rotation) ctx.rotate((Number(s.rotation) || 0) * Math.PI / 180);
      applySafeRowStageScale(ctx, p, magWorstHalf);
      ctx.globalAlpha *= p.globalAlpha * (1 - exitP);

      drawOptionalUserBox(ctx, s, p, grid.maxRowW + 36, p.lines.length * p.lineH);

      ctx.font = p.fontStr;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.miterLimit = 2;
      applyCtxLetterSpacing(ctx, p.letterSpacing);

      for (var i = 0; i < grid.allWords.length; i++) {
        var wd = grid.allWords[i];
        var isSpoken = p.highlightEnabled && wd.idx === activeIdx;
        var enterSp = isStaticHold ? 1 : evalSpring(p.localT - wd.idx * 0.045, { damping: 12, stiffness: 210, mass: 0.7 });
        var wAlpha = isStaticHold ? 1 : clamp01(enterSp * 2.5);
        if (wAlpha <= 0.01) continue;

        var popSp = isSpoken
          ? (isStaticHold ? 0.45 : evalSpring(currentTime - wd.start, { damping: 10, stiffness: 230, mass: 0.65 }))
          : 0;

        var magPushX = 0;
        var magTilt = 0;
        if (!isStaticHold && activeWord && wd.lineIdx === activeWord.lineIdx) {
          var delta = wd.idx - activeIdx;
          var sign = delta > 0 ? 1 : (delta < 0 ? -1 : 0);
          if (Math.abs(delta) === 1) {
            magPushX = sign * basePush * activePop;
            magTilt = sign * 2.2 * activePop * (Math.PI / 180);
          } else if (Math.abs(delta) === 2) {
            magPushX = sign * Math.round(basePush * 0.375) * activePop;
          }
        }

        var sc = isStaticHold ? (isSpoken ? 1.10 : 1) : ((0.72 + 0.28 * enterSp) * (1 + popSp * 0.20));
        var ty = isStaticHold ? (isSpoken ? -6 : 0) : ((1 - enterSp) * 26 - popSp * 12);
        var drawX = wd.cxRel + magPushX;
        var drawY = wd.cyRel + ty;

        // Expanding golden shockwave ring + 8 (or 12 sacred) radial micro-sparks
        if (isSpoken && !isStaticHold) {
          var sparkDt = currentTime - wd.start;
          if (sparkDt >= 0 && sparkDt < 0.45) {
            var spFrac = sparkDt / 0.45;
            var ringR = 22 + spFrac * 95;
            var sparkCount = wd.isSacred ? 12 : 8;
            ctx.save();
            ctx.globalAlpha *= (1 - spFrac) * 0.85;
            ctx.strokeStyle = '#FFE84D';
            ctx.lineWidth = Math.max(1, 5 * (1 - spFrac));
            ctx.beginPath();
            ctx.arc(drawX, drawY, ringR, 0, Math.PI * 2);
            ctx.stroke();

            ctx.fillStyle = '#FFF7B2';
            for (var si = 0; si < sparkCount; si++) {
              var ang = (si / sparkCount) * Math.PI * 2;
              var dist = 28 + spFrac * 92;
              var sx = drawX + Math.cos(ang) * dist;
              var sy = drawY + Math.sin(ang) * dist * 0.72;
              ctx.beginPath();
              ctx.arc(sx, sy, 4.5 * (1 - spFrac) + 1, 0, Math.PI * 2);
              ctx.fill();
            }
            ctx.restore();
          }
        }

        ctx.save();
        ctx.globalAlpha *= wAlpha;
        drawDynamicActivePill(ctx, s, drawX, drawY, wd.w, p.fontSize, sc);

        if (s.char_by_char_pop === true) {
          // Grapheme-by-grapheme sequential elastic zoom pop (Vietnamese & Khmer Coeng-safe)
          var ltG = typeof globalThis !== 'undefined' ? globalThis.ReelsLocaleText : null;
          var segGraphemes = (ltG && typeof ltG.splitGraphemes === 'function')
            ? ltG.splitGraphemes(wd.word)
            : ((typeof Intl !== 'undefined' && typeof Intl.Segmenter === 'function')
                ? Array.from(new Intl.Segmenter('vi', { granularity: 'grapheme' }).segment(wd.word), function (g) { return g.segment; })
                : Array.from(wd.word));
          var gCount = Math.max(1, segGraphemes.length);
          var wDurChar = Math.max(0.14, wd.end - wd.start);
          var wProgChar = isStaticHold ? 0.45 : clamp01((currentTime - wd.start) / wDurChar);
          var baseCharWidths = segGraphemes.map(function (ch) { return measureTextVisualWidth(ctx, ch, 0) + p.letterSpacing; });
          var charMetas = [];
          var totalDynamicW = 0;
          for (var ci = 0; ci < gCount; ci++) {
            var cScale = 1.0;
            var cLift = 0;
            var isActiveChar = false;
            if (isSpoken) {
              var cCenterProg = (ci + 0.5) / gCount;
              var distP = Math.abs(wProgChar - cCenterProg) * gCount;
              if (distP < 1.25) {
                var bell = Math.cos((distP / 1.25) * (Math.PI * 0.5));
                bell = bell * bell;
                cScale = 1.0 + 0.46 * bell;
                cLift = -12 * bell;
                if (distP < 0.62) isActiveChar = true;
              }
            } else if (!isStaticHold && currentTime < wd.start) {
              cScale = 0.90 + 0.10 * enterSp;
            }
            var effW = baseCharWidths[ci] * (1 + (cScale - 1) * 0.65);
            totalDynamicW += effW;
            charMetas.push({ idx: ci, ch: segGraphemes[ci], effW: effW, cScale: cScale, cLift: cLift, isActiveChar: isActiveChar });
          }

          var curCharX = drawX - totalDynamicW * 0.5;
          for (var cm = 0; cm < charMetas.length; cm++) {
            charMetas[cm].cx = curCharX + charMetas[cm].effW * 0.5;
            curCharX += charMetas[cm].effW;
          }
          // Paint inactive chars first, then zoomed active chars on top so thick rounded strokes never occlude!
          var zChars = charMetas.slice().sort(function (a, b) {
            return a.cScale - b.cScale;
          });

          // Pass A: Unified rounded white sticker strokes + warm golden glow
          if (p.useStroke && p.strokeW > 0) {
            for (var zs = 0; zs < zChars.length; zs++) {
              var cs = zChars[zs];
              ctx.save();
              ctx.translate(cs.cx, drawY + cs.cLift);
              ctx.scale(cs.cScale, cs.cScale);
              ctx.globalAlpha *= p.outlineAlpha;
              if (!s._ambient_text_final_pass) {
                ctx.shadowColor = hexWithAlpha(p.shadowColor || '#FFE600', cs.isActiveChar ? 0.96 : 0.78);
                ctx.shadowBlur = cs.isActiveChar ? 32 : 20;
                ctx.shadowOffsetY = 2;
              }
              ctx.lineWidth = p.strokeW;
              ctx.strokeStyle = p.outlineColor;
              ctx.strokeText(cs.ch, 0, 0);
              ctx.restore();
            }
          }
          // Pass B: Crisp rounded character fills on top
          for (var zf = 0; zf < zChars.length; zf++) {
            var cf = zChars[zf];
            ctx.save();
            ctx.translate(cf.cx, drawY + cf.cLift);
            ctx.scale(cf.cScale, cf.cScale);
            ctx.fillStyle = cf.isActiveChar ? p.highColor : p.textColor;
            ctx.fillText(cf.ch, 0, 0);
            ctx.restore();
          }
          ctx.restore();
          continue;
        }

        ctx.translate(drawX + p.letterSpacing * 0.5, drawY);
        if (magTilt !== 0) ctx.rotate(magTilt);
        ctx.scale(sc, sc);

        // Outer crimson stroke + golden glow
        if (p.useStroke && p.strokeW > 0) {
          ctx.save();
          ctx.globalAlpha *= p.outlineAlpha;
          if (!s._ambient_text_final_pass) {
            ctx.shadowColor = isSpoken ? 'rgba(255, 224, 70, 0.92)' : 'rgba(153, 17, 36, 0.55)';
            ctx.shadowBlur = isSpoken ? 24 : 14;
            ctx.shadowOffsetY = isSpoken ? 4 : 5;
          }
          ctx.lineWidth = isSpoken ? Math.max(p.strokeW, 16) : p.strokeW;
          ctx.strokeStyle = isSpoken && p.outlineColor === '#8E1022' ? '#B91C1C' : p.outlineColor;
          ctx.strokeText(wd.word, 0, 0);

          // Thin inner golden rim
          ctx.shadowBlur = 0;
          ctx.shadowOffsetY = 0;
          ctx.lineWidth = isSpoken ? 4 : 2.5;
          ctx.strokeStyle = isSpoken ? '#FFE84D' : '#FFF5B8';
          ctx.strokeText(wd.word, 0, 0);
          ctx.restore();
        }

        ctx.fillStyle = isSpoken ? p.highColor : (wd.isSacred ? '#FFF5A8' : p.textColor);
        ctx.fillText(wd.word, 0, 0);
        ctx.restore();
      }
      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 6: gold_foil_emboss_card (Ivory-Cream 3D Gold Bevel Plaque + Red-Gold Pill)
    // ─────────────────────────────────────────────────────────────────────
    function renderGoldFoilEmbossCard(ctx, s, p, isStaticHold, currentTime, videoW) {
      var maxPlaqueW = Math.min(videoW - 76, 976);
      var padX = Number.isFinite(Number(s.box_padding_x)) ? Number(s.box_padding_x) : 34;
      var padTop = Math.max(22, Number.isFinite(Number(s.box_padding_y)) ? Number(s.box_padding_y) : 22);
      var padBottom = padTop + 8;

      var grid = layoutWordGrid(ctx, p, 8);
      var activeIdx = findActiveWordIdx(p.words, currentTime, p.segEnd);
      var showPillSetting = s.dynamic_box !== false;
      var gfActiveWord = activeIdx >= 0 ? grid.allWords[activeIdx] : null;
      var gfEnter = gfActiveWord ? (isStaticHold ? 1 : evalSpring(p.localT - gfActiveWord.idx * 0.04, { damping: 14, stiffness: 200, mass: 0.72 })) : 1;
      var gfPop = gfActiveWord ? (isStaticHold ? 0.55 : evalSpring(currentTime - gfActiveWord.start, { damping: 10, stiffness: 225, mass: 0.65 })) : 0;
      var gfActiveSc = gfActiveWord ? (isStaticHold ? 1.06 : (lerp(clamp01(gfEnter), 0.88, 1) * (1 + gfPop * 0.10))) : 1;
      var gfBreath = (showPillSetting ? 14 : 4) * (isStaticHold ? 0.55 : clamp01(gfPop));
      var gfPushHalf = applyActiveWordPushForLine(grid, activeIdx, gfActiveSc, gfBreath, p);
      var effGridMaxW = grid.maxRowW + gfPushHalf * 2;
      var innerMaxW = Math.max(160, maxPlaqueW - padX * 2 - 24);
      var contentFit = effGridMaxW > innerMaxW && effGridMaxW > 0 ? (innerMaxW / effGridMaxW) : 1;
      var totalLinesH = (p.lines.length - 1) * p.lineH + p.fontSize * 1.25;
      var cardW = Math.min(maxPlaqueW, Math.max(effGridMaxW * contentFit + padX * 2 + 24, 240));
      var cardH = totalLinesH + padTop + padBottom;
      var cardRad = Number.isFinite(Number(s.box_radius)) ? Math.max(0, Number(s.box_radius)) : 28;

      var enterSp = isStaticHold ? 1 : evalSpring(p.localT, { damping: 14, stiffness: 200, mass: 0.72 });
      var exitP = computeFadeExit(s, p, 0.16, isStaticHold);
      var stageY = isStaticHold ? 0 : lerp(enterSp, 18, 0) - exitP * 8;
      var stageOp = isStaticHold ? 1 : (clamp01(enterSp * 2.5) * (1 - exitP * 0.4));

      var showCard = s.use_box !== false;
      var cardAlpha = Number.isFinite(Number(s.opacity_bg)) ? clamp01(Number(s.opacity_bg) / 255) : 0.95;
      var rawBg = s.color_bg ? String(s.color_bg).trim() : '';
      var hasCustomBg = Boolean(rawBg && s.bg_color && String(s.bg_color).trim().toUpperCase() === rawBg.toUpperCase() && rawBg.toUpperCase() !== '#FFF8E1');

      ctx.save();
      ctx.translate(p.cx, p.cy + stageY);
      if (s.rotation) ctx.rotate((Number(s.rotation) || 0) * Math.PI / 180);
      ctx.globalAlpha *= p.globalAlpha * stageOp;

      if (showCard) {
        var left = -cardW / 2;
        var top = -cardH / 2;

        // 3D bottom amber bevel lip (8px #D97706) + warm crimson drop shadow (NO black!)
        ctx.save();
        ctx.globalAlpha *= cardAlpha;
        if (!s._ambient_text_final_pass) {
          ctx.shadowColor = 'rgba(185, 28, 28, 0.34)';
          ctx.shadowBlur = 30;
          ctx.shadowOffsetY = 12;
        }
        ctx.fillStyle = '#D97706';
        drawRoundRectPath(ctx, left, top + 8, cardW, cardH, cardRad);
        ctx.fill();
        ctx.restore();

        // Ivory-cream card body gradient (#FFFDF2 -> #FFF3CA)
        ctx.save();
        ctx.globalAlpha *= cardAlpha;
        if (hasCustomBg) {
          ctx.fillStyle = rawBg;
        } else {
          var cardGrad = ctx.createLinearGradient(0, top, 0, top + cardH);
          cardGrad.addColorStop(0, '#FFFDF2');
          cardGrad.addColorStop(1, '#FFF3CA');
          ctx.fillStyle = cardGrad;
        }
        drawRoundRectPath(ctx, left, top, cardW, cardH, cardRad);
        ctx.fill();

        // Clipped 45° diagonal white-gold sheen sweep
        ctx.save();
        ctx.clip();
        var sweepCycle = isStaticHold ? 0.32 : ((p.localT % 2.2) / 2.2);
        var sweepProg = clamp01((sweepCycle - 0.1) / 0.45);
        if (sweepProg > 0 && sweepProg < 1) {
          var sx = lerp(sweepProg, left - 220, left + cardW + 220);
          ctx.save();
          ctx.translate(sx, 0);
          ctx.rotate((45 * Math.PI) / 180);
          var sg = ctx.createLinearGradient(-70, 0, 70, 0);
          sg.addColorStop(0, 'rgba(255,255,255,0)');
          sg.addColorStop(0.5, 'rgba(255,252,220,0.75)');
          sg.addColorStop(1, 'rgba(255,255,255,0)');
          ctx.fillStyle = sg;
          ctx.fillRect(-70, -cardH * 2, 140, cardH * 4);
          ctx.restore();
        }
        ctx.restore();

        // 4.5px solid #F59E0B border
        ctx.lineWidth = 4.5;
        ctx.strokeStyle = '#F59E0B';
        drawRoundRectPath(ctx, left, top, cardW, cardH, cardRad);
        ctx.stroke();

        // Subtle inner gold hairline frame
        if (cardW > 24 && cardH > 24) {
          ctx.lineWidth = 1.5;
          ctx.strokeStyle = 'rgba(245, 158, 11, 0.35)';
          drawRoundRectPath(ctx, left + 7, top + 7, cardW - 14, cardH - 14, Math.max(4, cardRad - 6));
          ctx.stroke();
        }
        ctx.restore();
      }

      if (contentFit < 0.999) {
        ctx.scale(contentFit, contentFit);
      }

      // Render words + bouncing red-gold active capsule
      ctx.font = p.fontStr;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.miterLimit = 2;
      applyCtxLetterSpacing(ctx, p.letterSpacing);

      var showPillSettingGf = showPillSetting;
      var defaultWordColor = showCard ? ((s.color_text && s.color_text !== '#FFFFFF') ? s.color_text : '#A81326') : '#FFFDF5';
      var activeTextColor = (s.color_high && s.color_high !== '#FFD700') ? s.color_high : '#FFE84D';
      var pillRadBase = Number.isFinite(Number(s.dynamic_radius)) ? Number(s.dynamic_radius) : 18;

      for (var i = 0; i < grid.allWords.length; i++) {
        var wd = grid.allWords[i];
        var isSpoken = p.highlightEnabled && wd.idx === activeIdx;
        var isPast = p.highlightEnabled && currentTime >= wd.end;
        var wEnter = isStaticHold ? 1 : evalSpring(p.localT - wd.idx * 0.04, { damping: 14, stiffness: 200, mass: 0.72 });
        var popSp = isSpoken
          ? (isStaticHold ? 0.55 : evalSpring(currentTime - wd.start, { damping: 10, stiffness: 225, mass: 0.65 }))
          : 0;

        var wScale = isStaticHold ? (isSpoken ? 1.06 : 1) : (lerp(clamp01(wEnter), 0.88, 1) * (1 + popSp * 0.10));
        var wDy = isStaticHold ? (isSpoken ? -2 : 0) : (lerp(clamp01(wEnter), 10, 0) - popSp * 4);
        var wAlpha = isStaticHold ? 1 : clamp01(wEnter * 2.5);
        if (wAlpha <= 0.01) continue;

        ctx.save();
        ctx.globalAlpha *= wAlpha;
        ctx.translate(wd.cxRel + (wd._pushX || 0), wd.cyRel + wDy);
        ctx.scale(wScale, wScale);

        if (isSpoken && showPillSettingGf) {
          var pw = wd.w + 32;
          var ph = (/[\u1000-\u109F]/.test(wd.word) ? p.fontSize * 1.46 : p.fontSize * 1.18) + 12;
          var pRad = Math.min(ph / 2, pillRadBase);

          ctx.save();
          if (!s._ambient_text_final_pass) {
            ctx.shadowColor = 'rgba(200, 25, 46, 0.45)';
            ctx.shadowBlur = 18;
            ctx.shadowOffsetY = 6;
          }
          var customPill = s.color_high_bg && !/^#(C8192E|FFD700)$/i.test(String(s.color_high_bg).trim());
          if (customPill) {
            ctx.fillStyle = s.color_high_bg;
          } else {
            var pGrad = ctx.createLinearGradient(-pw / 2, -ph / 2, pw / 2, ph / 2);
            pGrad.addColorStop(0, '#E11D38');
            pGrad.addColorStop(1, '#B91C1C');
            ctx.fillStyle = pGrad;
          }
          drawRoundRectPath(ctx, -pw / 2, -ph / 2, pw, ph, pRad);
          ctx.fill();

          ctx.shadowBlur = 0;
          ctx.shadowOffsetY = 0;
          ctx.lineWidth = 3;
          ctx.strokeStyle = '#FFE84D';
          drawRoundRectPath(ctx, -pw / 2 + 1.5, -ph / 2 + 1.5, pw - 3, ph - 3, Math.max(2, pRad - 1.5));
          ctx.stroke();
          ctx.restore();
        }

        // User-enabled optional outline or clean crisp emboss
        if (p.useStroke && p.strokeW > 0) {
          ctx.save();
          ctx.globalAlpha *= p.outlineAlpha;
          ctx.lineWidth = p.strokeW;
          ctx.strokeStyle = p.outlineColor;
          ctx.strokeText(wd.word, p.letterSpacing * 0.5, 0);
          ctx.restore();
        } else if (!s._ambient_text_final_pass) {
          ctx.shadowColor = (isSpoken && showPillSetting) ? 'rgba(136, 12, 30, 0.85)' : 'rgba(255, 255, 255, 0.95)';
          ctx.shadowBlur = (isSpoken && showPillSetting) ? 6 : 0;
          ctx.shadowOffsetY = 2;
        }

        ctx.fillStyle = isSpoken
          ? activeTextColor
          : (showCard ? (wd.isSacred ? '#C8192E' : (isPast ? '#991124' : defaultWordColor)) : defaultWordColor);
        ctx.fillText(wd.word, p.letterSpacing * 0.5, 0);
        ctx.restore();
      }
      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 7: motion_blur_whip_slam (5 Velocity Ghosts + Jelly Squash-Stretch)
    // ─────────────────────────────────────────────────────────────────────
    function renderMotionBlurWhipSlam(ctx, s, p, isStaticHold, currentTime) {
      var whipDur = Math.max(0.28, Number(s.anim_in_duration) || 0.34);
      var uWhip = isStaticHold ? 1 : clamp01(p.localT / whipDur);
      var whipEase = easeOutCubic(uWhip);
      var slamX = isStaticHold ? 0 : -(1 - whipEase) * 680;
      var exitP = computeFadeExit(s, p, 0.20, isStaticHold);

      var squashX = 1;
      var squashY = 1;
      var slamImpactStart = Math.max(0.22, whipDur - 0.04);
      if (!isStaticHold && p.localT >= slamImpactStart && p.localT <= slamImpactStart + 0.28) {
        var wp = (p.localT - slamImpactStart) / 0.28;
        var osc = Math.sin(wp * Math.PI * 2.5) * (1 - wp);
        squashX = 1 + osc * 0.16;
        squashY = 1 / Math.max(0.75, squashX);
      }

      var grid = layoutWordGrid(ctx, p, 4);
      var activeIdx = findActiveWordIdx(p.words, currentTime, p.segEnd);

      ctx.save();
      ctx.translate(p.cx + slamX, p.cy);
      if (s.rotation) ctx.rotate((Number(s.rotation) || 0) * Math.PI / 180);
      ctx.scale(squashX, squashY);
      applySafeRowStageScale(ctx, p, grid.maxRowW * 0.5 + (p.strokeW || 0) * 0.5 + 8);
      ctx.globalAlpha *= p.globalAlpha * (1 - exitP);

      drawOptionalUserBox(ctx, s, p, grid.maxRowW, p.lines.length * p.lineH);

      ctx.font = p.fontStr;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.miterLimit = 2;
      applyCtxLetterSpacing(ctx, p.letterSpacing);

      // 5 trailing translucent motion-blur ghost passes during high-speed whip
      if (!isStaticHold && p.localT < whipDur) {
        var fadeEnv = Math.max(0.18, 1 - uWhip);
        for (var g = 5; g >= 1; g--) {
          var gAlpha = Math.max(0.06, 0.44 - (g - 1) * 0.075) * fadeEnv;
          var gDx = -g * 36;
          ctx.save();
          ctx.globalAlpha *= gAlpha;
          if ('filter' in ctx) {
            ctx.filter = 'blur(' + (g * 2.2).toFixed(1) + 'px)';
          }
          ctx.lineWidth = Math.max(4, p.strokeW * 0.65);
          ctx.strokeStyle = '#F59E0B';
          ctx.fillStyle = p.highColor;
          for (var li = 0; li < grid.lineLayouts.length; li++) {
            var ln = grid.lineLayouts[li];
            ctx.strokeText(ln.text, gDx + p.letterSpacing * 0.5, ln.yRel);
            ctx.fillText(ln.text, gDx + p.letterSpacing * 0.5, ln.yRel);
          }
          ctx.restore();
        }
      }

      // Main impact crisp terracotta-outlined karaoke text
      for (var wi = 0; wi < grid.allWords.length; wi++) {
        var wd = grid.allWords[wi];
        var isSpoken = p.highlightEnabled && wd.idx === activeIdx;
        ctx.save();
        drawDynamicActivePill(ctx, s, wd.cxRel, wd.cyRel, wd.w, p.fontSize, 1);
        if (!s._ambient_text_final_pass) {
          ctx.shadowColor = 'rgba(251, 191, 36, 0.72)';
          ctx.shadowBlur = isSpoken ? 22 : 12;
          ctx.shadowOffsetY = 4;
        }
        drawStrokeBeforeFill(
          ctx,
          wd.word,
          wd.cxRel + p.letterSpacing * 0.5,
          wd.cyRel,
          p,
          p.outlineColor,
          p.strokeW,
          isSpoken ? p.highColor : p.textColor
        );
        ctx.restore();
      }
      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 8: underline_brush_draw (Royal Marian Blue + Dual Brush + 12 Halo Rays)
    // ─────────────────────────────────────────────────────────────────────
    function renderUnderlineBrushDraw(ctx, s, p, isStaticHold, currentTime) {
      var grid = layoutWordGrid(ctx, p, 4);
      var exitP = computeFadeExit(s, p, 0.18, isStaticHold);
      var activeIdx = findActiveWordIdx(p.words, currentTime, p.segEnd);
      var isRoyalDefault = p.outlineColor.toUpperCase() === '#1D4ED8';
      var ubActiveWord = activeIdx >= 0 ? grid.allWords[activeIdx] : null;
      var ubActivePop = (ubActiveWord && !isStaticHold)
        ? evalSpring(currentTime - ubActiveWord.start, { damping: 12, stiffness: 215, mass: 0.7 })
        : 0;
      var ubActiveSc = (ubActiveWord && !isStaticHold) ? (1 + ubActivePop * 0.09) : 1;
      var ubBreath = Math.max(4, Math.round((p.strokeW || 0) * 0.35)) * clamp01(ubActivePop);
      var ubPushHalf = applyActiveWordPushForLine(grid, activeIdx, ubActiveSc, ubBreath, p);

      ctx.save();
      ctx.translate(p.cx, p.cy);
      if (s.rotation) ctx.rotate((Number(s.rotation) || 0) * Math.PI / 180);
      applySafeRowStageScale(ctx, p, Math.max(grid.maxRowW * 0.5 * 1.12, grid.maxRowW * 0.5 + ubPushHalf * 1.05) + (p.strokeW || 0) * 0.5 + 8);
      ctx.globalAlpha *= p.globalAlpha * (1 - exitP);

      drawOptionalUserBox(ctx, s, p, grid.maxRowW + ubPushHalf * 2, p.lines.length * p.lineH);

      ctx.font = p.fontStr;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.miterLimit = 2;
      applyCtxLetterSpacing(ctx, p.letterSpacing);

      // 1. 12 slowly rotating golden halo rays BEHIND sacred or active words
      for (var ri = 0; ri < grid.allWords.length; ri++) {
        var rwd = grid.allWords[ri];
        var isAct = rwd.idx === activeIdx;
        if (!rwd.isSacred && !isAct) continue;

        var rayRot = isStaticHold ? 0.25 : (currentTime * 0.85 + rwd.idx * 0.35);
        var rInner = Math.max(16, p.fontSize * 0.26);
        var rOuter = Math.max(58, p.fontSize * 0.96);

        ctx.save();
        ctx.translate(rwd.cxRel + (rwd._pushX || 0), rwd.cyRel);
        ctx.rotate(rayRot);
        var haloR = Math.max(66, p.fontSize * 1.15);
        var hGrad = ctx.createRadialGradient(0, 0, 6, 0, 0, haloR);
        hGrad.addColorStop(0, isAct ? 'rgba(255, 232, 77, 0.52)' : 'rgba(255, 232, 77, 0.34)');
        hGrad.addColorStop(0.55, isAct ? 'rgba(245, 158, 11, 0.24)' : 'rgba(245, 158, 11, 0.14)');
        hGrad.addColorStop(1, 'rgba(245, 158, 11, 0)');
        ctx.fillStyle = hGrad;
        ctx.beginPath();
        ctx.arc(0, 0, haloR, 0, Math.PI * 2);
        ctx.fill();

        ctx.globalAlpha *= isAct ? 0.88 : 0.62;
        ctx.lineCap = 'round';
        // Warm amber backing halo stroke + crisp bright gold ray core so rays shine on daylight photos
        for (var pass = 0; pass < 2; pass++) {
          ctx.strokeStyle = pass === 0 ? '#D97706' : '#FFF7B2';
          ctx.lineWidth = pass === 0 ? Math.max(5.5, p.fontSize * 0.08) : Math.max(2.6, p.fontSize * 0.038);
          for (var k = 0; k < 12; k++) {
            var ang = (k / 12) * Math.PI * 2;
            ctx.beginPath();
            ctx.moveTo(Math.cos(ang) * rInner, Math.sin(ang) * rInner);
            ctx.lineTo(Math.cos(ang) * rOuter, Math.sin(ang) * rOuter);
            ctx.stroke();
          }
        }
        ctx.restore();
      }

      // 2. Render words + progressive rounded dual-tone fluorescent underline brush
      for (var wi = 0; wi < grid.allWords.length; wi++) {
        var wd = grid.allWords[wi];
        var isRawSpoken = wd.idx === activeIdx;
        var isRawPast = currentTime >= wd.end;
        var isSpoken = p.highlightEnabled && isRawSpoken;
        var popSp = isRawSpoken
          ? (isStaticHold ? 0 : evalSpring(currentTime - wd.start, { damping: 12, stiffness: 215, mass: 0.7 }))
          : 0;
        var sc = isRawSpoken && !isStaticHold ? (1 + popSp * 0.09) : 1;
        var dy = isRawSpoken && !isStaticHold ? (-popSp * 4) : 0;

        var wDrawX = wd.cxRel + (wd._pushX || 0);
        ctx.save();
        drawDynamicActivePill(ctx, s, wDrawX, wd.cyRel + dy, wd.w, p.fontSize, sc);
        ctx.translate(wDrawX, wd.cyRel + dy);
        ctx.scale(sc, sc);

        if (!s._ambient_text_final_pass) {
          ctx.shadowColor = isSpoken ? 'rgba(255, 232, 77, 0.78)' : 'rgba(96, 165, 250, 0.65)';
          ctx.shadowBlur = isSpoken ? 20 : 12;
          ctx.shadowOffsetY = 3;
        }
        drawStrokeBeforeFill(
          ctx,
          wd.word,
          p.letterSpacing * 0.5,
          0,
          p,
          p.outlineColor,
          p.strokeW,
          isSpoken ? p.highColor : p.textColor
        );

        // Dual-tone rounded fluorescent underline brush cleanly below Vietnamese underdots
        if (isRawSpoken || isRawPast) {
          var wDur = Math.max(0.14, Math.min(0.28, (wd.end - wd.start) * 0.8));
          var uProg = (isRawPast || isStaticHold) ? 1 : easeOutCubic(clamp01((currentTime - wd.start) / wDur));
          var barW = Math.max(6, wd.w * uProg);
          var barH = Math.max(6, Math.round(p.fontSize * 0.105));
          var barY = p.fontSize * 0.54;
          var barX = -wd.w / 2;

          ctx.shadowBlur = 0;
          ctx.shadowOffsetY = 0;
          var bGrad = ctx.createLinearGradient(barX, barY, barX + Math.max(8, wd.w), barY);
          bGrad.addColorStop(0, '#FFE84D');
          bGrad.addColorStop(1, isRoyalDefault ? '#60A5FA' : '#E11D38');
          ctx.fillStyle = bGrad;
          drawRoundRectPath(ctx, barX, barY, barW, barH, barH / 2);
          ctx.fill();
        }
        ctx.restore();
      }
      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 9: sticker_word_zoom (Scalloped Double Die-Cut Sticker + Spring Word Zoom)
    // ─────────────────────────────────────────────────────────────────────
    /**
     * Render word-by-word elastic zooming subtitles inside a continuous dual-rim
     * die-cut scalloped sticker silhouette (golden outer contour + white inner rim).
     */
    function renderStickerWordZoom(ctx, s, p, isStaticHold, currentTime, videoW) {
      var grid = layoutWordGrid(ctx, p, 14);
      var exitP = computeFadeExit(s, p, 0.18, isStaticHold);
      var activeIdx = findActiveWordIdx(p.words, currentTime, p.segEnd);
      var springCfg = { damping: 11, stiffness: 240, mass: 0.65 };

      var outerColor = (s.sticker_outer_color && !isNearBlackColor(s.sticker_outer_color))
        ? String(s.sticker_outer_color).trim()
        : (p.outlineColor || '#FFC800');
      var outerW = Number(s.sticker_outer_width) > 0
        ? Number(s.sticker_outer_width)
        : Math.max(32, Math.round(p.fontSize * 0.40));
      var innerColor = (s.sticker_inner_color && !isNearBlackColor(s.sticker_inner_color))
        ? String(s.sticker_inner_color).trim()
        : '#FFFFFF';
      var innerW = Number(s.sticker_inner_width) > 0
        ? Number(s.sticker_inner_width)
        : Math.max(14, Math.round(p.fontSize * 0.17));

      // Compute smooth spring scale and gentle vertical lift per word
      for (var i = 0; i < grid.allWords.length; i++) {
        var wd = grid.allWords[i];
        var boost = 0;
        if (isStaticHold) {
          boost = (wd.idx === activeIdx) ? 1.0 : 0;
        } else if (wd.idx === activeIdx) {
          boost = Math.max(0, evalSpring(currentTime - wd.start, springCfg));
        } else if (currentTime > wd.end && currentTime - wd.end < 0.18) {
          var endBoost = Math.max(0, evalSpring(Math.max(0.04, wd.end - wd.start), springCfg));
          var settle = easeOutCubic((currentTime - wd.end) / 0.18);
          boost = endBoost * (1 - settle);
        }
        wd.boost = boost;
        wd.sc = 1 + 0.28 * boost;
        wd.dy = -5 * boost;
        wd.isActiveWord = wd.idx === activeIdx;
      }

      // Live centered horizontal reflow per line so zooming words push neighbors cleanly
      ctx.font = p.fontStr;
      applyCtxLetterSpacing(ctx, p.letterSpacing);
      var rawSpaceW = ctx.measureText(' ').width;
      // Keep inter-word gap tight enough for outerW to fuse into one continuous sticker contour
      var wordGap = Math.max(14, rawSpaceW + Math.round(p.fontSize * 0.02));
      var maxVisualLineW = Math.max(240, videoW - 76 - outerW);

      var positioned = [];
      for (var li = 0; li < grid.lineLayouts.length; li++) {
        var ln = grid.lineLayouts[li];
        var items = ln.items;
        var rowW = 0;
        for (var ri = 0; ri < items.length; ri++) {
          rowW += items[ri].w * items[ri].sc + (ri < items.length - 1 ? wordGap : 0);
        }
        var lineScale = (rowW > maxVisualLineW && rowW > 0) ? (maxVisualLineW / rowW) : 1;
        var xCur = -rowW * 0.5;
        for (var rj = 0; rj < items.length; rj++) {
          var item = items[rj];
          var scaledW = item.w * item.sc;
          item.drawX = (xCur + scaledW * 0.5) * lineScale;
          item.drawY = ln.yRel + item.dy * lineScale;
          item.drawScale = item.sc * lineScale;
          xCur += scaledW + wordGap;
          positioned.push(item);
        }
      }

      // Paint inactive words before active word inside Pass 2 & 3 so enlarged glyphs stay crisp
      var zOrdered = positioned.slice().sort(function (a, b) {
        if (a.isActiveWord !== b.isActiveWord) return a.isActiveWord ? 1 : -1;
        return a.idx - b.idx;
      });

      var enterAlpha = isStaticHold ? 1 : lerp(clamp01(p.localT / 0.06), 0.35, 1);

      var stickerWorstHalf = grid.maxRowW * 0.5 + outerW * 0.5 + 6;
      for (var swi = 0; swi < positioned.length; swi++) {
        var swItem = positioned[swi];
        var swEdge = Math.abs(swItem.drawX) + (swItem.w * swItem.drawScale) * 0.5 + outerW * 0.5 + 6;
        if (swEdge > stickerWorstHalf) stickerWorstHalf = swEdge;
      }

      ctx.save();
      ctx.translate(p.cx, p.cy);
      if (s.rotation) ctx.rotate((Number(s.rotation) || 0) * Math.PI / 180);
      applySafeRowStageScale(ctx, p, stickerWorstHalf);
      ctx.globalAlpha *= p.globalAlpha * enterAlpha * (1 - exitP);

      drawOptionalUserBox(ctx, s, p, grid.maxRowW + outerW, p.lines.length * p.lineH);

      ctx.font = p.fontStr;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      ctx.miterLimit = 2;
      applyCtxLetterSpacing(ctx, p.letterSpacing);

      var halfLs = p.letterSpacing * 0.5;
      var shOp = Number.isFinite(Number(s.opacity_shadow)) ? clamp01(Number(s.opacity_shadow) / 255) : 0.45;
      var shColor = s.color_shadow ? hexWithAlpha(p.shadowColor, shOp) : 'rgba(92, 62, 0, 0.45)';
      var shBlur = Number.isFinite(Number(s.shadow_blur)) ? Number(s.shadow_blur) : 14;
      var shOffX = Number(s.shadow_offset_x) || 0;
      var shOffY = Number.isFinite(Number(s.shadow_offset_y)) ? Number(s.shadow_offset_y) : 6;
      var wantShadow = !s._ambient_text_final_pass && shOp > 0.01 && shBlur > 0;

      // Pass 0 (optional): Shockwave echo contour ring + 6-step vertical directional entry blur
      var useShockwave = s.shockwave_ring === true;
      var useVertBlur = s.vertical_blur_enter === true;
      if (useVertBlur && !isStaticHold) {
        for (var pv = 0; pv < positioned.length; pv++) {
          var wv = positioned[pv];
          var vDt = currentTime - wv.start;
          if (vDt >= 0 && vDt < 0.06) {
            var vFrac = 1 - clamp01(vDt / 0.06);
            var smearSpan = Math.max(24, p.fontSize * 0.42) * vFrac;
            var vSteps = [-1.0, -0.66, -0.33, 0.33, 0.66, 1.0];
            for (var vs = 0; vs < vSteps.length; vs++) {
              var st = vSteps[vs];
              ctx.save();
              ctx.globalAlpha *= (1 - Math.abs(st) * 0.45) * 0.22 * vFrac;
              ctx.translate(wv.drawX, wv.drawY + st * smearSpan);
              ctx.scale(wv.drawScale, wv.drawScale);
              if (innerW > 0) {
                ctx.lineWidth = innerW;
                ctx.strokeStyle = innerColor;
                ctx.strokeText(wv.word, halfLs, 0);
              }
              ctx.fillStyle = wv.isActiveWord ? p.highColor : p.textColor;
              ctx.fillText(wv.word, halfLs, 0);
              ctx.restore();
            }
          }
        }
      }
      // Pass 0A (Reel 7 S-883): Semi-transparent enlarged & softly blurred ghost of the CURRENT text itself!
      if (s.ghost_echo_bg === true) {
        var ghostScaleBase = Number(s.ghost_echo_scale) > 1 ? Number(s.ghost_echo_scale) : 2.45;
        var ghostAlphaBase = Number.isFinite(Number(s.ghost_echo_alpha)) ? clamp01(Number(s.ghost_echo_alpha)) : 0.52;
        var ghostBlurPx = Number.isFinite(Number(s.ghost_echo_blur)) ? Math.max(3, Number(s.ghost_echo_blur)) : 7.5;
        var blurTaps = [
          [0, 0, 0.20],
          [-ghostBlurPx, 0, 0.11],
          [ghostBlurPx, 0, 0.11],
          [0, -ghostBlurPx, 0.11],
          [0, ghostBlurPx, 0.11],
          [-ghostBlurPx * 0.72, -ghostBlurPx * 0.72, 0.09],
          [ghostBlurPx * 0.72, -ghostBlurPx * 0.72, 0.09],
          [-ghostBlurPx * 0.72, ghostBlurPx * 0.72, 0.09],
          [ghostBlurPx * 0.72, ghostBlurPx * 0.72, 0.09],
        ];
        var ghostTargets = positioned.filter(function (it) { return it.isActiveWord; });
        if (ghostTargets.length === 0) ghostTargets = positioned;
        for (var pg = 0; pg < ghostTargets.length; pg++) {
          var wg = ghostTargets[pg];
          var gDt = isStaticHold ? 0.10 : Math.max(0, currentTime - wg.start);
          var gDur = Math.max(0.22, wg.end - wg.start);
          var gProg = clamp01(gDt / gDur);
          var gScale = ghostScaleBase * lerp(easeOutCubic(gProg), 0.86, 1.15);
          var gFade = isStaticHold ? 0.90 : lerp(gProg, 1.0, 0.55);
          var gTotalAlpha = ghostAlphaBase * gFade;
          if (gTotalAlpha > 0.01) {
            for (var bt = 0; bt < blurTaps.length; bt++) {
              var tap = blurTaps[bt];
              ctx.save();
              ctx.globalAlpha *= gTotalAlpha * tap[2];
              ctx.translate(wg.drawX * 0.22 + tap[0], wg.drawY + tap[1]);
              ctx.scale(gScale, gScale);
              if (outerW > 0) {
                ctx.lineWidth = Math.max(8, outerW * 0.62);
                ctx.strokeStyle = outerColor;
                ctx.strokeText(wg.word, halfLs, 0);
              }
              if (innerW > 0) {
                ctx.lineWidth = Math.max(4, innerW * 0.55);
                ctx.strokeStyle = innerColor;
                ctx.strokeText(wg.word, halfLs, 0);
              }
              ctx.fillStyle = p.textColor;
              ctx.fillText(wg.word, halfLs, 0);
              ctx.restore();
            }
          }
        }
      }
      if (useShockwave && !isStaticHold && s.ghost_echo_bg !== true) {
        var ringCol = (s.shockwave_ring_color && !isNearBlackColor(s.shockwave_ring_color))
          ? String(s.shockwave_ring_color).trim()
          : innerColor;
        for (var ps = 0; ps < positioned.length; ps++) {
          var ws = positioned[ps];
          var ringDt = currentTime - ws.start;
          if (ringDt >= 0 && ringDt <= 0.22) {
            var uRing = clamp01(ringDt / 0.22);
            var rEase = easeOutCubic(uRing);
            var rScale = ws.drawScale * lerp(rEase, 1.0, 1.38);
            var rAlpha = lerp(rEase, 0.65, 0);
            if (rAlpha > 0.01) {
              ctx.save();
              ctx.globalAlpha *= rAlpha * p.outlineAlpha;
              ctx.translate(ws.drawX, ws.drawY);
              ctx.scale(rScale, rScale);
              ctx.lineWidth = Math.max(5, Math.round(innerW * 0.65));
              ctx.strokeStyle = ringCol;
              ctx.strokeText(ws.word, halfLs, 0);
              ctx.restore();
            }
          }
        }
      }

      // Pass 1: Unified thick golden-yellow outer scalloped contour (+ clean overpaint over inter-word shadow)
      if (outerW > 0 && p.outlineAlpha > 0.01) {
        var outerPasses = (wantShadow && p.outlineAlpha >= 0.99) ? 2 : 1;
        for (var op = 0; op < outerPasses; op++) {
          var applySh = wantShadow && op === 0;
          for (var p1 = 0; p1 < positioned.length; p1++) {
            var w1 = positioned[p1];
            ctx.save();
            ctx.globalAlpha *= p.outlineAlpha;
            ctx.translate(w1.drawX, w1.drawY);
            ctx.scale(w1.drawScale, w1.drawScale);
            if (applySh) {
              ctx.shadowColor = shColor;
              ctx.shadowBlur = shBlur;
              ctx.shadowOffsetX = shOffX;
              ctx.shadowOffsetY = shOffY;
            }
            ctx.lineWidth = outerW;
            ctx.strokeStyle = outerColor;
            ctx.strokeText(w1.word, halfLs, 0);
            ctx.restore();
          }
        }
      }

      // Pass 2: Crisp pure-white inner die-cut contour across all words (shadow cleared)
      ctx.shadowBlur = 0;
      ctx.shadowOffsetX = 0;
      ctx.shadowOffsetY = 0;
      if (innerW > 0 && p.outlineAlpha > 0.01) {
        for (var p2 = 0; p2 < zOrdered.length; p2++) {
          var w2 = zOrdered[p2];
          ctx.save();
          ctx.globalAlpha *= p.outlineAlpha;
          ctx.translate(w2.drawX, w2.drawY);
          ctx.scale(w2.drawScale, w2.drawScale);
          ctx.lineWidth = innerW;
          ctx.strokeStyle = innerColor;
          ctx.strokeText(w2.word, halfLs, 0);
          ctx.restore();
        }
      }

      // Pass 3: Juicy emerald green fill (vertical sheen for unhighlighted & luminous pop for active word)
      var useDefaultTextGrad = !s.color_text || String(s.color_text).trim().toUpperCase() === '#0B8226';
      var useDefaultHighGrad = !s.color_high || String(s.color_high).trim().toUpperCase() === '#14A834';
      for (var p3 = 0; p3 < zOrdered.length; p3++) {
        var w3 = zOrdered[p3];
        var isSpoken = p.highlightEnabled && w3.isActiveWord;
        ctx.save();
        ctx.translate(w3.drawX, w3.drawY);
        ctx.scale(w3.drawScale, w3.drawScale);
        if (isSpoken) {
          if (useDefaultHighGrad) {
            var hg = ctx.createLinearGradient(0, -p.fontSize * 0.52, 0, p.fontSize * 0.48);
            hg.addColorStop(0, '#18B83C');
            hg.addColorStop(1, '#0E9129');
            ctx.fillStyle = hg;
          } else {
            ctx.fillStyle = p.highColor;
          }
        } else if (useDefaultTextGrad) {
          var tg = ctx.createLinearGradient(0, -p.fontSize * 0.52, 0, p.fontSize * 0.48);
          tg.addColorStop(0, '#129E32');
          tg.addColorStop(0.55, '#0B8226');
          tg.addColorStop(1, '#07691D');
          ctx.fillStyle = tg;
        } else {
          ctx.fillStyle = p.textColor;
        }
        ctx.fillText(w3.word, halfLs, 0);
        ctx.restore();
      }

      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 10: aura_cloud_glow (Feathered Elliptical Backlight Mist + Optional L->R Curtain Wipe)
    // ─────────────────────────────────────────────────────────────────────
    var _auraWipeOffscreen = null;
    function renderAuraCloudGlow(ctx, s, p, isStaticHold, videoW, videoH) {
      var cloudCol1 = (s.aura_cloud_color && String(s.aura_cloud_color).trim()) || '#9333EA';
      var cloudCol2 = (s.aura_cloud_color2 && String(s.aura_cloud_color2).trim()) || (s.aura_cloud_color ? cloudCol1 : '#581C87');
      var cloudAlpha = Number.isFinite(Number(s.aura_cloud_alpha)) ? clamp01(Number(s.aura_cloud_alpha)) : 0.86;
      var scaleX = Number(s.aura_cloud_scale_x) > 0 ? Number(s.aura_cloud_scale_x) : 1.38;
      var scaleY = Number(s.aura_cloud_scale_y) > 0 ? Number(s.aura_cloud_scale_y) : 1.85;
      var wipeEnabled = s.aura_wipe_enabled === true;
      var wipeInDur = Math.min(Number(s.aura_wipe_in_dur) > 0 ? Number(s.aura_wipe_in_dur) : 0.46, p.totalDur * 0.38);
      var wipeOutDur = Math.min(Number(s.aura_wipe_dur) > 0 ? Number(s.aura_wipe_dur) : 0.62, p.totalDur * 0.42);

      var inDur = wipeEnabled ? 0.04 : Math.min((Number(s.aura_fade_in) > 0 ? Number(s.aura_fade_in) : 0.16), p.totalDur * 0.40);
      var outDur = (wipeEnabled || s.anim_out_type === 'none')
        ? 0
        : Math.min((Number(s.aura_fade_out) > 0 ? Number(s.aura_fade_out) : 0.16), p.totalDur * 0.40);
      var enterA = isStaticHold ? 1 : easeOutCubic(clamp01(p.localT / Math.max(0.02, inDur)));
      var exitA = (isStaticHold || outDur <= 0)
        ? 1
        : (1 - easeInCubic(clamp01((p.localT - (p.totalDur - outDur)) / Math.max(0.02, outDur))));
      var envAlpha = enterA * exitA;
      if (envAlpha <= 0.005) return;

      ctx.font = p.fontStr;
      applyCtxLetterSpacing(ctx, p.letterSpacing);

      var useAuraStroke = p.useStroke;
      var auraOutlineCol = p.outlineColor;
      var auraStrokeW = p.strokeW;

      var maxSafeHalfW = Math.max(160, Math.min(p.cx - 16, videoW - p.cx - 16));
      var maxSafeHalfH = Math.max(80, Math.min(p.cy - 16, videoH - p.cy - 16));
      var lineSpecs = [];
      var maxRx = 0;
      var maxRy = 0;
      var startY = -((p.lines.length - 1) * p.lineH) / 2;
      for (var li = 0; li < p.lines.length; li++) {
        var lw = Math.max(p.fontSize * 1.3, measureTextVisualWidth(ctx, p.lines[li], p.letterSpacing));
        var rx = Math.min(maxSafeHalfW, Math.max(p.fontSize * 1.5, (lw * 0.5 + p.fontSize * 0.42) * scaleX));
        var ry = Math.min(maxSafeHalfH, Math.max(p.fontSize * 0.85, p.fontSize * 0.52 * scaleY));
        maxRx = Math.max(maxRx, rx);
        maxRy = Math.max(maxRy, ry);
        lineSpecs.push({ text: p.lines[li], ly: startY + li * p.lineH, rx: rx, ry: ry });
      }

      function paintAuraContent(targetCtx) {
        drawOptionalUserBox(targetCtx, s, p, p.maxLineW, p.lines.length * p.lineH);

        for (var ci = 0; ci < lineSpecs.length; ci++) {
          var sp = lineSpecs[ci];
          targetCtx.save();
          targetCtx.translate(0, sp.ly);
          targetCtx.scale(sp.rx, sp.ry);
          var cg = targetCtx.createRadialGradient(0, 0, 0, 0, 0, 1);
          cg.addColorStop(0.00, hexWithAlpha(cloudCol1, cloudAlpha));
          cg.addColorStop(0.28, hexWithAlpha(cloudCol1, cloudAlpha * 0.88));
          cg.addColorStop(0.54, hexWithAlpha(cloudCol2, cloudAlpha * 0.58));
          cg.addColorStop(0.76, hexWithAlpha(cloudCol2, cloudAlpha * 0.24));
          cg.addColorStop(0.92, hexWithAlpha(cloudCol2, cloudAlpha * 0.06));
          cg.addColorStop(1.00, hexWithAlpha(cloudCol2, 0));
          targetCtx.fillStyle = cg;
          targetCtx.beginPath();
          targetCtx.arc(0, 0, 1, 0, Math.PI * 2);
          targetCtx.fill();
          targetCtx.restore();
        }

        targetCtx.font = p.fontStr;
        targetCtx.textAlign = 'center';
        targetCtx.textBaseline = 'middle';
        targetCtx.lineJoin = 'round';
        targetCtx.miterLimit = 2;
        applyCtxLetterSpacing(targetCtx, p.letterSpacing);

        var xMid = p.letterSpacing * 0.5;
        for (var ti = 0; ti < lineSpecs.length; ti++) {
          var lsp = lineSpecs[ti];
          targetCtx.save();
          if (!s._ambient_text_final_pass && !wipeEnabled) {
            targetCtx.shadowColor = hexWithAlpha(cloudCol1, 0.55);
            targetCtx.shadowBlur = 14;
          }
          if (useAuraStroke && auraStrokeW > 0) {
            targetCtx.save();
            targetCtx.globalAlpha *= p.outlineAlpha;
            targetCtx.lineWidth = auraStrokeW;
            targetCtx.strokeStyle = auraOutlineCol;
            targetCtx.strokeText(lsp.text, xMid, lsp.ly);
            targetCtx.restore();
          }
          targetCtx.shadowBlur = 0;
          targetCtx.fillStyle = p.textColor;
          targetCtx.fillText(lsp.text, xMid, lsp.ly);
          targetCtx.restore();
        }
      }

      ctx.save();
      ctx.translate(p.cx, p.cy);
      if (s.rotation) ctx.rotate((Number(s.rotation) || 0) * Math.PI / 180);
      ctx.globalAlpha *= p.globalAlpha * envAlpha;

      if (wipeEnabled) {
        var offW = Math.min(videoW + 64, Math.max(64, Math.ceil(maxRx * 2 + 64)));
        var offH = Math.min(videoH + 64, Math.max(64, Math.ceil((p.lines.length - 1) * p.lineH + maxRy * 2 + 64)));
        if (!_auraWipeOffscreen) _auraWipeOffscreen = createOffscreenCanvas(offW, offH);
        var off = _auraWipeOffscreen;
        if (off) {
          if (off.width !== offW || off.height !== offH) {
            off.width = offW;
            off.height = offH;
          }
          var octx = off.getContext('2d');
          if (octx) {
            octx.clearRect(0, 0, offW, offH);
            octx.save();
            octx.translate(offW * 0.5, offH * 0.5);
            paintAuraContent(octx);
            octx.restore();

            // Soft-feathered L->R mist reveal on entrance + L->R soft eraser wipe on exit (Reel 5 signature!)
            var featherW = Math.max(180, offW * 0.28);
            var inFrac = isStaticHold ? 1 : clamp01(p.localT / Math.max(0.04, wipeInDur));
            if (inFrac < 0.999) {
              octx.save();
              octx.globalCompositeOperation = 'destination-in';
              var inEase = cubicBezierY(inFrac, 0.22, 0.61, 0.36, 1.0);
              var revealFront = lerp(inEase, -featherW, offW + featherW * 0.15);
              var revGrad = octx.createLinearGradient(revealFront, 0, revealFront + featherW, 0);
              revGrad.addColorStop(0.0, 'rgba(255,255,255,1)');
              revGrad.addColorStop(0.55, 'rgba(255,255,255,0.45)');
              revGrad.addColorStop(1.0, 'rgba(255,255,255,0)');
              octx.fillStyle = revGrad;
              octx.fillRect(0, 0, offW, offH);
              octx.restore();
            }

            var wipeStart = p.totalDur - wipeOutDur;
            var wipeFrac = isStaticHold ? 0 : clamp01((p.localT - wipeStart) / Math.max(0.04, wipeOutDur));
            if (wipeFrac > 0.001) {
              octx.save();
              octx.globalCompositeOperation = 'destination-in';
              var wipeEase = cubicBezierY(wipeFrac, 0.32, 0.04, 0.24, 1.0);
              var eraseFront = lerp(wipeEase, -featherW, offW + 8);
              var maskGrad = octx.createLinearGradient(eraseFront, 0, eraseFront + featherW, 0);
              maskGrad.addColorStop(0.0, 'rgba(255,255,255,0)');
              maskGrad.addColorStop(0.48, 'rgba(255,255,255,0.42)');
              maskGrad.addColorStop(1.0, 'rgba(255,255,255,1)');
              octx.fillStyle = maskGrad;
              octx.fillRect(0, 0, offW, offH);
              octx.restore();
            }

            ctx.drawImage(off, -offW * 0.5, -offH * 0.5);
            ctx.restore();
            return;
          }
        }
      }

      paintAuraContent(ctx);
      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 11: neon_flip_bloom (True Mirror-Reverse scaleX -1 -> 0 -> +1 Flip + Instant Color Change!)
    // ─────────────────────────────────────────────────────────────────────
    function renderNeonFlipBloom(ctx, s, p, isStaticHold, currentTime, segIdx, videoW) {
      var rawCycle = parseColorList(s.neon_cycle_colors, ['#12F7C4', '#FFE44D', '#FF3B6B']);
      var cycleColors = rawCycle.map(function (c) {
        return isNearBlackColor(c) ? '#12F7C4' : c;
      }).filter(function (c) { return c.toUpperCase() !== '#FFFFFF'; });
      if (cycleColors.length === 0) cycleColors = ['#12F7C4', '#FFE44D', '#FF3B6B'];

      var preFlipColor = (s.neon_preflip_color && String(s.neon_preflip_color).trim()) || '#FFFFFF';
      var grid = layoutWordGrid(ctx, p, 14);
      var activeIdx = findActiveWordIdx(p.words, currentTime, p.segEnd);

      var soloMode = s.neon_solo_word === true;
      var renderWords = soloMode && activeIdx >= 0 && grid.allWords[activeIdx]
        ? [grid.allWords[activeIdx]]
        : grid.allWords;

      var flipOutDur = (s.anim_out_type === 'none') ? 0 : 0.14;
      var uOut = (isStaticHold || flipOutDur <= 0)
        ? 0
        : clamp01((p.localT - (p.totalDur - flipOutDur)) / flipOutDur);
      var segExitAlpha = 1 - easeInCubic(uOut);
      var segEnterAlpha = isStaticHold ? 1 : clamp01(p.localT / 0.03);
      if (segEnterAlpha * segExitAlpha <= 0.01) return;

      ctx.save();
      ctx.translate(p.cx, p.cy);
      if (s.rotation) ctx.rotate((Number(s.rotation) || 0) * Math.PI / 180);
      applySafeRowStageScale(ctx, p, grid.maxRowW * 0.5 * 1.10 + (p.strokeW || 0) * 0.5 + 10);
      ctx.globalAlpha *= p.globalAlpha * segEnterAlpha * segExitAlpha;

      if (!soloMode) {
        drawOptionalUserBox(ctx, s, p, Math.min(videoW - 64, grid.maxRowW + 24), p.lines.length * p.lineH);
      }

      ctx.font = p.fontStr;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      ctx.miterLimit = 2;
      applyCtxLetterSpacing(ctx, p.letterSpacing);

      var halfLs = p.letterSpacing * 0.5;
      var untouchedStroke = isUntouchedDefaultStroke(s);

      for (var wi = 0; wi < renderWords.length; wi++) {
        var wd = renderWords[wi];
        var isSpoken = wd.idx === activeIdx;
        var postColor = cycleColors[(Math.max(0, segIdx || 0) + wd.idx) % cycleColors.length] || '#12F7C4';

        var drawX = soloMode ? 0 : wd.cxRel;
        var drawY = soloMode ? 0 : wd.cyRel;

        // True 180-degree Y-axis mirror flip:
        // Before word flip midpoint: mirrored reversed glyph (scaleX < 0) in preFlipColor (#FFFFFF);
        // Crossing 90-deg edge (scaleX = 0): snaps to vibrant postColor (cyan / gold / coral) as it flips upright (scaleX > 0)!
        var wDur = Math.max(0.24, wd.end - wd.start);
        var flipWindow = Math.min(0.42, Math.max(0.24, wDur * 0.68));
        var wDt = currentTime - wd.start;
        var flipX = 1.0;
        var flippedToColor = true;
        var wordAlpha = 1;

        if (!isStaticHold) {
          if (wDt < 0) {
            // Waiting to flip: stay front-facing (never negative mirror-reversed scaleX)
            flipX = 0.96;
            flippedToColor = false;
            wordAlpha = 0.88;
          } else if (wDt < flipWindow) {
            var uFlip = clamp01(wDt / flipWindow);
            if (uFlip < 0.44) {
              // Phase 1: Front face folding edge-on (0.96 -> 0.08) in preFlipColor
              var p1 = easeInQuad(uFlip / 0.44);
              flipX = lerp(p1, 0.96, 0.08);
              flippedToColor = false;
            } else if (uFlip < 0.82) {
              // Phase 2: Crossed pivot! Snaps to vibrant new color & unfolds (+0.08 -> +1.10)
              var p2 = easeOutCubic((uFlip - 0.44) / 0.38);
              flipX = lerp(p2, 0.08, 1.10);
              flippedToColor = true;
            } else {
              // Phase 3: Crisp elastic settle (+1.10 -> +1.00)
              var p3 = easeOutCubic((uFlip - 0.82) / 0.18);
              flipX = lerp(p3, 1.10, 1.00);
              flippedToColor = true;
            }
          } else {
            flipX = 1.0;
            flippedToColor = true;
          }

          if (soloMode) {
            var wOut = Math.min(0.11, wDur * 0.28);
            if (wDt > wDur - wOut) {
              var wuOut = clamp01((wDt - (wDur - wOut)) / wOut);
              flipX *= lerp(easeInQuad(wuOut), 1.0, 0.12);
              wordAlpha *= (1 - easeInCubic(wuOut));
            }
          }
          flipX = Math.max(0.08, Math.abs(flipX));
        }

        if (wordAlpha <= 0.01) continue;

        var neonCol = flippedToColor ? postColor : preFlipColor;
        var isWhiteNeon = neonCol.toUpperCase() === '#FFFFFF';
        var tubeCol = isWhiteNeon ? '#BAE6FD' : neonCol;
        var activeScale = (isSpoken && !soloMode && !isStaticHold && flippedToColor) ? 1.06 : 1.0;

        ctx.save();
        ctx.globalAlpha *= wordAlpha;
        drawDynamicActivePill(ctx, s, drawX, drawY, wd.w, p.fontSize, activeScale);
        ctx.translate(drawX, drawY);
        ctx.scale(flipX * activeScale, activeScale);

        // Layer 1: Wide outer neon bloom
        ctx.save();
        ctx.globalAlpha *= 0.62;
        if (!s._ambient_text_final_pass) {
          ctx.shadowColor = neonCol;
          ctx.shadowBlur = isSpoken ? 34 : 26;
        }
        ctx.lineWidth = Math.max(10, Math.round(p.fontSize * 0.14));
        ctx.strokeStyle = hexWithAlpha(neonCol, 0.58);
        ctx.strokeText(wd.word, halfLs, 0);
        ctx.restore();

        // Layer 2: Crisp neon tube stroke + fill
        var midStrokeW = untouchedStroke ? Math.max(5, Math.round(p.fontSize * 0.065)) : Math.max(4, Math.min(12, p.strokeW || 5));
        var explicitStrokeCol = isWhiteNeon ? '#94A3B8' : hexWithAlpha(tubeCol, 0.92);
        ctx.save();
        if (!s._ambient_text_final_pass) {
          ctx.shadowColor = tubeCol;
          ctx.shadowBlur = isSpoken ? 16 : 10;
        }
        drawStrokeBeforeFill(ctx, wd.word, halfLs, 0, p, explicitStrokeCol, midStrokeW, neonCol);
        ctx.restore();

        // Layer 3: Incandescent bright core
        ctx.save();
        ctx.globalAlpha *= isWhiteNeon ? 0.92 : 0.28;
        ctx.fillStyle = '#FFFFFF';
        ctx.fillText(wd.word, halfLs, 0);
        ctx.restore();

        ctx.restore();
      }
      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 12: whip_streak_sticker V3 (True Optical Motion-Blur Ribbon + Weightless Per-Line Float + 6 Randomized Kinetic Entrances/Exits)
    // ─────────────────────────────────────────────────────────────────────
    function renderWhipStreakSticker(ctx, s, p, isStaticHold, currentTime, videoW, segIdx) {
      var gradCols = parseColorList(s.text_gradient_colors, ['#EE1146', '#8E0D2B', '#18040B']);
      var gradDir = String(s.text_gradient_direction || 'horizontal').toLowerCase();
      var stickerOutline = resolveSafeOutlineColor(s, '#FFFFFF');
      var untouchedStroke = isUntouchedDefaultStroke(s);
      var stickerStrokeW = p.useStroke ? (untouchedStroke ? 26 : Math.max(20, p.strokeW)) : 0;
      var glyphAspectX = Number(s.glyph_aspect_x) > 0 ? Number(s.glyph_aspect_x) : 1.0;

      // Support rapid phrase-chunk whipping when whip_chunk_words > 0
      var displayLines = p.lines;
      var localClock = p.localT;
      var localTotal = p.totalDur;
      var activeSeed = Number(segIdx) || 0;
      var chunkSize = Number(s.whip_chunk_words) || 0;
      if (chunkSize > 0 && p.words.length > chunkSize) {
        var chunks = [];
        for (var cw = 0; cw < p.words.length; cw += chunkSize) {
          var sub = p.words.slice(cw, cw + chunkSize);
          var subWordsRaw = sub.map(function (x) { return String(x.word || ''); });
          var ltWhip = typeof globalThis !== 'undefined' ? globalThis.ReelsLocaleText : null;
          var whipJoiner = (ltWhip && typeof ltWhip.getJoiner === 'function') ? ltWhip.getJoiner(subWordsRaw.join('')) : ' ';
          chunks.push({
            text: subWordsRaw.join(whipJoiner).trim(),
            start: sub[0].start,
            end: sub[sub.length - 1].end,
          });
        }
        var activeChunk = chunks[0];
        var activeChunkIdx = 0;
        for (var ci = 0; ci < chunks.length; ci++) {
          if (currentTime >= chunks[ci].start) { activeChunk = chunks[ci]; activeChunkIdx = ci; }
        }
        displayLines = [activeChunk.text];
        localClock = Math.max(0, currentTime - activeChunk.start);
        localTotal = Math.max(0.22, activeChunk.end - activeChunk.start);
        activeSeed = activeSeed * 13 + activeChunkIdx;
      }

      // Deterministic pseudo-random selector per segment (8 omni-directional high-impulse CapCut archetypes!)
      var h1 = Math.abs(Math.sin(activeSeed * 12.9898 + 78.233) * 43758.5453);
      var variant = Math.floor((h1 - Math.floor(h1)) * 8) % 8;
      var h2 = Math.abs(Math.sin(activeSeed * 39.346 + 11.135) * 24634.6345);
      var rNorm1 = (h2 - Math.floor(h2)) * 2 - 1;
      var h3 = Math.abs(Math.sin(activeSeed * 73.156 + 52.235) * 19283.4712);
      var rNorm2 = (h3 - Math.floor(h3)) * 2 - 1;

      // Energetic weightless floating drift while holding
      var floatDx = isStaticHold ? 0 : (Math.sin(currentTime * 2.8 + activeSeed * 2.1) * 10 + Math.cos(currentTime * 1.5 + activeSeed) * 5);
      var floatDy = isStaticHold ? 0 : (Math.cos(currentTime * 3.3 + activeSeed * 1.4) * 11 + Math.sin(currentTime * 1.7 + activeSeed * 2.7) * 5);
      var floatRot = isStaticHold ? 0 : (Math.sin(currentTime * 2.4 + activeSeed * 1.1) * 0.028);
      var floatScale = isStaticHold ? 1 : (1 + Math.sin(currentTime * 3.6 + activeSeed * 0.8) * 0.024);

      // Ultra-snappy Reel 1106 timing (lightning-fast impulse + crisp recoil!)
      var inDur = Math.min(0.13, localTotal * 0.28);
      var outDur = (s.anim_out_type === 'none') ? 0 : Math.min(0.105, localTotal * 0.24);

      var isEntering = !isStaticHold && localClock < inDur;
      var isExiting = !isStaticHold && !isEntering && outDur > 0 && localClock > (localTotal - outDur);

      var headDx = 0;
      var headDy = 0;
      var headScaleX = 1.0;
      var headScaleY = 1.0;
      var headRot = 0;
      var mainAlpha = 1;
      var blurPx = 0;
      var line2Alpha = 1;
      var line2Dy = 0;
      var line2Blur = 0;
      var tailWordSmear = 0;

      if (isEntering) {
        var uIn = clamp01(localClock / Math.max(0.01, inDur));
        var invU = 1 - uIn;
        var fastSnap = uIn < 0.68 ? (1 - Math.pow(1 - uIn / 0.68, 4.0)) : 1;
        var recoil = uIn >= 0.68 ? Math.sin(((uIn - 0.68) / 0.32) * Math.PI) : 0;

        if (variant === 0) {
          // 0: LEFT -> CENTER high-impulse whip slam with strong recoil (+26px -> 0)
          headDx = -(1 - fastSnap) * 360 + recoil * 26;
          headScaleX = 1 + Math.pow(invU, 1.8) * 2.1 - recoil * 0.10;
          headScaleY = 1 - Math.pow(invU, 1.8) * 0.16 + recoil * 0.08;
          blurPx = Math.pow(invU, 1.5) * 22;
          mainAlpha = clamp01(uIn * 4.2);
        } else if (variant === 1) {
          // 1: RIGHT -> CENTER high-impulse whip slam with recoil (-26px -> 0)
          headDx = (1 - fastSnap) * 360 - recoil * 26;
          headScaleX = 1 + Math.pow(invU, 1.8) * 2.1 - recoil * 0.10;
          headScaleY = 1 - Math.pow(invU, 1.8) * 0.16 + recoil * 0.08;
          blurPx = Math.pow(invU, 1.5) * 22;
          mainAlpha = clamp01(uIn * 4.2);
        } else if (variant === 2) {
          // 2: BOTTOM -> UP rocket punch with vertical stretch & top bounce!
          headDy = (1 - fastSnap) * 280 - recoil * 24;
          headScaleX = 1 - Math.pow(invU, 1.8) * 0.18 + recoil * 0.14;
          headScaleY = 1 + Math.pow(invU, 1.8) * 1.45 - recoil * 0.14;
          blurPx = Math.pow(invU, 1.5) * 18;
          mainAlpha = clamp01(uIn * 4.0);
        } else if (variant === 3) {
          // 3: TOP -> DOWN heavy hammer drop + squash rebound!
          headDy = -(1 - fastSnap) * 270 + recoil * 24;
          headScaleX = 1 - Math.pow(invU, 1.8) * 0.16 + recoil * 0.18;
          headScaleY = 1 + Math.pow(invU, 1.8) * 1.35 - recoil * 0.18;
          blurPx = Math.pow(invU, 1.5) * 18;
          mainAlpha = clamp01(uIn * 4.0);
        } else if (variant === 4) {
          // 4: DIAGONAL TOP-LEFT / BOTTOM-RIGHT rotational whip slam
          var dSign = rNorm1 >= 0 ? 1 : -1;
          headDx = -dSign * (1 - fastSnap) * 300 + dSign * recoil * 20;
          headDy = dSign * (1 - fastSnap) * 165 - dSign * recoil * 14;
          headRot = -dSign * (1 - fastSnap) * 0.30 + dSign * recoil * 0.05;
          headScaleX = 1 + Math.pow(invU, 1.7) * 1.65;
          headScaleY = 1 - Math.pow(invU, 1.8) * 0.10;
          blurPx = Math.pow(invU, 1.5) * 20;
          mainAlpha = clamp01(uIn * 3.8);
        } else if (variant === 5) {
          // 5: Z-AXIS CAMERA SLAM (huge 2.7x -> 0.90x -> 1.0x explosive zoom-in focus!)
          var zSc = lerp(fastSnap, 2.65, 1.0) - recoil * 0.11;
          headScaleX = zSc;
          headScaleY = zSc;
          headRot = (1 - fastSnap) * rNorm2 * 0.18;
          blurPx = Math.pow(invU, 1.4) * 22;
          mainAlpha = clamp01(uIn * 4.5);
        } else if (variant === 6) {
          // 6: CENTER VERTICAL LASER BEAM UNFOLD (thin red line -> snap wide!)
          headScaleX = lerp(fastSnap, 0.04, 1.0) + recoil * 0.14;
          headScaleY = lerp(fastSnap, 1.55, 1.0) - recoil * 0.10;
          blurPx = Math.pow(invU, 1.6) * 12;
          mainAlpha = clamp01(uIn * 5.0);
        } else {
          // 7: LINE-1 ELASTIC POP + LINE-2 STAGGERED MISTY RISE ("confianza / está")
          var popS = lerp(fastSnap, 0.45, 1.0) + recoil * 0.14;
          headScaleX = popS;
          headScaleY = popS;
          headRot = (1 - fastSnap) * -0.14;
          blurPx = Math.pow(invU, 1.6) * 12;
          mainAlpha = clamp01(uIn * 4.2);
        }
      }

      // Variant 7: Ultra-snappy staggered misty rise for 2nd line
      if (!isStaticHold && variant === 7 && displayLines.length >= 2) {
        var uL2 = clamp01((localClock - 0.08) / 0.14);
        line2Alpha = easeOutCubic(uL2);
        line2Dy = lerp(easeOutCubic(uL2), 34, 0);
        line2Blur = (1 - easeOutCubic(uL2)) * 12;
      }

      // Variant 1: Tail word smears out slightly early
      if (!isStaticHold && variant === 1 && localTotal > 0.42) {
        var tailStart = localTotal - outDur - 0.08;
        if (localClock > tailStart) {
          tailWordSmear = clamp01((localClock - tailStart) / 0.11);
        }
      }

      if (isExiting) {
        var uOut = clamp01((localClock - (localTotal - outDur)) / Math.max(0.01, outDur));
        var pOut = Math.pow(uOut, 1.75);
        // Exit direction intentionally differs from entrance for maximum kinetic contrast!
        var exitMode = (variant * 3 + 2) % 6;
        if (exitMode === 0) {
          // Whip out RIGHT
          headDx = pOut * 340;
          headScaleX = 1 + pOut * 2.4;
          headScaleY = 1 - pOut * 0.20;
          blurPx = Math.max(blurPx, Math.pow(uOut, 1.1) * 24);
          mainAlpha = Math.max(0, 1 - Math.pow(uOut, 1.45));
        } else if (exitMode === 1) {
          // Whip out LEFT
          headDx = -pOut * 340;
          headScaleX = 1 + pOut * 2.4;
          headScaleY = 1 - pOut * 0.20;
          blurPx = Math.max(blurPx, Math.pow(uOut, 1.1) * 24);
          mainAlpha = Math.max(0, 1 - Math.pow(uOut, 1.45));
        } else if (exitMode === 2) {
          // Rocket UP & stretch
          headDy = -pOut * 240;
          headScaleY = 1 + pOut * 1.5;
          headScaleX = 1 - pOut * 0.18;
          blurPx = Math.max(blurPx, Math.pow(uOut, 1.1) * 20);
          mainAlpha = Math.max(0, 1 - Math.pow(uOut, 1.4));
        } else if (exitMode === 3) {
          // Drop DOWN & blur
          headDy = pOut * 240;
          headScaleY = 1 + pOut * 1.4;
          headScaleX = 1 - pOut * 0.16;
          blurPx = Math.max(blurPx, Math.pow(uOut, 1.1) * 20);
          mainAlpha = Math.max(0, 1 - Math.pow(uOut, 1.4));
        } else if (exitMode === 4) {
          // Diagonal spin whip out
          var exSign = rNorm2 >= 0 ? 1 : -1;
          headDx = exSign * pOut * 280;
          headDy = -pOut * 130;
          headRot = exSign * pOut * 0.34;
          headScaleX = 1 + pOut * 1.9;
          blurPx = Math.max(blurPx, Math.pow(uOut, 1.1) * 22);
          mainAlpha = Math.max(0, 1 - Math.pow(uOut, 1.45));
        } else {
          // Explosive Z-zoom dissolve out
          var exSc = 1 + pOut * 1.65;
          headScaleX = exSc;
          headScaleY = exSc * 0.85;
          blurPx = Math.max(blurPx, Math.pow(uOut, 1.1) * 24);
          mainAlpha = Math.max(0, 1 - Math.pow(uOut, 1.35));
        }
      }

      if (mainAlpha <= 0.005) return;

      ctx.save();
      ctx.translate(p.cx + floatDx, p.cy + floatDy);
      ctx.rotate(((Number(s.rotation) || 0) * Math.PI / 180) + floatRot);
      ctx.scale(floatScale, floatScale);
      ctx.globalAlpha *= p.globalAlpha * mainAlpha;

      drawOptionalUserBox(ctx, s, p, Math.min(videoW - 64, p.maxLineW + stickerStrokeW), displayLines.length * p.lineH);

      ctx.font = p.fontStr;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      ctx.miterLimit = 2;
      applyCtxLetterSpacing(ctx, p.letterSpacing);

      var startY = -((displayLines.length - 1) * p.lineH) / 2;
      var xMid = p.letterSpacing * 0.5;
      var lineSpecs = displayLines.map(function (ln, idx) {
        var lw = Math.max(100, measureTextVisualWidth(ctx, ln, p.letterSpacing));
        var effLw = lw * glyphAspectX;
        var fitSc = effLw > (videoW - 96) ? (videoW - 96) / effLw : 1;
        return {
          text: ln,
          ly: startY + idx * p.lineH,
          lw: lw,
          fitSc: fitSc,
        };
      });

      function buildGradient(wHalf) {
        if (gradCols.length === 1) return gradCols[0];
        var grad;
        if (gradDir === 'vertical') {
          grad = ctx.createLinearGradient(0, -p.fontSize * 0.48, 0, p.fontSize * 0.48);
        } else if (gradDir === 'diagonal') {
          grad = ctx.createLinearGradient(-wHalf, -p.fontSize * 0.42, wHalf, p.fontSize * 0.42);
        } else {
          grad = ctx.createLinearGradient(-wHalf, 0, wHalf, 0);
        }
        for (var ci = 0; ci < gradCols.length; ci++) {
          grad.addColorStop(ci / (gradCols.length - 1), gradCols[ci]);
        }
        return grad;
      }

      function drawCleanStickerText(txt, cx, cy, lw, localBlur) {
        ctx.save();
        if (localBlur > 0.35 && 'filter' in ctx) {
          ctx.filter = 'blur(' + localBlur.toFixed(1) + 'px)';
        }
        // Layer 0: Prominent luminous white ambient aura glow behind the sticker (matches Reel 1106 bright white outer bloom!)
        if (!s._ambient_text_final_pass) {
          ctx.save();
          ctx.translate(cx, cy);
          var glowRx = Math.max(lw * 0.64 + 65, p.fontSize * 1.8);
          var glowRy = p.fontSize * 1.18;
          ctx.scale(1, glowRy / glowRx);
          var wg = ctx.createRadialGradient(0, 0, glowRx * 0.08, 0, 0, glowRx);
          wg.addColorStop(0, 'rgba(255, 255, 255, 0.66)');
          wg.addColorStop(0.45, 'rgba(255, 255, 255, 0.36)');
          wg.addColorStop(0.75, 'rgba(255, 255, 255, 0.11)');
          wg.addColorStop(1, 'rgba(255, 255, 255, 0)');
          ctx.fillStyle = wg;
          ctx.beginPath();
          ctx.arc(0, 0, glowRx, 0, Math.PI * 2);
          ctx.fill();
          ctx.restore();
        }
        // Layer 1: Dual-pass intense pure-white outer glow hugging the sticker edge
        if (stickerStrokeW > 0 && p.outlineAlpha > 0.01) {
          if (!s._ambient_text_final_pass) {
            ctx.save();
            ctx.shadowColor = 'rgba(255, 255, 255, 0.98)';
            ctx.shadowBlur = 42;
            ctx.lineWidth = stickerStrokeW + 4;
            ctx.strokeStyle = 'rgba(255, 255, 255, 0.92)';
            ctx.strokeText(txt, cx, cy);
            ctx.shadowBlur = 20;
            ctx.strokeText(txt, cx, cy);
            ctx.restore();
          }
          // Layer 2: Subtle dark elevation shadow underneath pure white sticker
          ctx.save();
          ctx.shadowColor = 'rgba(15, 5, 10, 0.38)';
          ctx.shadowBlur = 6;
          ctx.shadowOffsetX = 0;
          ctx.shadowOffsetY = 3;
          ctx.lineWidth = stickerStrokeW;
          ctx.strokeStyle = stickerOutline;
          ctx.strokeText(txt, cx, cy);
          ctx.restore();

          // Layer 3: Crisp solid pure-white sticker outline
          ctx.lineWidth = stickerStrokeW;
          ctx.strokeStyle = stickerOutline;
          ctx.strokeText(txt, cx, cy);
        }

        // Layer 4: Smooth Left-Bright-Magenta -> Right-Deep-Black-Burgundy fill
        ctx.fillStyle = buildGradient(lw * 0.5);
        ctx.fillText(txt, cx, cy);
        ctx.restore();
      }

      ctx.save();
      ctx.translate(headDx, headDy);
      if (headRot) ctx.rotate(headRot);
      ctx.scale(headScaleX, headScaleY);

      for (var li = 0; li < lineSpecs.length; li++) {
        var lsp = lineSpecs[li];
        var lAlpha = (li >= 1) ? line2Alpha : 1;
        var lDy = (li >= 1) ? line2Dy : 0;
        var lBlur = Math.max(blurPx, (li >= 1) ? line2Blur : 0);
        if (lAlpha <= 0.005) continue;

        // Per-line micro phase drift so 2-line captions feel organically weightless
        var perLineDx = isStaticHold ? 0 : Math.sin(currentTime * 2.1 + li * 1.9 + activeSeed) * 3.5;
        var perLineDy = isStaticHold ? 0 : Math.cos(currentTime * 2.4 + li * 1.5 + activeSeed) * 3.0;

        ctx.save();
        ctx.globalAlpha *= lAlpha;
        ctx.translate(perLineDx, lsp.ly + lDy + perLineDy);
        ctx.scale(lsp.fitSc * glyphAspectX, lsp.fitSc);

        // If tailWordSmear active on multi-word last line, smear only the last word horizontally!
        var wordsMeta = _splitAeWordsWithSpace(lsp.text);
        if (tailWordSmear > 0.02 && li === lineSpecs.length - 1 && wordsMeta.length >= 2) {
          var leadToks = wordsMeta.slice(0, wordsMeta.length - 1);
          var leadTxt = _joinAeTokenSlice(leadToks);
          var leadTrailingSpace = leadToks[leadToks.length - 1].hasSpaceAfter ? ' ' : '';
          var tailTxt = wordsMeta[wordsMeta.length - 1].word;
          var leadW = measureTextVisualWidth(ctx, leadTxt + leadTrailingSpace, p.letterSpacing);
          var tailW = measureTextVisualWidth(ctx, tailTxt, p.letterSpacing);
          var startX = -(leadW + tailW) / 2;
          drawCleanStickerText(leadTxt, startX + leadW / 2 - 4, 0, lsp.lw, lBlur);
          ctx.save();
          ctx.translate(startX + leadW + tailW / 2 + tailWordSmear * 45, 0);
          ctx.scale(1 + tailWordSmear * 1.65, 1 - tailWordSmear * 0.12);
          ctx.globalAlpha *= Math.max(0, 1 - tailWordSmear * 0.85);
          drawCleanStickerText(tailTxt, 0, 0, tailW, Math.max(lBlur, tailWordSmear * 18));
          ctx.restore();
        } else {
          drawCleanStickerText(lsp.text, xMid, 0, lsp.lw, lBlur);
        }
        ctx.restore();
      }
      ctx.restore();
      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 13: gold_bar_editorial_pop (Champagne-Gold Frosted Glass Bars + 4-Frame Spring Pop)
    // ─────────────────────────────────────────────────────────────────────
    function renderGoldBarEditorialPop(ctx, s, p, isStaticHold, currentTime, videoW) {
      var rawScales = [];
      if (Array.isArray(s.line_scales) && s.line_scales.length > 0) {
        rawScales = s.line_scales.map(function (v) { return Math.max(0.65, Math.min(1.45, Number(v) || 1)); });
      } else if (typeof s.line_scales === 'string' && s.line_scales.trim()) {
        rawScales = s.line_scales.split(',').map(function (v) { return Math.max(0.65, Math.min(1.45, Number(v) || 1)); });
      } else if (p.lines.length === 1) {
        rawScales = [1.0];
      } else if (p.lines.length === 2) {
        rawScales = [0.95, 1.08];
      } else if (p.lines.length === 3) {
        rawScales = [0.96, 0.90, 1.12];
      } else {
        rawScales = [0.96, 0.90, 1.04, 1.12];
      }

      var padXBase = Number.isFinite(Number(s.bar_pad_x)) ? Number(s.bar_pad_x) : Math.max(16, Math.round(p.fontSize * 0.24));
      var untouchedStroke = isUntouchedDefaultStroke(s);
      var baseStrokeW = p.useStroke ? (untouchedStroke ? 20 : Math.max(10, p.strokeW)) : 0;
      var royalOutline = resolveSafeOutlineColor(s, '#5B14B8');
      var customHigh = s.color_high && !/^#(FFD700|FFF7B2)$/i.test(String(s.color_high).trim());
      var exitP = computeFadeExit(s, p, 0.16, isStaticHold);
      if (1 - exitP <= 0.01) return;

      // Pre-measure every wrapped line's full final width BEFORE animation starts
      var maxSafeLineW = Math.max(220, videoW - 76 - padXBase * 2 - baseStrokeW);
      var preWidths = [];
      var maxRawW = 0;
      for (var mi = 0; mi < p.lines.length; mi++) {
        var scPre = rawScales[mi % rawScales.length] || 1.0;
        var fsPre = p.fontSize * scPre;
        var lsPre = p.letterSpacing * scPre;
        ctx.font = buildFontString(s, fsPre);
        applyCtxLetterSpacing(ctx, lsPre);
        var wPre = measureTextVisualWidth(ctx, p.lines[mi], lsPre);
        preWidths.push(wPre);
        if (wPre > maxRawW) maxRawW = wPre;
      }
      var blockFit = maxRawW > maxSafeLineW && maxRawW > 0 ? (maxSafeLineW / maxRawW) : 1;

      var lineMeta = [];
      var wordCursor = 0;
      var totalStackH = 0;
      for (var li = 0; li < p.lines.length; li++) {
        var lineScale = (rawScales[li % rawScales.length] || 1.0) * blockFit;
        var lineFontSize = p.fontSize * lineScale;
        var lineLs = p.letterSpacing * lineScale;
        var lineFontStr = buildFontString(s, lineFontSize);
        ctx.font = lineFontStr;
        ctx.textBaseline = 'middle';
        applyCtxLetterSpacing(ctx, lineLs);

        var spaceW = ctx.measureText(' ').width + 4 * lineScale;
        var tokens = _splitAeWordsWithSpace(p.lines[li]);
        var rowItems = [];
        var rowW = 0;
        for (var ti = 0; ti < tokens.length; ti++) {
          var tokMetaG = tokens[ti];
          var rawObjG = p.words[wordCursor];
          var wWordG = tokMetaG.word;
          var wObj = rawObjG ? {
            word: wWordG,
            start: rawObjG.start,
            end: rawObjG.end,
            isSacred: rawObjG.isSacred,
          } : {
            word: tokMetaG.word,
            start: p.segStart,
            end: p.segEnd,
            isSacred: isSacredVietnameseWord(tokMetaG.word),
          };
          var ww = measureTextVisualWidth(ctx, wObj.word, lineLs);
          rowItems.push({
            idx: wordCursor,
            lineIdx: li,
            word: wObj.word,
            start: wObj.start,
            end: wObj.end,
            isSacred: wObj.isSacred,
            hasSpaceAfter: Boolean(tokMetaG.hasSpaceAfter),
            w: ww,
            xRel: rowW,
          });
          rowW += ww + (ti < tokens.length - 1 && tokMetaG.hasSpaceAfter ? spaceW : 0);
          wordCursor++;
        }

        var lineFullW = Math.max(measureTextVisualWidth(ctx, p.lines[li], lineLs), rowW);
        var baseM = ctx.measureText('Hax');
        var baseOff = (baseM && baseM.actualBoundingBoxDescent > 0)
          ? baseM.actualBoundingBoxDescent
          : lineFontSize * 0.31;
        var slotH = Math.max(p.lineH * lineScale, lineFontSize * 1.32);
        totalStackH += slotH;

        for (var ri = 0; ri < rowItems.length; ri++) {
          rowItems[ri].cxRel = rowItems[ri].xRel - rowW / 2 + rowItems[ri].w / 2;
        }

        lineMeta.push({
          li: li,
          scale: lineScale,
          fontSize: lineFontSize,
          fontStr: lineFontStr,
          letterSpacing: lineLs,
          lineFullW: lineFullW,
          padX: Math.max(16, Math.round(padXBase * lineScale)),
          baseOff: baseOff,
          slotH: slotH,
          items: rowItems,
        });
      }

      var curY = -totalStackH * 0.5;
      for (var yi = 0; yi < lineMeta.length; yi++) {
        lineMeta[yi].centerY = curY + lineMeta[yi].slotH * 0.5;
        curY += lineMeta[yi].slotH;
      }

      ctx.save();
      ctx.translate(p.cx, p.cy);
      if (s.rotation) ctx.rotate((Number(s.rotation) || 0) * Math.PI / 180);
      ctx.globalAlpha *= p.globalAlpha * (1 - exitP);

      // Step 1: Render ALL frosted champagne-gold glass bars underneath words
      var barColors = parseColorList(s.bar_colors, ['#FFF5CC', '#F6CA5E', '#D99B26']);
      for (var bi = 0; bi < lineMeta.length; bi++) {
        var lm = lineMeta[bi];
        var barWipeT = isStaticHold ? 1 : easeOutCubic(clamp01((p.localT - bi * 0.06) / 0.18));
        if (barWipeT <= 0.01) continue;

        var barH = lm.fontSize * 0.44;
        var r = barH * 0.42;
        var barW = lm.lineFullW + lm.padX * 2;
        var barX = -barW * 0.5;
        var baselineY = lm.centerY + lm.baseOff;
        var barTop = baselineY - barH * 0.86;

        var firstWord = lm.items[0];
        var flashDt = (!isStaticHold && firstWord) ? (currentTime - firstWord.start) : -1;
        var flashPulse = (flashDt >= 0 && flashDt < 0.28) ? Math.sin((flashDt / 0.28) * Math.PI) : 0;

        ctx.save();
        // (c) Staggered left-to-right liquid-gold wipe-in clip
        ctx.beginPath();
        ctx.rect(barX - 24, barTop - 24, (barW + 48) * barWipeT, barH + 48);
        ctx.clip();

        // (a) Warm golden ambient under-glow
        ctx.save();
        if (!s._ambient_text_final_pass) {
          ctx.shadowColor = 'rgba(245, 185, 55, ' + (0.44 + flashPulse * 0.30).toFixed(3) + ')';
          ctx.shadowBlur = 18 + flashPulse * 10;
          ctx.shadowOffsetY = 3;
        }
        ctx.fillStyle = 'rgba(246, 202, 94, 0.24)';
        drawRoundRectPath(ctx, barX, barTop, barW, barH, r);
        ctx.fill();
        ctx.restore();

        // (b) Multi-stop metallic honey-champagne glass fill (#FFF5CC -> #F6CA5E -> #D99B26)
        var bGrad = ctx.createLinearGradient(barX, barTop, barX + barW * 0.35, barTop + barH);
        bGrad.addColorStop(0.00, hexWithAlpha(barColors[0] || '#FFF5CC', 0.90));
        bGrad.addColorStop(0.45, hexWithAlpha(barColors[1] || '#F6CA5E', 0.84));
        bGrad.addColorStop(0.85, hexWithAlpha(barColors[2] || '#D99B26', 0.88));
        bGrad.addColorStop(1.00, hexWithAlpha(barColors[1] || '#F6CA5E', 0.84));
        ctx.fillStyle = bGrad;
        drawRoundRectPath(ctx, barX, barTop, barW, barH, r);
        ctx.fill();

        // (d) Continuous diagonal pearlescent sheen sweep + (f) champagne activation flash
        ctx.save();
        drawRoundRectPath(ctx, barX, barTop, barW, barH, r);
        ctx.clip();
        var sheenCycle = isStaticHold ? 0.36 : (((p.localT + bi * 0.22) % 1.9) / 1.9);
        var sheenT = clamp01((sheenCycle - 0.08) / 0.52);
        if (sheenT > 0 && sheenT < 1) {
          var sx = lerp(sheenT, barX - 110, barX + barW + 110);
          ctx.save();
          ctx.translate(sx, barTop + barH * 0.5);
          ctx.rotate((32 * Math.PI) / 180);
          var sg = ctx.createLinearGradient(-45, 0, 45, 0);
          sg.addColorStop(0.0, 'rgba(255,255,255,0)');
          sg.addColorStop(0.5, 'rgba(255,253,240,0.54)');
          sg.addColorStop(1.0, 'rgba(255,255,255,0)');
          ctx.fillStyle = sg;
          ctx.fillRect(-45, -barH * 2.5, 90, barH * 5);
          ctx.restore();
        }
        if (flashPulse > 0.01) {
          ctx.fillStyle = 'rgba(255, 250, 214, ' + (flashPulse * 0.38).toFixed(3) + ')';
          ctx.fillRect(barX, barTop, barW, barH);
        }
        ctx.restore();

        // (e) 1.5px bright top specular rim stroke
        var rimGrad = ctx.createLinearGradient(0, barTop, 0, barTop + barH);
        rimGrad.addColorStop(0.0, 'rgba(255, 253, 235, ' + Math.min(1, 0.92 + flashPulse * 0.08).toFixed(3) + ')');
        rimGrad.addColorStop(0.5, 'rgba(255, 232, 160, 0.52)');
        rimGrad.addColorStop(1.0, 'rgba(255, 215, 110, 0.28)');
        ctx.lineWidth = 1.5;
        ctx.strokeStyle = rimGrad;
        drawRoundRectPath(ctx, barX + 0.75, barTop + 0.75, Math.max(2, barW - 1.5), Math.max(2, barH - 1.5), Math.max(1, r - 0.75));
        ctx.stroke();

        ctx.restore();
      }

      // Step 2: Pop words in along the lines using 4-frame (0.13s) elastic spring (0.50 -> 1.07 -> 1.00)
      var activeIdx = findActiveWordIdx(p.words, currentTime, p.segEnd);
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.miterLimit = 2;

      for (var wi = 0; wi < lineMeta.length; wi++) {
        var lineInfo = lineMeta[wi];
        ctx.font = lineInfo.fontStr;
        applyCtxLetterSpacing(ctx, lineInfo.letterSpacing);
        var lineStrokeW = baseStrokeW * lineInfo.scale;
        var halfLs = lineInfo.letterSpacing * 0.5;

        for (var wj = 0; wj < lineInfo.items.length; wj++) {
          var wd = lineInfo.items[wj];
          var wDt = currentTime - wd.start;
          if (!isStaticHold && wDt < 0) continue;

          var uPop = isStaticHold ? 1 : clamp01(wDt / 0.13);
          var wScale = isStaticHold
            ? 1
            : (uPop <= 0.68
              ? lerp(easeOutCubic(uPop / 0.68), 0.50, 1.07)
              : lerp(easeOutCubic((uPop - 0.68) / 0.32), 1.07, 1.00));
          var wAlpha = isStaticHold ? 1 : clamp01(wDt / 0.04);
          if (wAlpha <= 0.01) continue;

          var isSpoken = p.highlightEnabled && wd.idx === activeIdx;
          var wFill = (isSpoken && customHigh) ? p.highColor : p.textColor;

          ctx.save();
          ctx.globalAlpha *= wAlpha;
          ctx.translate(wd.cxRel, lineInfo.centerY);
          ctx.scale(wScale, wScale);
          drawStrokeBeforeFill(ctx, wd.word, halfLs, 0, p, royalOutline, lineStrokeW, wFill);
          ctx.restore();
        }
      }

      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 14: word_stack_radiant (Mode A: 3-Line Accumulate Hero / Mode B: Fiery Single-Burst)
    // ─────────────────────────────────────────────────────────────────────
    function renderWordStackRadiant(ctx, s, p, isStaticHold, currentTime, videoW) {
      var mode = String(s.stack_mode || 'accumulate').toLowerCase();
      var isSingleBurst = mode === 'single_burst';
      var exitP = computeFadeExit(s, p, 0.16, isStaticHold);
      if (1 - exitP <= 0.01) return;

      var activeIdx = findActiveWordIdx(p.words, currentTime, p.segEnd);
      var untouchedStroke = isUntouchedDefaultStroke(s);

      // Prepare lines cleanly for Mode A (maxLines: 3) or Mode B (maxLines: 2)
      var stackLines = p.lines.slice();
      var ltStack = typeof globalThis !== 'undefined' ? globalThis.ReelsLocaleText : null;
      var stackJoiner = (ltStack && typeof ltStack.getJoiner === 'function') ? ltStack.getJoiner(stackLines.join('')) : ' ';
      if (isSingleBurst) {
        if (stackLines.length > 2) {
          var allToks2 = _splitAeWordsWithSpace(stackLines.join(stackJoiner));
          var mid2 = Math.ceil(allToks2.length / 2);
          stackLines = [_joinAeTokenSlice(allToks2.slice(0, mid2)), _joinAeTokenSlice(allToks2.slice(mid2))].filter(Boolean);
        }
      } else {
        var maxLines = Math.max(1, Math.min(4, Number(s.stack_max_lines) || 3));
        var flatTokens = _splitAeWordsWithSpace(stackLines.join(stackJoiner));
        if (stackLines.length === 2 && maxLines >= 3 && flatTokens.length >= 6 && s.stack_auto_3_lines !== false) {
          var c1 = Math.max(1, Math.floor(flatTokens.length * 0.30));
          var c2 = Math.max(c1 + 1, Math.floor(flatTokens.length * 0.65));
          stackLines = [
            _joinAeTokenSlice(flatTokens.slice(0, c1)),
            _joinAeTokenSlice(flatTokens.slice(c1, c2)),
            _joinAeTokenSlice(flatTokens.slice(c2)),
          ].filter(Boolean);
        } else if (stackLines.length > maxLines) {
          var per = Math.ceil(flatTokens.length / maxLines);
          var mergedLines = [];
          for (var mi = 0; mi < flatTokens.length; mi += per) {
            mergedLines.push(_joinAeTokenSlice(flatTokens.slice(mi, mi + per)));
          }
          stackLines = mergedLines;
        }
      }
      if (stackLines.length === 0) return;

      var heroScale = (!isSingleBurst && stackLines.length >= 2)
        ? (Number(s.hero_line_scale) > 0 ? Number(s.hero_line_scale) : 1.18)
        : 1.0;

      // Reel 6 S-882 signature: dramatic randomized multi-scale poster typography (e.g. 0.88x / 0.56x / 1.32x + per-word random contrast!)
      var useRandomSizes = !isSingleBurst && s.random_word_scales === true;
      var RANDOM_LINE_PRESETS = [0.88, 0.68, 1.28, 0.76];
      var RANDOM_WORD_FACTORS = [1.16, 0.80, 1.25, 0.84, 1.10, 0.78, 1.28];
      var leftPosterAlign = !isSingleBurst && s.stack_align === 'left';

      function getLineRawScale(lineIdx) {
        if (useRandomSizes) {
          return RANDOM_LINE_PRESETS[lineIdx % RANDOM_LINE_PRESETS.length];
        }
        return (lineIdx === stackLines.length - 1) ? heroScale : 1.0;
      }

      function getWordRandomFactor(wordIdx, tokText, wordsInLine) {
        if (!useRandomSizes || wordsInLine <= 1) return 1.0;
        var hash = wordIdx * 7;
        for (var hi = 0; hi < tokText.length; hi++) hash += tokText.charCodeAt(hi);
        return RANDOM_WORD_FACTORS[Math.abs(hash) % RANDOM_WORD_FACTORS.length];
      }

      var baseStrokeW = p.useStroke
        ? (untouchedStroke ? (isSingleBurst ? 24 : 20) : Math.max(14, p.strokeW))
        : 0;
      var maxSafeLineW = Math.max(220, videoW - 76 - baseStrokeW);
      var maxScaledRawW = 0;
      for (var si = 0; si < stackLines.length; si++) {
        var lScRaw = getLineRawScale(si);
        var sToks = _splitAeWordsWithSpace(stackLines[si]);
        var rawRowW = 0;
        for (var sti = 0; sti < sToks.length; sti++) {
          var wf = getWordRandomFactor(si * 5 + sti, sToks[sti].word, sToks.length);
          var wFs = p.fontSize * lScRaw * wf;
          ctx.font = buildFontString(s, wFs);
          applyCtxLetterSpacing(ctx, p.letterSpacing * lScRaw * wf);
          rawRowW += measureTextVisualWidth(ctx, sToks[sti].word, p.letterSpacing * lScRaw * wf);
          if (sti < sToks.length - 1 && sToks[sti].hasSpaceAfter) rawRowW += ctx.measureText(' ').width + 6 * lScRaw;
        }
        maxScaledRawW = Math.max(maxScaledRawW, rawRowW);
      }
      var blockFit = maxScaledRawW > maxSafeLineW && maxScaledRawW > 0 ? (maxSafeLineW / maxScaledRawW) : 1;

      var lineInfos = [];
      var wordCursor = 0;
      var totalH = 0;
      var maxFinalRowW = 0;
      for (var li = 0; li < stackLines.length; li++) {
        var lScale = getLineRawScale(li) * blockFit;
        var toks = _splitAeWordsWithSpace(stackLines[li]);
        var items = [];
        var rowW = 0;
        var maxWordFsInLine = p.fontSize * lScale;
        for (var ti = 0; ti < toks.length; ti++) {
          var tokMetaR = toks[ti];
          var rawObjR = p.words[wordCursor];
          var wWordR = tokMetaR.word;
          var wObj = rawObjR ? {
            word: wWordR,
            start: rawObjR.start,
            end: rawObjR.end,
            isSacred: rawObjR.isSacred,
          } : {
            word: tokMetaR.word,
            start: p.segStart,
            end: p.segEnd,
            isSacred: isSacredVietnameseWord(tokMetaR.word),
          };
          var wfItem = getWordRandomFactor(li * 5 + ti, tokMetaR.word, toks.length);
          var wScaleFinal = lScale * wfItem;
          var wFsFinal = p.fontSize * wScaleFinal;
          if (wFsFinal > maxWordFsInLine) maxWordFsInLine = wFsFinal;
          var wLsFinal = p.letterSpacing * wScaleFinal;
          var wFontFinal = buildFontString(s, wFsFinal);
          ctx.font = wFontFinal;
          applyCtxLetterSpacing(ctx, wLsFinal);
          var spW = ctx.measureText(' ').width + 6 * lScale;
          var ww = measureTextVisualWidth(ctx, wObj.word, wLsFinal);
          items.push({
            idx: wordCursor,
            lineIdx: li,
            word: wObj.word,
            start: wObj.start,
            end: wObj.end,
            isSacred: wObj.isSacred,
            w: ww,
            xRel: rowW,
            wScale: wScaleFinal,
            wFont: wFontFinal,
            wLs: wLsFinal,
            wFs: wFsFinal,
          });
          rowW += ww + (ti < toks.length - 1 && tokMetaR.hasSpaceAfter ? spW : 0);
          wordCursor++;
        }

        if (rowW > maxFinalRowW) maxFinalRowW = rowW;
        var slotH = Math.max(maxWordFsInLine * 1.18, p.lineH * lScale * 0.94);
        totalH += slotH;
        lineInfos.push({
          li: li,
          scale: lScale,
          fontSize: maxWordFsInLine,
          fontStr: buildFontString(s, maxWordFsInLine),
          letterSpacing: p.letterSpacing * lScale,
          rowW: rowW,
          slotH: slotH,
          items: items,
        });
      }

      for (var li2 = 0; li2 < lineInfos.length; li2++) {
        var lnInf = lineInfos[li2];
        var leftOrigin = leftPosterAlign ? (-maxFinalRowW * 0.5) : (-lnInf.rowW * 0.5);
        for (var ri = 0; ri < lnInf.items.length; ri++) {
          lnInf.items[ri].cxRel = leftOrigin + lnInf.items[ri].xRel + lnInf.items[ri].w / 2;
        }
      }

      var curY = -totalH * 0.5;
      for (var yi = 0; yi < lineInfos.length; yi++) {
        lineInfos[yi].centerY = curY + lineInfos[yi].slotH * 0.5;
        curY += lineInfos[yi].slotH;
      }

      ctx.save();
      ctx.translate(p.cx, p.cy);
      if (s.rotation) ctx.rotate((Number(s.rotation) || 0) * Math.PI / 180);
      ctx.globalAlpha *= p.globalAlpha * (1 - exitP);

      if (isSingleBurst) {
        var burstSp = isStaticHold ? 1 : evalSpring(p.localT, { damping: 10, stiffness: 260, mass: 0.65 });
        var burstScale = isStaticHold ? 1 : lerp(burstSp, 0.58, 1.0);
        var burstAlpha = isStaticHold ? 1 : clamp01(burstSp * 2.4);
        if (burstAlpha <= 0.01) {
          ctx.restore();
          return;
        }
        ctx.scale(burstScale, burstScale);
        ctx.globalAlpha *= burstAlpha;
      }

      drawOptionalUserBox(ctx, s, p, Math.min(videoW - 64, maxScaledRawW * blockFit + baseStrokeW), totalH);

      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      ctx.miterLimit = 2;

      if (isSingleBurst) {
        // Mode B (Reel 8): multi-stop fiery horizontal gradient + thick #FFFFFF die-cut contour + #FFE600 golden halo
        var fieryCols = parseColorList(s.text_gradient_colors, ['#D61A3C', '#F97316', '#FACC15']);
        var burstOutline = (untouchedStroke || !s.color_outline) ? '#FFFFFF' : resolveSafeOutlineColor(s, '#FFFFFF');
        var haloCol = resolveSafeShadowColor(s, '#FFE600');

        for (var bi = 0; bi < lineInfos.length; bi++) {
          var bl = lineInfos[bi];
          ctx.font = bl.fontStr;
          applyCtxLetterSpacing(ctx, bl.letterSpacing);
          var bHalfLs = bl.letterSpacing * 0.5;
          var bStrokeW = baseStrokeW * bl.scale;

          for (var bj = 0; bj < bl.items.length; bj++) {
            var bwd = bl.items[bj];
            var bAct = bwd.idx === activeIdx;
            var wPunch = (!isStaticHold && bAct)
              ? evalSpring(currentTime - bwd.start, { damping: 10, stiffness: 260, mass: 0.62 })
              : 0;
            var wSc = (bAct && !isStaticHold) ? (1 + 0.12 * wPunch) : 1;

            ctx.save();
            ctx.translate(bwd.cxRel, bl.centerY);
            ctx.scale(wSc, wSc);

            if (!s._ambient_text_final_pass) {
              ctx.save();
              ctx.globalAlpha *= 0.85;
              ctx.shadowColor = haloCol;
              ctx.shadowBlur = bAct ? 36 : 30;
              ctx.lineWidth = bStrokeW + Math.max(4, Math.round(bl.fontSize * 0.05));
              ctx.strokeStyle = hexWithAlpha(haloCol, 0.72);
              ctx.strokeText(bwd.word, bHalfLs, 0);
              ctx.restore();
            }

            var fGrad = fieryCols.length === 1
              ? fieryCols[0]
              : (function () {
                  var g = ctx.createLinearGradient(-Math.max(40, bwd.w * 0.55), 0, Math.max(40, bwd.w * 0.55), 0);
                  for (var fi = 0; fi < fieryCols.length; fi++) {
                    g.addColorStop(fi / (fieryCols.length - 1), fieryCols[fi]);
                  }
                  return g;
                })();
            drawStrokeBeforeFill(ctx, bwd.word, bHalfLs, 0, p, burstOutline, bStrokeW, fGrad);
            ctx.restore();
          }
        }
      } else {
        // Mode A (Reel 6): Progressive 2-3 line word accumulation + 1.18x hero bottom line + radiant golden bloom
        var accOutline = resolveSafeOutlineColor(s, '#DC1426');
        var bloomCol = resolveSafeShadowColor(s, '#FFE600');
        var customAccHigh = s.color_high && !/^#(FFD700|FFE84D)$/i.test(String(s.color_high).trim());

        for (var ai = 0; ai < lineInfos.length; ai++) {
          var al = lineInfos[ai];
          for (var aj = 0; aj < al.items.length; aj++) {
            var awd = al.items[aj];
            var aDt = currentTime - awd.start;
            if (!isStaticHold && aDt < 0) continue;

            ctx.font = awd.wFont || al.fontStr;
            var curWLs = awd.wLs !== undefined ? awd.wLs : al.letterSpacing;
            applyCtxLetterSpacing(ctx, curWLs);
            var aHalfLs = curWLs * 0.5;
            var aStrokeW = baseStrokeW * (awd.wScale || al.scale);

            var aSp = isStaticHold ? 1 : clamp01(aDt / 0.12);
            var aPop = isStaticHold
              ? 1
              : (aSp <= 0.68
                ? lerp(easeOutCubic(aSp / 0.68), 0.72, 1.08)
                : lerp(easeOutCubic((aSp - 0.68) / 0.32), 1.08, 1.00));
            var aAlpha = isStaticHold ? 1 : clamp01(aDt / 0.04);
            if (aAlpha <= 0.01) continue;

            var aSpoken = p.highlightEnabled && awd.idx === activeIdx;
            var aFill = (aSpoken && customAccHigh) ? p.highColor : p.textColor;

            ctx.save();
            ctx.globalAlpha *= aAlpha;
            ctx.translate(awd.cxRel, al.centerY);
            ctx.scale(aPop, aPop);

            if (!s._ambient_text_final_pass) {
              ctx.shadowColor = hexWithAlpha(bloomCol, 0.92);
              ctx.shadowBlur = 30;
            }
            drawStrokeBeforeFill(ctx, awd.word, aHalfLs, 0, p, accOutline, aStrokeW, aFill);
            ctx.restore();
          }
        }
      }

      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 15: ae_split_curtain (Center Optical Blade Split Reveal — S-796 #1 Viral)
    // ─────────────────────────────────────────────────────────────────────
    function renderAeSplitCurtain(ctx, s, p, isStaticHold, currentTime, videoW) {
      var inDur = Math.min(0.36, p.totalDur * 0.42);
      var u = isStaticHold ? 1 : clamp01(p.localT / Math.max(0.01, inDur));
      var openFrac = isStaticHold ? 1 : easeOutCubic(u);
      var totalH = p.lines.length * p.lineH;
      var halfW = Math.max(p.maxLineW * 0.5 + 80, 120);
      var textCol = s.color_text || '#FFFFFF';
      var highCol = s.color_high || '#FFE84D';
      var outlineCol = resolveSafeOutlineColor(s, '#B91C1C');

      ctx.save();
      ctx.translate(p.cx, p.cy);
      if (s.rotation) ctx.rotate((Number(s.rotation) || 0) * Math.PI / 180);
      applySafeRowStageScale(ctx, p, p.maxLineW * 0.5 + (p.strokeW || 0) * 0.5 + 8);
      ctx.globalAlpha *= p.globalAlpha;

      drawOptionalUserBox(ctx, s, p, Math.min(videoW - 64, p.maxLineW + 48), totalH);

      ctx.save();
      var clipHalf = halfW * openFrac;
      ctx.beginPath();
      ctx.rect(-clipHalf, -totalH * 0.72 - 40, clipHalf * 2, totalH * 1.44 + 80);
      ctx.clip();

      ctx.font = p.fontStr;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.miterLimit = 2;

      var startY = -totalH / 2 + p.lineH / 2;
      for (var li = 0; li < p.lines.length; li++) {
        var ly = startY + li * p.lineH;
        var slidePush = isStaticHold ? 0 : (1 - openFrac) * 18;
        ctx.save();
        ctx.translate(0, slidePush);
        if (!s._ambient_text_final_pass && Number(s.shadow_blur) > 0) {
          ctx.shadowColor = hexWithAlpha(s.color_shadow || highCol, 0.7);
          ctx.shadowBlur = Number(s.shadow_blur) || 14;
        }
        drawStrokeBeforeFill(ctx, p.lines[li], 0, ly, p, outlineCol, p.useStroke ? p.strokeW : 0, textCol);
        ctx.restore();
      }
      ctx.restore();

      // Center optical laser blade flash during split open
      if (!isStaticHold && u < 0.96) {
        var bladeAlpha = Math.sin(u * Math.PI);
        var bladeH = totalH * (0.85 + 0.35 * openFrac);
        ctx.save();
        ctx.globalAlpha *= bladeAlpha;
        ctx.shadowColor = highCol;
        ctx.shadowBlur = 24;
        var bg = ctx.createLinearGradient(0, -bladeH / 2, 0, bladeH / 2);
        bg.addColorStop(0, 'rgba(255,255,255,0)');
        bg.addColorStop(0.5, '#FFFFFF');
        bg.addColorStop(1, 'rgba(255,255,255,0)');
        ctx.fillStyle = bg;
        ctx.fillRect(-3, -bladeH / 2, 6, bladeH);
        // twin edge glints at the curtain fronts
        ctx.fillStyle = hexWithAlpha(highCol, 0.75 * bladeAlpha);
        ctx.fillRect(-clipHalf - 2, -bladeH * 0.42, 4, bladeH * 0.84);
        ctx.fillRect(clipHalf - 2, -bladeH * 0.42, 4, bladeH * 0.84);
        ctx.restore();
      }
      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 16: ae_jelly_cascade (Staggered Word Jelly Drop Bounce — S-845/S-785)
    // ─────────────────────────────────────────────────────────────────────
    function renderAeJellyCascade(ctx, s, p, isStaticHold, currentTime, videoW) {
      var totalH = p.lines.length * p.lineH;
      var textCol = s.color_text || '#FFFFFF';
      var highCol = s.color_high || '#FFE84D';
      var outlineCol = resolveSafeOutlineColor(s, '#FFFFFF');

      ctx.save();
      ctx.translate(p.cx, p.cy);
      if (s.rotation) ctx.rotate((Number(s.rotation) || 0) * Math.PI / 180);
      applySafeRowStageScale(ctx, p, p.maxLineW * 0.5 * 1.12 + (p.strokeW || 0) * 0.5 + 8);
      ctx.globalAlpha *= p.globalAlpha;

      drawOptionalUserBox(ctx, s, p, Math.min(videoW - 64, p.maxLineW + 48), totalH);

      ctx.font = p.fontStr;
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.miterLimit = 2;

      var startY = -totalH / 2 + p.lineH / 2;
      var globalW = 0;
      for (var li = 0; li < p.lines.length; li++) {
        var words = _splitAeWordsWithSpace(p.lines[li]);
        var lineW = ctx.measureText(p.lines[li]).width;
        var curX = -lineW / 2;
        var ly = startY + li * p.lineH;
        for (var wi = 0; wi < words.length; wi++) {
          var wd = words[wi].word;
          var piece = words[wi].hasSpaceAfter ? wd + ' ' : wd;
          var ww = ctx.measureText(wd).width;
          var pw = ctx.measureText(piece).width;
          var wIdx = globalW++;
          var wt = isStaticHold ? 1 : clamp01((p.localT - wIdx * 0.055) / 0.28);
          var dy = isStaticHold ? 0 : -Math.abs(Math.sin(wt * Math.PI * 1.5)) * (1 - wt) * 32 - (1 - easeOutCubic(wt)) * 22;
          var jOsc = isStaticHold ? 0 : Math.sin(wt * Math.PI * 2.4) * (1 - wt);
          var sx = 1 + 0.22 * jOsc;
          var sy = 1 - 0.16 * jOsc;
          var wa = isStaticHold ? 1 : clamp01(wt * 2.6);
          var wObj = p.words && p.words[wIdx];
          var isCur = wObj && currentTime >= wObj.start && currentTime <= wObj.end;

          ctx.save();
          ctx.globalAlpha *= wa;
          ctx.translate(curX + ww / 2, ly + dy);
          ctx.scale(sx * (isCur ? 1.07 : 1), sy * (isCur ? 1.07 : 1));
          if (s.dynamic_box && isCur) {
            ctx.fillStyle = s.color_high_bg || '#E11D48';
            var pad = Number(s.high_padding) || 10;
            ctx.beginPath();
            if (typeof ctx.roundRect === 'function') {
              ctx.roundRect(-ww / 2 - pad, -p.fontSize * 0.56, ww + pad * 2, p.fontSize * 1.12, Number(s.dynamic_radius) || 12);
            } else {
              ctx.rect(-ww / 2 - pad, -p.fontSize * 0.56, ww + pad * 2, p.fontSize * 1.12);
            }
            ctx.fill();
          }
          if (!s._ambient_text_final_pass && Number(s.shadow_blur) > 0) {
            ctx.shadowColor = hexWithAlpha(s.color_shadow || '#4A0A14', 0.6);
            ctx.shadowBlur = Number(s.shadow_blur) || 10;
          }
          drawStrokeBeforeFill(ctx, wd, -ww / 2, 0, p, outlineCol, p.useStroke ? p.strokeW : 0, (isCur && s.karaoke_highlight !== false) ? highCol : textCol);
          ctx.restore();
          curX += pw;
        }
      }
      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 17: ae_swing_drop (Pendulum Top-Pivot Swing Drop — S-788/793/795)
    // ─────────────────────────────────────────────────────────────────────
    function renderAeSwingDrop(ctx, s, p, isStaticHold, currentTime, videoW) {
      var inDur = Math.min(0.45, p.totalDur * 0.45);
      var u = isStaticHold ? 1 : clamp01(p.localT / Math.max(0.01, inDur));
      var swingAng = isStaticHold ? 0 : Math.sin(u * Math.PI * 2.5) * (1 - u) * 0.24;
      var dropY = isStaticHold ? 0 : (1 - easeOutCubic(u)) * -48;
      var totalH = p.lines.length * p.lineH;
      var textCol = s.color_text || '#FFFFFF';
      var outlineCol = resolveSafeOutlineColor(s, '#8E1022');

      ctx.save();
      ctx.translate(p.cx, p.cy - totalH / 2 + dropY);
      ctx.rotate(swingAng);
      ctx.translate(0, totalH / 2);
      applySafeRowStageScale(ctx, p, p.maxLineW * 0.5 + (p.strokeW || 0) * 0.5 + 8);
      ctx.globalAlpha *= p.globalAlpha * (isStaticHold ? 1 : clamp01(u * 3));

      drawOptionalUserBox(ctx, s, p, Math.min(videoW - 64, p.maxLineW + 48), totalH);

      ctx.font = p.fontStr;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.miterLimit = 2;

      var startY = -totalH / 2 + p.lineH / 2;
      for (var li = 0; li < p.lines.length; li++) {
        drawStrokeBeforeFill(ctx, p.lines[li], 0, startY + li * p.lineH, p, outlineCol, p.useStroke ? p.strokeW : 0, textCol);
      }
      ctx.restore();
    }

    // ─────────────────────────────────────────────────────────────────────
    // ENGINE 18: ae_prism_wave (Prism Chromatic Wave Float — S-806/811/815)
    // ─────────────────────────────────────────────────────────────────────
    function renderAePrismWave(ctx, s, p, isStaticHold, currentTime, videoW) {
      var totalH = p.lines.length * p.lineH;
      var textCol = s.color_text || '#FFFFFF';
      var highCol = s.color_high || '#FFE84D';
      var outlineCol = resolveSafeOutlineColor(s, '#1E3A8A');

      ctx.save();
      ctx.translate(p.cx, p.cy);
      applySafeRowStageScale(ctx, p, p.maxLineW * 0.5 + (p.strokeW || 0) * 0.5 + 8);
      ctx.globalAlpha *= p.globalAlpha;

      drawOptionalUserBox(ctx, s, p, Math.min(videoW - 64, p.maxLineW + 48), totalH);

      ctx.font = p.fontStr;
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.miterLimit = 2;

      var startY = -totalH / 2 + p.lineH / 2;
      var globalW = 0;
      for (var li = 0; li < p.lines.length; li++) {
        var words = _splitAeWordsWithSpace(p.lines[li]);
        var lineW = ctx.measureText(p.lines[li]).width;
        var curX = -lineW / 2;
        var ly = startY + li * p.lineH;
        for (var wi = 0; wi < words.length; wi++) {
          var wd = words[wi].word;
          var piece = words[wi].hasSpaceAfter ? wd + ' ' : wd;
          var ww = ctx.measureText(wd).width;
          var pw = ctx.measureText(piece).width;
          var wIdx = globalW++;
          var waveY = isStaticHold ? 0 : Math.sin(currentTime * 5.2 - wIdx * 0.75) * 9;
          var wObj = p.words && p.words[wIdx];
          var isCur = wObj && currentTime >= wObj.start && currentTime <= wObj.end;

          ctx.save();
          ctx.translate(curX, ly + waveY);
          // Subtle warm-gold & sky-cyan prism shimmer offsets
          if (!isStaticHold) {
            ctx.save();
            ctx.globalAlpha *= 0.32;
            ctx.fillStyle = '#38BDF8';
            ctx.fillText(wd, -3, 0);
            ctx.fillStyle = '#FBBF24';
            ctx.fillText(wd, 3, 0);
            ctx.restore();
          }
          drawStrokeBeforeFill(ctx, wd, 0, 0, p, outlineCol, p.useStroke ? p.strokeW : 0, (isCur && s.karaoke_highlight !== false) ? highCol : textCol);
          ctx.restore();
          curX += pw;
        }
      }
      ctx.restore();
    }

    var ENGINE_DEFAULTS = {
      particle_morph_gold: { fontSize: 86, lineSpacing: 40, borderWidth: 9, outlineColor: '#8E1022', shadowColor: '#F59E0B', textColor: '#FFFDF5', highColor: '#FFE84D' },
      extruded_3d_gold: { fontSize: 86, lineSpacing: 42, borderWidth: 8, outlineColor: '#8E1022', shadowColor: '#D97706', textColor: '#FFE84D', highColor: '#FFFFFF' },
      saber_light_trace: { fontSize: 84, lineSpacing: 40, borderWidth: 10, outlineColor: '#991124', shadowColor: '#FFE84D', textColor: '#FFFDF5', highColor: '#FFE84D' },
      liquid_molten_gold: { fontSize: 86, lineSpacing: 40, borderWidth: 10, outlineColor: '#991124', shadowColor: '#F59E0B', textColor: '#FBBF24', highColor: '#FFF7B2' },
      magnetic_wave_karaoke: { fontSize: 84, lineSpacing: 40, borderWidth: 9, outlineColor: '#8E1022', shadowColor: '#F59E0B', textColor: '#FFFFFF', highColor: '#FFE84D' },
      gold_foil_emboss_card: { fontSize: 80, lineSpacing: 38, borderWidth: 0, outlineColor: '#8E1022', shadowColor: '#B91C1C', textColor: '#A81326', highColor: '#FFE84D' },
      motion_blur_whip_slam: { fontSize: 84, lineSpacing: 40, borderWidth: 9, outlineColor: '#B43408', shadowColor: '#FBBF24', textColor: '#FFFDF5', highColor: '#FFE84D' },
      underline_brush_draw: { fontSize: 82, lineSpacing: 40, borderWidth: 9, outlineColor: '#1D4ED8', shadowColor: '#60A5FA', textColor: '#FFFFFF', highColor: '#FFE84D' },
      sticker_word_zoom: { fontSize: 92, lineSpacing: 42, borderWidth: 10, outlineColor: '#FFC800', shadowColor: '#6B4C12', textColor: '#0B8226', highColor: '#14A834' },
      aura_cloud_glow: { fontSize: 104, lineSpacing: 44, borderWidth: 0, outlineColor: '#581C87', shadowColor: '#9333EA', textColor: '#FFFFFF', highColor: '#FDE68A' },
      neon_flip_bloom: { fontSize: 92, lineSpacing: 42, borderWidth: 5, outlineColor: '#0EA5E9', shadowColor: '#2BF7EA', textColor: '#FFFFFF', highColor: '#2BF7EA' },
      whip_streak_sticker: { fontSize: 90, lineSpacing: 40, borderWidth: 14, outlineColor: '#FFFFFF', shadowColor: '#991B1B', textColor: '#D61A3C', highColor: '#FFE84D' },
      gold_bar_editorial_pop: { fontSize: 88, lineSpacing: 42, borderWidth: 10, outlineColor: '#5B14B8', shadowColor: '#D97706', textColor: '#FFFFFF', highColor: '#FFF7B2' },
      word_stack_radiant: { fontSize: 88, lineSpacing: 40, borderWidth: 10, outlineColor: '#DC1426', shadowColor: '#FFE600', textColor: '#FFFFFF', highColor: '#FFE84D' },
      ae_split_curtain: { fontSize: 88, lineSpacing: 40, borderWidth: 10, outlineColor: '#B91C1C', shadowColor: '#FFE84D', textColor: '#FFFFFF', highColor: '#FFE84D' },
      ae_jelly_cascade: { fontSize: 88, lineSpacing: 40, borderWidth: 10, outlineColor: '#FFFFFF', shadowColor: '#991B1B', textColor: '#E11D48', highColor: '#FFE84D' },
      ae_swing_drop: { fontSize: 86, lineSpacing: 40, borderWidth: 9, outlineColor: '#8E1022', shadowColor: '#F59E0B', textColor: '#FFFFFF', highColor: '#FFE84D' },
      ae_prism_wave: { fontSize: 86, lineSpacing: 40, borderWidth: 9, outlineColor: '#1E3A8A', shadowColor: '#38BDF8', textColor: '#FFFFFF', highColor: '#FFE84D' },
    };

    function renderAeSubtitle(renderer, s, segment, currentTime, videoW, videoH, engineInfo) {
      var ctx = renderer && renderer.ctx;
      if (!ctx || !segment) return;

      var rawSegText = segment.edited_text || segment.text || '';
      var text = typeof renderer._applyTextTransform === 'function'
        ? renderer._applyTextTransform(rawSegText, s)
        : rawSegText;
      if (!String(text || '').trim()) return;

      var segStart = Number(segment.start) || 0;
      var segEnd = Number(segment.end) || 0;
      if (currentTime < segStart - 1e-6 || currentTime > segEnd + 1e-6) return;

      var segIdx = 0;
      if (renderer && Array.isArray(renderer._contextSegments)) {
        var foundIdx = renderer._contextSegments.indexOf(segment);
        if (foundIdx >= 0) segIdx = foundIdx;
      }

      var defaults = ENGINE_DEFAULTS[engineInfo.engine] || ENGINE_DEFAULTS.particle_morph_gold;
      var effectiveT = engineInfo.isStaticHold
        ? Math.min(segEnd - 0.05, Math.max(segStart, segStart + (segEnd - segStart) * 0.52))
        : currentTime;

      ctx.save();
      var params = resolveCommonParams(ctx, s, segment, text, effectiveT, videoW, videoH, defaults, renderer);
      if (!params) {
        ctx.restore();
        return;
      }

      // Apply user-chosen basic motion on top of the preserved AE visual style
      var bAnim = engineInfo.basicAnim || '';
      if (bAnim && bAnim !== 'default' && bAnim !== 'none') {
        var relT = Math.max(0, effectiveT - segStart);
        var durIn = 0.42;
        var pIn = Math.min(1, relT / durIn);
        var easeOut = 1 - Math.pow(1 - pIn, 3);
        var cx = params.centerX || (videoW * 0.5);
        var cy = params.centerY || (videoH * 0.72);
        if (bAnim === 'slide_up') {
          ctx.globalAlpha *= pIn;
          ctx.translate(0, (1 - easeOut) * 56);
        } else if (bAnim === 'slide_left') {
          ctx.globalAlpha *= pIn;
          ctx.translate((1 - easeOut) * 110, 0);
        } else if (bAnim === 'pop') {
          var scPop = pIn < 0.7
            ? 0.62 + (pIn / 0.7) * 0.46
            : 1.08 - ((pIn - 0.7) / 0.3) * 0.08;
          ctx.globalAlpha *= Math.min(1, pIn * 2.2);
          ctx.translate(cx, cy);
          ctx.scale(scPop, scPop);
          ctx.translate(-cx, -cy);
        } else if (bAnim === 'blur_sharp') {
          ctx.globalAlpha *= pIn;
          if (pIn < 0.98 && typeof ctx.filter === 'string') {
            ctx.filter = 'blur(' + ((1 - easeOut) * 10).toFixed(1) + 'px)';
          }
        } else if (bAnim === 'pulse') {
          var scPulse = 1 + Math.sin(relT * 5.2) * 0.045;
          ctx.translate(cx, cy);
          ctx.scale(scPulse, scPulse);
          ctx.translate(-cx, -cy);
        } else if (bAnim === 'char_wave') {
          ctx.translate(0, Math.sin(relT * 6.0) * 10);
        } else if (bAnim === 'box_wipe' || bAnim === 'typewriter') {
          var wipeP = Math.min(1, relT / 0.65);
          ctx.beginPath();
          ctx.rect(0, 0, videoW * (1 - Math.pow(1 - wipeP, 2)), videoH);
          ctx.clip();
        }
      }

      switch (engineInfo.engine) {
        case 'particle_morph_gold':
          renderParticleMorphGold(ctx, s, params, engineInfo.isStaticHold);
          break;
        case 'extruded_3d_gold':
          renderExtruded3dGold(ctx, s, params, engineInfo.isStaticHold, effectiveT);
          break;
        case 'saber_light_trace':
          renderSaberLightTrace(ctx, s, params, engineInfo.isStaticHold);
          break;
        case 'liquid_molten_gold':
          renderLiquidMoltenGold(ctx, s, params, engineInfo.isStaticHold, effectiveT);
          break;
        case 'magnetic_wave_karaoke':
          renderMagneticWaveKaraoke(ctx, s, params, engineInfo.isStaticHold, effectiveT);
          break;
        case 'gold_foil_emboss_card':
          renderGoldFoilEmbossCard(ctx, s, params, engineInfo.isStaticHold, effectiveT, videoW);
          break;
        case 'motion_blur_whip_slam':
          renderMotionBlurWhipSlam(ctx, s, params, engineInfo.isStaticHold, effectiveT);
          break;
        case 'underline_brush_draw':
          renderUnderlineBrushDraw(ctx, s, params, engineInfo.isStaticHold, effectiveT);
          break;
        case 'sticker_word_zoom':
          renderStickerWordZoom(ctx, s, params, engineInfo.isStaticHold, effectiveT, videoW);
          break;
        case 'aura_cloud_glow':
          renderAuraCloudGlow(ctx, s, params, engineInfo.isStaticHold, videoW, videoH);
          break;
        case 'neon_flip_bloom':
          renderNeonFlipBloom(ctx, s, params, engineInfo.isStaticHold, effectiveT, segIdx, videoW);
          break;
        case 'whip_streak_sticker':
          renderWhipStreakSticker(ctx, s, params, engineInfo.isStaticHold, effectiveT, videoW, segIdx);
          break;
        case 'gold_bar_editorial_pop':
          renderGoldBarEditorialPop(ctx, s, params, engineInfo.isStaticHold, effectiveT, videoW);
          break;
        case 'word_stack_radiant':
          renderWordStackRadiant(ctx, s, params, engineInfo.isStaticHold, effectiveT, videoW);
          break;
        case 'ae_split_curtain':
          renderAeSplitCurtain(ctx, s, params, engineInfo.isStaticHold, effectiveT, videoW);
          break;
        case 'ae_jelly_cascade':
          renderAeJellyCascade(ctx, s, params, engineInfo.isStaticHold, effectiveT, videoW);
          break;
        case 'ae_swing_drop':
          renderAeSwingDrop(ctx, s, params, engineInfo.isStaticHold, effectiveT, videoW);
          break;
        case 'ae_prism_wave':
          renderAePrismWave(ctx, s, params, engineInfo.isStaticHold, effectiveT, videoW);
          break;
      }
      ctx.restore();
    }

    function install(RendererClass) {
      var Target = RendererClass || global.ReelsCanvasRenderer;
      if (!Target || !Target.prototype || typeof Target.prototype.renderSubtitle !== 'function') {
        return false;
      }
      var proto = Target.prototype;
      if (proto._vkAeTypographyPatched) return true;

      var origRenderSubtitle = proto.renderSubtitle;
      proto.renderSubtitle = function aePatchedRenderSubtitle(style, segment, currentTime, videoW, videoH, _isSubCall, _skipKineticBackdrop) {
        if (!_isSubCall && segment) {
          var s = Object.assign({}, style || {}, segment.style_override || segment.subtitle_style || {});
          if (style && style._ambient_text_final_pass) s._ambient_text_final_pass = true;
          if (!s.scrolling_mode && !s.fullpage_typewriter && (!s.mixed_layout || s.mixed_layout === 'none')) {
            var engineInfo = resolveAeEngine(s);
            if (engineInfo) {
              try {
                if (this.ctx && typeof this.ctx.save === 'function') this.ctx.save();
                renderAeSubtitle(this, s, segment, currentTime, videoW, videoH, engineInfo);
                if (this.ctx && typeof this.ctx.restore === 'function') this.ctx.restore();
                return;
              } catch (_aeErr) {
                if (this.ctx && typeof this.ctx.restore === 'function') {
                  try { this.ctx.restore(); } catch (_e) {}
                }
              }
            }
            if (isMmCustomStyle(s)) {
              try {
                if (this.ctx && typeof this.ctx.save === 'function') this.ctx.save();
                renderMmCustomSubtitle(this, s, segment, currentTime, videoW, videoH);
                if (this.ctx && typeof this.ctx.restore === 'function') this.ctx.restore();
                return;
              } catch (_mmErr) {
                if (this.ctx && typeof this.ctx.restore === 'function') {
                  try { this.ctx.restore(); } catch (_e) {}
                }
              }
            }
          }
        }
        return origRenderSubtitle.call(this, style, segment, currentTime, videoW, videoH, _isSubCall, _skipKineticBackdrop);
      };
      proto._vkAeTypographyPatched = true;
      return true;
    }

    function isMmCustomStyle(s) {
      return Boolean(
        s && (
          s.box_border_style === 'candy_stripe' ||
          s.box_brush_style === 'torn_cream_paper' ||
          Number(s.outer_stroke_width) > 0 ||
          Number(s.extrude_dx || 0) !== 0 ||
          Number(s.extrude_dy || 0) !== 0 ||
          (Number(s.font_scale_x) > 0 && Math.abs(Number(s.font_scale_x) - 1) > 0.01)
        )
      );
    }

    var _candyTileCache = null;
    function getCandyTilePat(ctx) {
      if (!_candyTileCache && typeof document !== 'undefined' && typeof document.createElement === 'function') {
        var tile = document.createElement('canvas');
        tile.width = 24; tile.height = 24;
        var tctx = tile.getContext('2d');
        tctx.fillStyle = '#FFFDF9'; tctx.fillRect(0, 0, 24, 24);
        tctx.strokeStyle = '#C81E24'; tctx.lineWidth = 6.5;
        for (var off = -24; off <= 48; off += 12) {
          tctx.beginPath(); tctx.moveTo(off, 24); tctx.lineTo(off + 24, 0); tctx.stroke();
        }
        _candyTileCache = tile;
      }
      return _candyTileCache ? ctx.createPattern(_candyTileCache, 'repeat') : '#C81E24';
    }

    function renderMmCustomSubtitle(renderer, s, segment, currentTime, videoW, videoH) {
      var ctx = renderer.ctx;
      if (!ctx || !segment) return;
      var text = String(segment.edited_text || segment.text || '').trim();
      if (!text) return;
      var lines = text.split('\n').filter(Boolean);
      if (!lines.length) return;
      var fs = Number(s.fontsize) || 68;
      var fw = s.font_weight || (s.bold !== false ? 700 : 400);
      var ff = s.font_family || 'Noto Sans Myanmar UI';
      var scaleX = Number(s.font_scale_x) > 0 ? Number(s.font_scale_x) : 1;
      var cx = (typeof s.pos_x === 'number' && s.pos_x <= 1) ? s.pos_x * videoW : (Number(s.pos_x) || videoW * 0.5);
      var cy = (typeof s.pos_y === 'number' && s.pos_y <= 1) ? s.pos_y * videoH : (Number(s.pos_y) || videoH * 0.76);
      var dt = Math.max(0, (Number(currentTime) || 0) - (Number(segment.start) || 0));
      var dIn = Math.max(0.08, Number(s.anim_in_duration) || 0.18);
      var alpha = s.anim_in_type === 'none' ? 1 : Math.min(1, dt / dIn);
      var popSc = s.anim_in_type === 'pop' && dt < dIn ? (0.55 + 0.45 * (1 - Math.pow(1 - dt / dIn, 3))) : 1;

      ctx.save();
      ctx.globalAlpha = Math.max(0, Math.min(1, alpha * ((s.opacity ?? 255) / 255)));
      ctx.translate(cx, cy);
      if (popSc !== 1) ctx.scale(popSc, popSc);
      ctx.font = (s.italic ? 'italic ' : '') + fw + ' ' + fs + 'px "' + ff + '", sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      var lineH = fs * 1.16;
      var lsp = Number(s.line_spacing || 16);
      var totalH = lines.length * lineH + Math.max(0, lines.length - 1) * lsp;
      var startY = -totalH / 2 + lineH / 2;

      if (s.use_box && s.box_border_style === 'candy_stripe') {
        var px = Number(s.box_padding_x ?? 22);
        var py = Number(s.box_padding_y ?? 10);
        var bw = Math.max(5, Math.min(11, Number(s.box_border_width) || 8));
        var rad = Number(s.box_radius ?? 6);
        var slabs = lines.map(function (ln, idx) {
          var lw = ctx.measureText(ln).width * scaleX;
          var w = lw + px * 2;
          var h = lineH + py * 1.3;
          var yy = startY + idx * (lineH + lsp) - h / 2;
          return { left: -w / 2, right: w / 2, top: yy, bottom: yy + h };
        });
        ctx.save();
        ctx.shadowColor = 'rgba(28, 2, 4, 0.5)'; ctx.shadowBlur = 12; ctx.shadowOffsetY = 4;
        ctx.fillStyle = getCandyTilePat(ctx);
        for (var i = 0; i < slabs.length; i++) {
          var sl = slabs[i];
          renderer._roundRect(ctx, sl.left - bw, sl.top - bw, (sl.right - sl.left) + bw * 2, (sl.bottom - sl.top) + bw * 2, rad + 2);
          ctx.fill();
        }
        ctx.shadowColor = 'transparent';
        var vg = ctx.createLinearGradient(0, slabs[0].top, 0, slabs[slabs.length - 1].bottom);
        vg.addColorStop(0, '#8E0E11'); vg.addColorStop(0.55, '#6F080A'); vg.addColorStop(1, '#550406');
        ctx.fillStyle = vg;
        for (var j = 0; j < slabs.length; j++) {
          var s2 = slabs[j];
          renderer._roundRect(ctx, s2.left, s2.top, s2.right - s2.left, s2.bottom - s2.top, rad);
          ctx.fill();
        }
        ctx.restore();
      } else if (s.use_box && s.box_brush_style === 'torn_cream_paper') {
        var paperCol = (s.color_bg && s.color_bg !== '#000000') ? s.color_bg : (s.bg_color || '#C6A882');
        var ppx = Number(s.box_padding_x ?? 26);
        var ppy = Number(s.box_padding_y ?? 12);
        for (var pi = 0; pi < lines.length; pi++) {
          var plw = ctx.measureText(lines[pi]).width * scaleX;
          var pw = plw + ppx * 2;
          var ph = lineH + ppy * 1.4;
          var pxx = -pw / 2;
          var pyy = startY + pi * (lineH + lsp) - ph / 2;
          var seed = (pi + 1) * 131 + Math.round(pw);
          ctx.save();
          ctx.beginPath();
          var stepsH = Math.max(6, Math.round(pw / 14));
          for (var kh = 0; kh <= stepsH; kh++) {
            var qx = pxx + (pw * kh) / stepsH;
            var qj = Math.sin(kh * 2.7 + seed) * 2.1 + Math.cos(kh * 5.3 + pi) * 1.3;
            var qy = pyy + (kh === 0 || kh === stepsH ? 2 : qj);
            if (kh === 0) ctx.moveTo(qx, qy); else ctx.lineTo(qx, qy);
          }
          var stepsV = Math.max(3, Math.round(ph / 12));
          for (var kv = 1; kv <= stepsV; kv++) {
            ctx.lineTo(pxx + pw + Math.sin(kv * 3.9 + seed + 7) * 3.2, pyy + (ph * kv) / stepsV);
          }
          for (var kb = stepsH; kb >= 0; kb--) {
            var bx = pxx + (pw * kb) / stepsH;
            ctx.lineTo(bx, pyy + ph + Math.sin(kb * 3.1 + seed + 19) * 2.1);
          }
          for (var kl = stepsV - 1; kl >= 1; kl--) {
            ctx.lineTo(pxx + Math.sin(kl * 4.3 + seed + 31) * 3.2, pyy + (ph * kl) / stepsV);
          }
          ctx.closePath();
          ctx.shadowColor = 'rgba(20, 12, 4, 0.42)'; ctx.shadowBlur = 10; ctx.shadowOffsetY = 4;
          ctx.fillStyle = paperCol; ctx.fill();
          ctx.shadowColor = 'transparent';
          ctx.strokeStyle = 'rgba(248, 238, 222, 0.55)'; ctx.lineWidth = 1.6; ctx.stroke();
          ctx.restore();
        }
      }

      var borderW = Number.isFinite(Number(s.border_width)) ? Math.max(0, Number(s.border_width)) : 0;
      var oW = Number(s.outer_stroke_width || 0);
      var oC = s.outer_stroke_color || '';
      var oBlur = Number(s.outer_shadow_blur || 0);
      var oShC = s.outer_shadow_color || oC;
      var exX = Number(s.extrude_dx || 0);
      var exY = Number(s.extrude_dy || 0);
      var exC = s.extrude_color || '#000000';
      var steps = (exX || exY) ? Math.min(20, Math.max(2, Math.ceil(Math.hypot(exX, exY) * 1.4))) : 0;

      for (var li = 0; li < lines.length; li++) {
        var ly = startY + li * (lineH + lsp);
        var lnTxt = lines[li];
        ctx.save();
        if (scaleX !== 1) ctx.scale(scaleX, 1);
        ctx.lineJoin = 'round'; ctx.miterLimit = 2;
        if ((oW > 0 && oC) || (oBlur > 0 && oShC)) {
          ctx.save();
          if (oBlur > 0 && oShC) { ctx.shadowColor = oShC; ctx.shadowBlur = oBlur; ctx.shadowOffsetY = 2; }
          ctx.strokeStyle = oC || oShC; ctx.fillStyle = oC || oShC;
          ctx.lineWidth = (borderW + Math.max(0, oW)) * 2;
          for (var k1 = steps; k1 >= 1; k1--) ctx.strokeText(lnTxt, (exX * k1 / steps) / scaleX, ly + exY * k1 / steps);
          ctx.strokeText(lnTxt, 0, ly);
          if (oW > 0) ctx.fillText(lnTxt, 0, ly);
          ctx.restore();
        }
        if ((s.shadow_blur || 0) > 0 && (s.opacity_shadow || 0) > 0) {
          ctx.save();
          ctx.globalAlpha *= (s.opacity_shadow || 150) / 255;
          ctx.shadowColor = s.color_shadow || '#000000';
          ctx.shadowBlur = Number(s.shadow_blur || 6);
          ctx.shadowOffsetX = Number(s.shadow_offset_x || 0);
          ctx.shadowOffsetY = Number(s.shadow_offset_y || 3);
          ctx.fillStyle = s.color_shadow || '#000000';
          ctx.fillText(lnTxt, 0, ly);
          ctx.restore();
        }
        if (steps > 0) {
          ctx.save();
          ctx.fillStyle = exC; ctx.strokeStyle = exC; ctx.lineWidth = Math.max(1, borderW) * 2;
          for (var k2 = steps; k2 >= 1; k2--) {
            var sx = (exX * k2 / steps) / scaleX, sy = ly + exY * k2 / steps;
            if (borderW > 0) ctx.strokeText(lnTxt, sx, sy);
            ctx.fillText(lnTxt, sx, sy);
          }
          ctx.restore();
        }
        if (s.use_stroke !== false && borderW > 0) {
          ctx.strokeStyle = s.color_outline || '#000000';
          ctx.lineWidth = borderW * 2;
          ctx.strokeText(lnTxt, 0, ly);
        }
        ctx.fillStyle = s.color_text || '#FFFFFF';
        ctx.fillText(lnTxt, 0, ly);
        ctx.restore();
      }
      ctx.restore();
    }

    bindFontCacheInvalidation();
    install();

    return {
      version: VERSION,
      ENGINES: ENGINES.slice(),
      resolveAeEngine: resolveAeEngine,
      isAeStyle: isAeStyle,
      isTimeVaryingAeStyle: isTimeVaryingAeStyle,
      install: install,
      clearCache: clearCache,
      wrapVietnameseLines: wrapVietnameseLines,
      isSacredVietnameseWord: isSacredVietnameseWord,
      evalSpring: evalSpring,
    };
  }
);
