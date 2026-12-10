export async function runShotSequence(shots, render, isAborted) {
  const failures = [];
  let completed = 0;
  for (const shot of shots) {
    if (isAborted()) break;
    try { await render(shot); completed++; }
    catch (e) {
      if (isAborted() || e.interrupted) break;
      failures.push('第 ' + shot.idx + ' 镜：' + e.message);
    }
  }
  return { completed, failures, aborted: isAborted() };
}
