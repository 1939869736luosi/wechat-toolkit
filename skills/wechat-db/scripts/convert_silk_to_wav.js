#!/usr/bin/env node

// Reusable local-only SILK-to-WAV batch converter for wechat-db.

const fs = require("node:fs");
const path = require("node:path");
function loadSilkWasm() {
  const candidates = [
    process.env.SILK_WASM_PATH,
    "/Applications/WeFlow.app/Contents/Resources/app.asar.unpacked/node_modules/silk-wasm/lib/index.cjs",
  ].filter(Boolean);
  for (const candidate of candidates) {
    try {
      return require(candidate);
    } catch {
      // Try the next local source.
    }
  }
  try {
    return require("silk-wasm");
  } catch {
    throw new Error(
      "silk-wasm unavailable; install WeFlow or set SILK_WASM_PATH to a local index.cjs",
    );
  }
}

const { decode, isSilk } = loadSilkWasm();

function wavHeader(dataLength, sampleRate = 24000, channels = 1, bits = 16) {
  const header = Buffer.alloc(44);
  const byteRate = sampleRate * channels * (bits / 8);
  const blockAlign = channels * (bits / 8);
  header.write("RIFF", 0);
  header.writeUInt32LE(36 + dataLength, 4);
  header.write("WAVE", 8);
  header.write("fmt ", 12);
  header.writeUInt32LE(16, 16);
  header.writeUInt16LE(1, 20);
  header.writeUInt16LE(channels, 22);
  header.writeUInt32LE(sampleRate, 24);
  header.writeUInt32LE(byteRate, 28);
  header.writeUInt16LE(blockAlign, 32);
  header.writeUInt16LE(bits, 34);
  header.write("data", 36);
  header.writeUInt32LE(dataLength, 40);
  return header;
}

function isValidWav(data) {
  if (data.length < 44) return false;
  if (data.toString("ascii", 0, 4) !== "RIFF") return false;
  if (data.toString("ascii", 8, 12) !== "WAVE") return false;
  if (data.toString("ascii", 36, 40) !== "data") return false;
  return (
    data.readUInt32LE(4) === data.length - 8 &&
    data.readUInt32LE(40) === data.length - 44
  );
}

async function main() {
  const [inputDir, outputDir] = process.argv.slice(2);
  if (!inputDir || !outputDir) {
    throw new Error("usage: convert_silk_to_wav.js INPUT_DIR OUTPUT_DIR");
  }
  fs.mkdirSync(outputDir, { recursive: true });
  const files = fs.readdirSync(inputDir).filter((name) => name.endsWith(".silk"));
  let converted = 0;
  let failed = 0;
  let validated = 0;
  for (const [index, name] of files.entries()) {
    try {
      const input = fs.readFileSync(path.join(inputDir, name));
      if (!isSilk(input)) throw new Error("not a SILK stream");
      const result = await decode(input, 24000);
      const pcm = Buffer.from(result.data);
      const output = Buffer.concat([wavHeader(pcm.length), pcm]);
      if (!isValidWav(output)) throw new Error("invalid WAV output");
      fs.writeFileSync(
        path.join(outputDir, name.replace(/\.silk$/i, ".wav")),
        output,
      );
      converted += 1;
      validated += 1;
    } catch {
      failed += 1;
    }
    if ((index + 1) % 500 === 0) {
      process.stdout.write(`processed=${index + 1}/${files.length}\n`);
    }
  }
  process.stdout.write(
    JSON.stringify({ total: files.length, converted, validated, failed }) + "\n",
  );
}

main().catch((error) => {
  process.stderr.write(`${error.message}\n`);
  process.exitCode = 1;
});
