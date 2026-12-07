#!/usr/bin/env node
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { parseArgs } from "node:util";
import { setTimeout as delay } from "node:timers/promises";
import { plan, packageVersion, sessionState, foreground, videoId, receipt } from "./core.mjs";

const PACKAGE = "com.google.android.youtube";
const options = {
  serial: { type: "string" }, mode: { type: "string" },
  pip: { type: "string", default: "unknown" },
  background: { type: "string", default: "unknown" },
  "expected-version": { type: "string" }, video: { type: "string" },
  apply: { type: "boolean", default: false },
  "official-app-confirmed": { type: "boolean", default: false },
  "transition-file": { type: "string" },
  before: { type: "string" }, after: { type: "string" },
  visual: { type: "string", default: "unknown" }
};
const emit = value => console.log(JSON.stringify(value, null, 2));
function adb(serial, ...args) {
  if (!/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/.test(serial ?? "")) {
    throw new Error("Explicit valid --serial required; use adb devices on the trusted host.");
  }
  try {
    return execFileSync("adb", ["-s", serial, ...args], {
      encoding: "utf8", timeout: 12000, maxBuffer: 8 * 1024 * 1024,
      stdio: ["ignore", "pipe", "pipe"]
    });
  } catch {
    throw new Error("ADB_UNAVAILABLE_OR_COMMAND_FAILED; check authorized device and adb installation.");
  }
}
function observe(serial) {
  const version = packageVersion(adb(serial, "shell", "dumpsys", "package", PACKAGE));
  const state = sessionState(adb(serial, "shell", "dumpsys", "media_session"));
  return {
    schema: "automation.android-playback-observation/v1",
    device: createHash("sha256").update(serial).digest("hex"),
    observedAt: new Date().toISOString(), version, ...state
  };
}
function validateObservation(v) {
  if (v?.schema !== "automation.android-playback-observation/v1" ||
      !/^[a-f0-9]{64}$/.test(v.device ?? "") ||
      !Number.isFinite(Date.parse(v.observedAt))) {
    throw new Error("Invalid observation.");
  }
  return v;
}
function readObservation(path) {
  if (!path) throw new Error("Observation path required.");
  return validateObservation(JSON.parse(readFileSync(path, "utf8")));
}
function requireOfficialApp(v) {
  if (!v["official-app-confirmed"]) {
    throw new Error("Confirm the official YouTube installation with --official-app-confirmed; package name alone is not authenticity proof.");
  }
}
async function main() {
  const { values: v, positionals } = parseArgs({ options, allowPositionals: true });
  if (positionals.length !== 1) throw new Error("Use one command: plan, observe, open, transition, verify.");
  switch (positionals[0]) {
    case "plan":
      emit(plan(v.mode, v)); return;
    case "observe":
      emit(observe(v.serial)); return;
    case "open": {
      const id = videoId(v.video);
      if (!v.apply) throw new Error("Explicit --apply required for a device action.");
      requireOfficialApp(v);
      if (!packageVersion(adb(v.serial, "shell", "dumpsys", "package", PACKAGE))) {
        throw new Error("PROVIDER_VERSION_UNKNOWN; official app missing or changed.");
      }
      const result = adb(v.serial, "shell", "am", "start", "-W", "-a",
        "android.intent.action.VIEW", "-d", "https://www.youtube.com/watch?v=" + id,
        "-p", PACKAGE);
      if (!/^Status:\s*ok\s*$/mi.test(result)) throw new Error("APP_LAUNCH_UNCONFIRMED");
      emit({ status: "APP_LAUNCH_REPORTED", proofCeiling: "Not playback proof." }); return;
    }
    case "transition": {
      const p = plan(v.mode, v);
      if (p.status !== "READY") { emit(p); process.exitCode = 2; return; }
      if (!v.apply || !v["expected-version"]) {
        throw new Error("Require --apply and --expected-version from a fresh observation.");
      }
      requireOfficialApp(v);
      const before = observe(v.serial);
      if (before.version !== v["expected-version"]) {
        emit({ status: "REPROBE_REQUIRED", version: before.version }); process.exitCode = 2; return;
      }
      if (before.state !== "PLAYING" ||
          !foreground(adb(v.serial, "shell", "dumpsys", "activity", "activities"))) {
        emit({ status: "SOURCE_NOT_CONFIRMED_FOREGROUND_PLAYING" }); process.exitCode = 2; return;
      }
      let after;
      try {
        adb(v.serial, "shell", "input", "keyevent", p.action === "sleep" ? "KEYCODE_SLEEP" : "KEYCODE_HOME");
        await delay(4000);
        after = observe(v.serial);
      } catch {
        emit({ status: "TRANSITION_EFFECT_UNKNOWN", before,
          next: "Inspect the device and run observe before attempting another transition; the key event may already have taken effect." });
        process.exitCode = 3;
        return;
      }
      emit({ status: "TRANSITION_REQUESTED", before, after,
        assessment: receipt(v.mode, before, after, "unknown"),
        next: "Confirm the requested visual state and audible playback on the device." });
      return;
    }
    case "verify": {
      let before, after;
      if (v["transition-file"]) {
        if (v.before || v.after) throw new Error("Supply a transition file or separate observations, not both.");
        const data = JSON.parse(readFileSync(v["transition-file"], "utf8"));
        if (data.status !== "TRANSITION_REQUESTED" || data.assessment?.mode !== v.mode) {
          throw new Error("Transition record does not match requested mode or has unknown effect.");
        }
        before = validateObservation(data.before);
        after = validateObservation(data.after);
      } else {
        before = readObservation(v.before);
        after = readObservation(v.after);
      }
      const elapsed = Date.parse(after.observedAt) - Date.parse(before.observedAt);
      if (before.device !== after.device || elapsed <= 0 || elapsed > 600000) {
        throw new Error("Observations must be from the same device within ten minutes, in chronological order.");
      }
      emit(receipt(v.mode, before, after, v.visual)); return;
    }
    default: throw new Error("Unknown command.");
  }
}
main().catch(error => { emit({ status: "BLOCKED", reason: error.message }); process.exitCode = 1; });
