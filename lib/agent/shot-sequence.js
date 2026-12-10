export function orderSelectedShots(allShots, shotIds, chapters) {
  const wanted = new Set(shotIds);
  const order = new Map(chapters.map((chapter, index) => [chapter.title, index]));
  const shots = allShots.filter(shot => wanted.has(shot.id));
  if (!shots.length || shots.length !== shotIds.length) throw new Error('选择包含重复或不存在的分镜');
  return shots.sort((a, b) =>
    (order.get(a.chapter) ?? Number.MAX_SAFE_INTEGER) - (order.get(b.chapter) ?? Number.MAX_SAFE_INTEGER) || a.idx - b.idx);
}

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
