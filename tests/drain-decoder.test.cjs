const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const codecPath = path.join(__dirname, "../payloads/drain-v1/decode.js");
const codec = vm.runInNewContext(
  fs.readFileSync(codecPath, "utf8") + "\ndecodeUplink;",
  {},
  { filename: codecPath }
);

function decode(bytes) {
  return JSON.parse(JSON.stringify(codec({ bytes, fPort: 1 })));
}

test("decodes the dry bench payload", () => {
  assert.deepEqual(decode([0x00, 0x32]), {
    data: { water: false, batt_pct: 50, batt_v: 4.05 },
  });
});

test("decodes the wet bench payload", () => {
  assert.deepEqual(decode([0x01, 0x32]), {
    data: { water: true, batt_pct: 50, batt_v: 4.05 },
  });
});

test("preserves the battery voltage endpoints", () => {
  assert.equal(decode([0x00, 0x00]).data.batt_v, 3.6);
  assert.equal(decode([0x01, 0x64]).data.batt_v, 4.5);
});

test("reports a truncated payload", () => {
  const result = decode([0x01]);
  assert.deepEqual(result.data, {});
  assert.equal(result.errors.length, 1);
});
