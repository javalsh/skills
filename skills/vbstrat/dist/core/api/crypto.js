/**
 * AES 加密工具：与服务端 TS（crypto-js）实现严格对齐，用于把明文 loginName 加密成网关 username 头所需密文。
 *
 * 对齐的服务端实现（crypto-js）：
 *   const key = CryptoJS.enc.Utf8.parse('0123456789abcdef');  // WordArray，非 passphrase
 *   const iv  = CryptoJS.enc.Utf8.parse('fedcba9876543210');
 *   CryptoJS.AES.encrypt(value, key, { iv, mode: CBC, padding: Pkcs7 }).toString();
 *
 * 要点：
 * - key 以 enc.Utf8.parse 当 WordArray 直接喂入 → 16 字节 → AES-128-CBC（不走 OpenSSL passphrase 派生，
 *   因此密文里**没有** "Salted__" 前缀，也无 salt）。
 * - Pkcs7 padding ≡ PKCS5 ≡ Node aes-128-cbc 默认 padding。
 * - encrypted.toString() 输出密文字节的标准 Base64（crypto-js OpenSSL formatter 在无 salt 时即 ciphertext 的 Base64）。
 * Node 内置 crypto 的 aes-128-cbc 与上述逐字节等价，无需引入 crypto-js 运行时依赖。
 */
import * as crypto from 'crypto';
/** 与服务端一致的 AES-128 key/IV（UTF-8 字节）。 */
const AES_KEY = Buffer.from('0123456789abcdef', 'utf8'); // 16B → AES-128
const AES_IV = Buffer.from('fedcba9876543210', 'utf8'); // 16B
/**
 * AES-128-CBC/PKCS7 加密，返回标准 Base64。
 * 与服务端 AESUtil.encrypt 逐字节等价。
 */
export function aesEncrypt(plain) {
    const cipher = crypto.createCipheriv('aes-128-cbc', AES_KEY, AES_IV);
    // createCipheriv 默认启用 PKCS7 自动填充（setAutoPadding(true)）。
    const enc = Buffer.concat([cipher.update(plain, 'utf8'), cipher.final()]);
    return enc.toString('base64');
}
/**
 * AES-128-CBC/PKCS7 解密（仅供调试/校验，例如把密文解回明文核对）。
 * 入参为标准 Base64 密文。
 */
export function aesDecrypt(base64Cipher) {
    const decipher = crypto.createDecipheriv('aes-128-cbc', AES_KEY, AES_IV);
    const dec = Buffer.concat([decipher.update(Buffer.from(base64Cipher, 'base64')), decipher.final()]);
    return dec.toString('utf8');
}
