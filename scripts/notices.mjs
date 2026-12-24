// Licence texts of the npm packages that end up in the two websites. Prints them to standard output.
import { execFileSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const folders = execFileSync("npm", ["ls", "--omit=dev", "--all", "--parseable"], { encoding: "utf8" })
  .split("\n")
  .filter((path) => path.includes("node_modules") && existsSync(join(path, "package.json")));

for (const folder of [...new Set(folders)].sort()) {
  const { name, version, license, private: own } = JSON.parse(readFileSync(join(folder, "package.json"), "utf8"));
  if (own) continue;
  const files = readdirSync(folder).filter((file) => /^(licen[cs]e|notice|ofl)/i.test(file));
  console.log(`\n${"=".repeat(80)}\n${name} ${version} (${license})\n`);
  for (const file of files) console.log(readFileSync(join(folder, file), "utf8").trim());
}
