// 渲染种子统一校验：空值表示沿用渲染端自动随机，非空值必须是可复现的安全非负整数。
export function normalizeRenderSeed(value, { field = 'seed' } = {}) {
  if (value === undefined || value === null || value === '') return undefined;
  if (typeof value === 'string' && !/^\d+$/.test(value.trim())) {
    throw new Error(field + ' 必须是非负安全整数');
  }
  const n = Number(value);
  if (!Number.isSafeInteger(n) || n < 0) throw new Error(field + ' 必须是非负安全整数');
  return n;
}

export function normalizeShotSeeds(seeds, shotIds) {
  if (seeds === undefined || seeds === null) return {};
  if (!seeds || typeof seeds !== 'object' || Array.isArray(seeds)) throw new Error('seeds 必须是按分镜 ID 映射的对象');
  const allowed = new Set(shotIds);
  const out = {};
  for (const [shotId, value] of Object.entries(seeds)) {
    if (!allowed.has(shotId)) throw new Error('seeds 包含未选择的分镜');
    const seed = normalizeRenderSeed(value, { field: 'seeds[' + shotId + ']' });
    if (seed !== undefined) out[shotId] = seed;
  }
  return out;
}
