#!/usr/bin/env node
/**
 * Frontier 132-row Held-Out Benchmark Runner for Bip (Deliverable 1).
 *
 * Evaluates genuine Pi provider models with exact 21-tool native schema parity,
 * full multi-turn conversation history, zero agent loops, zero tool execution,
 * exact per-row wall-clock ms latency, and exact usage/cost telemetry:
 *   - pi-claude-tether / claude-opus-5-5  (Claude Opus 5.5)
 *   - openai-codex     / gpt-6-astra      (GPT-6 Astra)
 *
 * Usage:
 *   PI_CLAUDE_TETHER_ACCOUNT=acct3 PI_CLAUDE_TETHER_KEEPALIVE_MS=0 \
 *     node build/bip/distil/iter4/run_frontier_eval.mjs \
 *       --provider pi-claude-tether --model claude-opus-5-5 \
 *       --out-preds build/bip/out/eval/preds_claude_opus_5_5.jsonl \
 *       --out-raw build/bip/distil/iter4/raw_claude_opus_5_5.jsonl \
 *       --concurrency 3 --reasoning low
 */

import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import process from "node:process";
import { execFileSync } from "node:child_process";

const PI_ROOT =
  process.env.PI_ROOT ||
  "/opt/homebrew/lib/pi/1.6.0/lib/node_modules/@earendil-works/pi-coding-agent";
const TETHER_EXT =
  process.env.PI_TETHER_EXT ||
  path.join(os.homedir(), ".pi/agent/npm/node_modules/pi-claude-tether/index.ts");

const WORKSPACE_ROOT = path.resolve(process.cwd());

function resolveSafePath(rawPath) {
  if (!rawPath || typeof rawPath !== "string" || rawPath.includes("\0") || rawPath.includes("..")) {
    throw new Error(`Unsafe file path: ${rawPath}`);
  }
  const resolved = path.resolve(WORKSPACE_ROOT, rawPath);
  if (!resolved.startsWith(WORKSPACE_ROOT + path.sep)) {
    throw new Error(`Path escapes workspace root: ${rawPath}`);
  }
  return resolved;
}

function parseArgs(argv) {
  const opts = {
    provider: "",
    model: "",
    testPath: "build/bip/distil/test.jsonl",
    jobDescPath: "build/bip/distil/job_description.json",
    outPreds: "",
    outRaw: "",
    concurrency: 4,
    reasoning: "low",
    retries: 3,
    limit: 0,
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--provider") opts.provider = argv[++i];
    else if (a === "--model") opts.model = argv[++i];
    else if (a === "--test") opts.testPath = argv[++i];
    else if (a === "--job-desc") opts.jobDescPath = argv[++i];
    else if (a === "--out-preds") opts.outPreds = argv[++i];
    else if (a === "--out-raw") opts.outRaw = argv[++i];
    else if (a === "--concurrency") opts.concurrency = Number(argv[++i]);
    else if (a === "--reasoning") opts.reasoning = argv[++i];
    else if (a === "--retries") opts.retries = Number(argv[++i]);
    else if (a === "--limit") opts.limit = Number(argv[++i]);
  }
  if (!opts.provider || !opts.model || !opts.outPreds) {
    throw new Error("Required: --provider, --model, --out-preds");
  }
  opts.testPath = resolveSafePath(opts.testPath);
  opts.jobDescPath = resolveSafePath(opts.jobDescPath);
  opts.outPreds = resolveSafePath(opts.outPreds);
  if (opts.outRaw) {
    opts.outRaw = resolveSafePath(opts.outRaw);
  }
  return opts;
}

function loadSchema(jobDescPath) {
  const safeJobDescPath = resolveSafePath(jobDescPath);
  const jobDesc = JSON.parse(fs.readFileSync(safeJobDescPath, "utf8"));
  const systemPrompt = jobDesc.task_description;
  const tools = jobDesc.tools.map((t) => ({
    name: t.function.name,
    description: t.function.description,
    parameters: t.function.parameters,
  }));
  return { systemPrompt, tools };
}

function loadTestRows(testPath) {
  const safeTestPath = resolveSafePath(testPath);
  const lines = fs
    .readFileSync(safeTestPath, "utf8")
    .split(/\r?\n/)
    .filter((l) => l.trim().length > 0);
  return lines.map((l) => JSON.parse(l));
}

function loadExistingIndex(predsPath) {
  const safePredsPath = resolveSafePath(predsPath);
  const done = new Map();
  if (!fs.existsSync(safePredsPath)) return done;
  for (const line of fs.readFileSync(safePredsPath, "utf8").split(/\r?\n/)) {
    if (!line.trim()) continue;
    try {
      const obj = JSON.parse(line);
      if (typeof obj.index === "number" && !obj.error) {
        done.set(obj.index, obj);
      }
    } catch {
      // ignore truncated line
    }
  }
  return done;
}

function convertHistoryToPiMessages(row, systemPrompt, tools, model, piAi) {
  const baseTs = Date.now() - 10_000;
  const sysMsg = piAi.createInitialSystemMessage(systemPrompt, tools);
  const piMsgs = [sysMsg];
  const toolNameById = new Map();

  // Pass everything except the final gold assistant turn
  const history = row.messages.slice(0, -1);
  for (let i = 0; i < history.length; i++) {
    const m = history[i];
    const ts = baseTs + i * 500;
    if (m.role === "user") {
      piMsgs.push({
        role: "user",
        content: String(m.content ?? ""),
        timestamp: ts,
      });
    } else if (m.role === "assistant") {
      const blocks = [];
      if (m.content && String(m.content).trim()) {
        blocks.push({ type: "text", text: String(m.content) });
      }
      const tcs = Array.isArray(m.tool_calls) ? m.tool_calls : [];
      for (const tc of tcs) {
        const tcId = String(tc.id || `call_${i}_${blocks.length}`);
        const fn = tc.function || tc;
        const name = String(fn.name || "");
        let args = fn.arguments ?? {};
        if (typeof args === "string") {
          try {
            args = JSON.parse(args);
          } catch {
            args = {};
          }
        }
        toolNameById.set(tcId, name);
        blocks.push({
          type: "toolCall",
          id: tcId,
          name,
          arguments: args,
        });
      }
      piMsgs.push({
        role: "assistant",
        content: blocks,
        api: model.api,
        provider: model.provider,
        model: model.id,
        usage: {
          input: 0,
          output: 0,
          cacheRead: 0,
          cacheWrite: 0,
          totalTokens: 0,
          cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 },
        },
        stopReason: tcs.length > 0 ? "toolUse" : "stop",
        timestamp: ts,
      });
    } else if (m.role === "tool") {
      const tcId = String(m.tool_call_id || "call_0");
      const toolName = toolNameById.get(tcId) || "click";
      piMsgs.push({
        role: "toolResult",
        toolCallId: tcId,
        toolName,
        content: [{ type: "text", text: String(m.content ?? "") }],
        isError: false,
        timestamp: ts,
      });
    }
  }
  return piMsgs;
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  const piAgent = await import(path.join(PI_ROOT, "dist/index.js"));
  const piAi = await import(
    path.join(PI_ROOT, "node_modules/@earendil-works/pi-ai/dist/index.js")
  );

  const additionalExtensionPaths =
    opts.provider === "pi-claude-tether" ? [TETHER_EXT] : [];

  const services = await piAgent.createAgentSessionServices({
    cwd: process.cwd(),
    resourceLoaderOptions: {
      noExtensions: true,
      additionalExtensionPaths,
      noSkills: true,
      noPromptTemplates: true,
      noThemes: true,
    },
  });
  await piAgent.createAgentSessionFromServices({
    services,
    sessionManager: piAgent.SessionManager.inMemory(),
  });

  const model = services.modelRuntime.getModel(opts.provider, opts.model);
  if (!model) {
    throw new Error(`Model not found: ${opts.provider}/${opts.model}`);
  }

  const { systemPrompt, tools } = loadSchema(opts.jobDescPath);
  const testRows = loadTestRows(opts.testPath);
  const totalRows = opts.limit > 0 ? Math.min(opts.limit, testRows.length) : testRows.length;

  const existing = loadExistingIndex(opts.outPreds);
  const results = new Map(existing);
  const rawResults = new Map();
  if (opts.outRaw) {
    const safeRawRead = resolveSafePath(opts.outRaw);
    if (fs.existsSync(safeRawRead)) {
      for (const line of fs.readFileSync(safeRawRead, "utf8").split(/\r?\n/)) {
        if (!line.trim()) continue;
        try {
          const obj = JSON.parse(line);
          if (typeof obj.index === "number" && !obj.error) {
            rawResults.set(obj.index, obj);
          }
        } catch {
          // ignore
        }
      }
    }
  }

  const pendingIndices = [];
  for (let i = 0; i < totalRows; i++) {
    if (!results.has(i)) pendingIndices.push(i);
  }

  console.log(
    `[frontier-eval] provider=${opts.provider} model=${opts.model} reasoning=${opts.reasoning} total=${totalRows} cached=${results.size} pending=${pendingIndices.length} concurrency=${opts.concurrency}`
  );

  const tWall0 = performance.now();
  let completed = results.size;
  let errorsCount = 0;

  function flushOutputs() {
    const safeOutPreds = resolveSafePath(opts.outPreds);
    fs.mkdirSync(path.dirname(safeOutPreds), { recursive: true });
    const predLines = [];
    for (let i = 0; i < totalRows; i++) {
      if (results.has(i)) predLines.push(JSON.stringify(results.get(i)));
    }
    fs.writeFileSync(safeOutPreds, predLines.join("\n") + (predLines.length ? "\n" : ""), "utf8");
    if (opts.outRaw) {
      const safeOutRaw = resolveSafePath(opts.outRaw);
      fs.mkdirSync(path.dirname(safeOutRaw), { recursive: true });
      const rawLines = [];
      for (let i = 0; i < totalRows; i++) {
        if (rawResults.has(i)) rawLines.push(JSON.stringify(rawResults.get(i)));
      }
      fs.writeFileSync(safeOutRaw, rawLines.join("\n") + (rawLines.length ? "\n" : ""), "utf8");
    }
  }

  async function evalRow(idx) {
    const row = testRows[idx];
    const piMsgs = convertHistoryToPiMessages(row, systemPrompt, tools, model, piAi);
    const ctx = { messages: piMsgs };

    let lastErr = null;
    for (let attempt = 1; attempt <= opts.retries; attempt++) {
      const t0 = performance.now();
      try {
        const stream = services.modelRuntime.models.streamSimple(model, ctx, {
          reasoning: opts.reasoning,
          sessionId: `bip-eval-${opts.model}-${idx}-a${attempt}-${Date.now()}`,
        });
        const res = await stream.result();
        const ms = Number((performance.now() - t0).toFixed(1));
        if (res.stopReason === "error" || res.errorMessage) {
          throw new Error(res.errorMessage || `stopReason=${res.stopReason}`);
        }
        const blocks = Array.isArray(res.content) ? res.content : [];
        const textParts = [];
        const toolCalls = [];
        for (const b of blocks) {
          if (b.type === "text" && b.text && String(b.text).trim()) {
            textParts.push(String(b.text).trim());
          } else if (b.type === "toolCall") {
            let args = b.arguments ?? {};
            if (typeof args === "string") {
              try {
                args = JSON.parse(args);
              } catch {
                args = {};
              }
            }
            toolCalls.push({
              name: String(b.name || ""),
              arguments: args && typeof args === "object" ? args : {},
            });
          }
        }
        const content = textParts.join(" ").trim();
        const predRecord = {
          index: idx,
          content,
          tool_calls: toolCalls,
          latency_ms: ms,
          error: null,
        };
        const rawRecord = {
          ...predRecord,
          stop_reason: res.stopReason || null,
          provider: model.provider,
          model: model.id,
          usage: res.usage || null,
        };
        return { predRecord, rawRecord };
      } catch (err) {
        lastErr = err instanceof Error ? err.message : String(err);
        if (attempt < opts.retries) {
          const backoffMs = 1500 * attempt + Math.floor(Math.random() * 600);
          console.error(
            `[retry] ${opts.model} row=${idx} attempt=${attempt}/${opts.retries} err=${lastErr.slice(0, 140)} sleep=${backoffMs}ms`
          );
          await sleep(backoffMs);
        }
      }
    }

    errorsCount++;
    const predRecord = {
      index: idx,
      content: "",
      tool_calls: [],
      latency_ms: 0.0,
      error: String(lastErr || "unknown_error").slice(0, 200),
    };
    return {
      predRecord,
      rawRecord: {
        ...predRecord,
        stop_reason: "error",
        provider: model.provider,
        model: model.id,
        usage: null,
      },
    };
  }

  let cursor = 0;
  // Warm up 1 row first so provider MCP schema / handoff socket / auth initialize cleanly before concurrency
  if (pendingIndices.length > 0) {
    const firstIdx = pendingIndices[cursor++];
    const { predRecord, rawRecord } = await evalRow(firstIdx);
    results.set(firstIdx, predRecord);
    rawResults.set(firstIdx, rawRecord);
    completed++;
    flushOutputs();
    const elapsed = ((performance.now() - tWall0) / 1000).toFixed(1);
    console.log(
      `[warmup] ${opts.model} ${completed}/${totalRows} errors=${errorsCount} elapsed=${elapsed}s last_ms=${predRecord.latency_ms} calls=${predRecord.tool_calls.length}`
    );
  }

  async function worker() {
    while (true) {
      const pos = cursor++;
      if (pos >= pendingIndices.length) return;
      const idx = pendingIndices[pos];
      const { predRecord, rawRecord } = await evalRow(idx);
      results.set(idx, predRecord);
      rawResults.set(idx, rawRecord);
      completed++;
      if (completed % 10 === 0 || completed === totalRows) {
        flushOutputs();
        const elapsed = ((performance.now() - tWall0) / 1000).toFixed(1);
        console.log(
          `[progress] ${opts.model} ${completed}/${totalRows} errors=${errorsCount} elapsed=${elapsed}s last_ms=${predRecord.latency_ms}`
        );
      }
    }
  }

  const workers = Array.from(
    { length: Math.max(1, Math.min(opts.concurrency, pendingIndices.length || 1)) },
    () => worker()
  );
  await Promise.all(workers);
  flushOutputs();

  const wallSec = Number(((performance.now() - tWall0) / 1000).toFixed(1));
  console.log(
    `[done] ${opts.provider}/${opts.model}: ${results.size}/${totalRows} rows written to ${opts.outPreds} (errors=${errorsCount}, wall=${wallSec}s)`
  );
  process.exit(errorsCount > 0 ? 1 : 0);
}

main().catch((err) => {
  console.error("[fatal]", err);
  process.exit(2);
});
