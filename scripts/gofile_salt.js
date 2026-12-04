// Print the salt inside gofile's wt.obf.js, read on stdin.
//
// The script decodes the salt at runtime, so it has to run. Its generateWT
// hashes "userAgent::language::token::bucket::salt" with a global _sha256;
// the wrapper records that input and the salt is its last field. node:vm is
// not a security boundary, so run this only where no secret is in reach.
import { readFileSync } from "node:fs";
import vm from "node:vm";

const context = vm.createContext({ navigator: { userAgent: "UA", language: "en-US" } });
vm.runInContext(readFileSync(0, "utf8"), context, { timeout: 5000 });
const hashed = vm.runInContext(
  `var hashed = [], realSha256 = _sha256;
   _sha256 = function (input) { hashed.push(input); return realSha256(input); };
   generateWT("TOKEN");
   hashed`,
  context,
  { timeout: 5000 },
);

const fields = hashed.length === 1 ? String(hashed[0]).split("::") : [];
if (fields.length !== 5) {
  console.error(`unexpected generateWT input: ${JSON.stringify(hashed)}`);
  process.exit(2);
}
console.log(fields[4]);
