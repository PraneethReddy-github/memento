import { safeStorage } from "electron";
import { randomBytes } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

export interface Secrets {
  master_key: string | null;
  protection: "keychain" | "file";
}

/** The operating system offers real protection; Linux without a keyring only obfuscates. */
function keychainAvailable(): boolean {
  if (!safeStorage.isEncryptionAvailable()) return false;
  if (process.platform !== "linux") return true;
  return !["basic_text", "unknown"].includes(safeStorage.getSelectedStorageBackend());
}

/**
 * Master key of the library, wrapped by the keychain of the operating system. Without a keychain the
 * backend keeps the key in a file that only this user can read, and Settings says so.
 */
export function loadSecrets(data: string): Secrets {
  const secure = join(data, "secure");
  const wrapped = join(secure, "master.safe");
  if (existsSync(wrapped)) {
    try {
      return { master_key: safeStorage.decryptString(readFileSync(wrapped)), protection: "keychain" };
    } catch {
      throw new Error(
        "The key of this library is locked in the system keychain and could not be read. " +
          "Unlock the keychain or sign in with the account that created the library, then try again.",
      );
    }
  }
  if (existsSync(join(secure, "master.key")) || existsSync(join(data, "memento.db")) || !keychainAvailable()) {
    return { master_key: null, protection: "file" };
  }
  const key = randomBytes(32).toString("base64");
  mkdirSync(secure, { recursive: true, mode: 0o700 });
  writeFileSync(wrapped, safeStorage.encryptString(key), { mode: 0o600 });
  return { master_key: key, protection: "keychain" };
}
