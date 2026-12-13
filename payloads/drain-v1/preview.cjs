const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const state = process.argv[2];
if (state !== "00" && state !== "01") {
  throw new Error("Expected a dry (00) or wet (01) state.");
}
const filename = path.join(__dirname, "decode.js");
const decode = vm.runInNewContext(
  fs.readFileSync(filename, "utf8") + "\ndecodeUplink;",
  {},
  { filename }
);
const { data } = decode({ bytes: [Number.parseInt(state, 16), 0x32], fPort: 1 });
console.log(JSON.stringify(data));
