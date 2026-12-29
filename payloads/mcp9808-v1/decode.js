// MCP9808 bench v1: signed big-endian temperature in units of 1/16 °C.
function decodeUplink(input) {
  if (input.fPort !== 2 || input.bytes.length !== 2) {
    return { errors: ["Expected two temperature bytes on fPort 2"] };
  }
  var raw = (input.bytes[0] << 8) | input.bytes[1];
  var temp = (raw >= 32768 ? raw - 65536 : raw) / 16;
  if (temp < -40 || temp > 125) {
    return { errors: ["Temperature outside the MCP9808 range"] };
  }
  var data = { temp: temp };
  if (input.variables && input.variables.bench_id) {
    data.bench_sample = input.variables.bench_id + ":" + temp;
  }
  return { data: data };
}
