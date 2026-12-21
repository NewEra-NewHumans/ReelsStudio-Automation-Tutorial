'use strict';

/**
 * 工作台令牌（mh_agent_ 前缀）的格式校验与加密存储接口。
 * 存储细节全部依赖注入：主进程注入 safeStorage 加解密 + fs 读写，
 * 测试注入假实现。本模块不落盘、不打印令牌。
 */

const TOKEN_PREFIX = 'mh_agent_';
// 前缀之后至少 8 个字符，只允许常见令牌字符（字母数字与 . _ -）。
const TOKEN_PATTERN = /^mh_agent_[A-Za-z0-9][A-Za-z0-9._-]{7,}$/;
const MAX_TOKEN_LENGTH = 512;

function isValidTokenFormat(token) {
  if (typeof token !== 'string') return false;
  const text = token.trim();
  if (text.length > MAX_TOKEN_LENGTH) return false;
  return TOKEN_PATTERN.test(text);
}

/**
 * 创建令牌存储。注入的五个函数可以是同步或返回 Promise：
 *   encrypt(plainText) -> Buffer|string（密文）
 *   decrypt(cipher)    -> string（明文）
 *   readFile()         -> Buffer|string|null（文件不存在返回 null 或抛 ENOENT）
 *   writeFile(data)    -> void
 *   removeFile()       -> void（文件不存在可抛 ENOENT，会被忽略）
 * 返回 { save, load, clear, has }，均为 async。
 */
function createTokenStore(deps) {
  const { encrypt, decrypt, readFile, writeFile, removeFile } = deps || {};
  for (const [name, fn] of Object.entries({
    encrypt, decrypt, readFile, writeFile, removeFile,
  })) {
    if (typeof fn !== 'function') {
      throw new TypeError(`createTokenStore 缺少依赖函数：${name}`);
    }
  }

  const isNotFound = (err) => Boolean(err) && err.code === 'ENOENT';

  return {
    /** 校验格式后加密保存；格式不对抛 Error（中文消息，可直接给界面）。 */
    async save(token) {
      const text = typeof token === 'string' ? token.trim() : '';
      if (!isValidTokenFormat(text)) {
        throw new Error('令牌格式不正确：应以 mh_agent_ 开头，请检查是否复制完整');
      }
      const cipher = await encrypt(text);
      await writeFile(cipher);
      return { ok: true };
    },

    /**
     * 读取并解密令牌；没绑过、文件不存在或内容已损坏（解不开/格式不对）
     * 返回 null。其它 IO 错误照常抛出，不吞。
     */
    async load() {
      let cipher;
      try {
        cipher = await readFile();
      } catch (err) {
        if (isNotFound(err)) return null;
        throw err;
      }
      if (cipher === null || cipher === undefined) return null;
      if ((Buffer.isBuffer(cipher) || cipher instanceof Uint8Array) && cipher.length === 0) {
        return null;
      }
      if (typeof cipher === 'string' && cipher.length === 0) return null;

      let plain;
      try {
        plain = await decrypt(cipher);
      } catch {
        return null; // 密文损坏/换了机器解不开，按未绑定处理
      }
      const text = typeof plain === 'string' ? plain.trim() : '';
      return isValidTokenFormat(text) ? text : null;
    },

    /** 删除已保存的令牌；本来就没有也算成功。 */
    async clear() {
      try {
        await removeFile();
      } catch (err) {
        if (!isNotFound(err)) throw err;
      }
      return { ok: true };
    },

    /** 是否已绑定（能解出合法令牌）。 */
    async has() {
      return (await this.load()) !== null;
    },
  };
}

module.exports = { TOKEN_PREFIX, isValidTokenFormat, createTokenStore };
