const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../payloads/mcp9808-v1/decode.js"), "utf8");
const decode = vm.runInNewContext(source + "\ndecodeUplink;");

test("MCP9808 signed temperature in sixteenths of a degree", () => {
  for (const [hex, expected] of [["0191", 25.0625], ["ffac", -5.25], ["0000", 0],
                                 ["fd80", -40], ["07d0", 125]]) {
    assert.equal(decode({ fPort: 2, bytes: Buffer.from(hex, "hex") }).data.temp, expected);
  }
});

test("rejects drain data, invalid lengths and impossible temperatures", () => {
  assert.ok(decode({ fPort: 1, bytes: [0, 50] }).errors);
  for (const bytes of [[], [0], [1, 2, 3], [0x80, 0]]) {
    assert.ok(decode({ fPort: 2, bytes }).errors);
  }
});

test("tag a decoded zero only for commissioned boards", () => {
  const input = { fPort: 2, bytes: [0, 0], variables: { bench_id: "test" } };
  assert.equal(decode(input).data.bench_sample, "test:0");
  assert.equal(decode({ ...input, variables: {} }).data.bench_sample, undefined);
});
