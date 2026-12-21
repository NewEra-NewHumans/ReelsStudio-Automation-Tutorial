'use strict';

/**
 * 解析唤醒语里的服务器任务编号。
 * 支持：「处理服务器任务 #123」「处理服务器任务123」「任务 #123」「#123」「123」。
 * 解析不到合法编号返回 null（不抛错，方便界面直接提示）。
 */

function toTaskId(digits) {
  const id = Number(digits);
  if (!Number.isSafeInteger(id) || id <= 0) return null;
  return id;
}

function parseWakeId(text) {
  if (typeof text === 'number') {
    return Number.isSafeInteger(text) && text > 0 ? text : null;
  }
  if (typeof text !== 'string') return null;

  // 全角数字与全角井号先归一，中文输入法下很常见。
  const normalized = text
    .replace(/[０-９]/g, (ch) => String(ch.charCodeAt(0) - 0xff10))
    .replace(/＃/g, '#')
    .trim();
  if (!normalized) return null;

  // 纯数字或 #数字（整串就是编号）。
  let match = normalized.match(/^#?\s*(\d+)$/);
  if (match) return toTaskId(match[1]);

  // 唤醒语：处理服务器任务 #123（前后可以有别的文字，取第一个编号）。
  // 编号后紧跟字母/数字（如 #12a）视为非法，不截取。
  match = normalized.match(/处理服务器任务\s*#?\s*(\d+)(?![0-9A-Za-z])/);
  if (match) return toTaskId(match[1]);

  // 退一步：任务 #123。
  match = normalized.match(/任务\s*#\s*(\d+)(?![0-9A-Za-z])/);
  if (match) return toTaskId(match[1]);

  return null;
}

module.exports = { parseWakeId };
