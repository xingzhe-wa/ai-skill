// M2 录屏驱动（桥接恢复后在 node_repl 里跑）：
//   const path = await import("node:path");
//   const { pathToFileURL } = await import("node:url");
//   const ops = await import(pathToFileURL("<skill>/scripts/console_ops.mjs").href);
//   const ctx = await ops.bootstrap();
//   const tab = await ops.ensureConsole(ctx);
//   const plan = JSON.parse(fs.readFileSync("<skill>/steps/recording-277814.json", "utf8"));
//   await recordSegments(tab, plan, "<ui-accept>/recordings");
//   // 产物落 <ui-accept>/recordings/<name>.webm；录完把两段文件 mv 到该目录（outputPath 是工作区相对路径）
import fs from "node:fs";
import path from "node:path";

export async function recordSegments(tab, plan, outDir, workspaceRoot) {
  fs.mkdirSync(outDir, { recursive: true });
  const results = [];
  for (const seg of plan.segments) {
    const job = await tab.recording.start({
      viewport: plan.viewport,
      fps: plan.fps,
      maxDurationMs: seg.maxDurationMs,
      settleMs: plan.settleMs,
      showCursor: plan.showCursor,
      actions: seg.actions,
    });
    // 轮询到 completed（不带 outputPath 的轮询不落盘）
    let status = job;
    const end = Date.now() + 120000;
    while (!["completed", "failed", "cancelled"].includes(status.status) && Date.now() < end) {
      await new Promise((r) => setTimeout(r, 1500));
      status = await tab.recording.status(job.id);
    }
    if (status.status !== "completed") {
      results.push({ seg: seg.name, ok: false, phase: status.phase, error: status.error });
      continue;
    }
    const tmp = path.join(workspaceRoot, "recordings", seg.name + ".webm");
    const done = await tab.recording.status(job.id, { outputPath: tmp });
    const dest = path.join(outDir, seg.name + ".webm");
    fs.mkdirSync(path.dirname(dest), { recursive: true });
    fs.renameSync(done.artifact.path, dest);
    results.push({ seg: seg.name, ok: true, file: dest, durationMs: done.artifact.durationMs, frames: done.artifact.frameCount });
  }
  return results;
}
