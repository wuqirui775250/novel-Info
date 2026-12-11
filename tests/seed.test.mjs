import test from 'node:test';
import assert from 'node:assert/strict';
import { normalizeRenderSeed, normalizeShotSeeds } from '../lib/core/seed.js';

test('render seed accepts safe non-negative integers and treats empty as automatic', () => {
  assert.equal(normalizeRenderSeed(undefined), undefined);
  assert.equal(normalizeRenderSeed(''), undefined);
  assert.equal(normalizeRenderSeed('0'), 0);
  assert.equal(normalizeRenderSeed(Number.MAX_SAFE_INTEGER), Number.MAX_SAFE_INTEGER);
  assert.throws(() => normalizeRenderSeed('-1'), /非负安全整数/);
  assert.throws(() => normalizeRenderSeed('1.5'), /非负安全整数/);
  assert.throws(() => normalizeRenderSeed('abc'), /非负安全整数/);
  assert.throws(() => normalizeRenderSeed(Number.MAX_SAFE_INTEGER + 1), /非负安全整数/);
});

test('shot seed mapping only accepts selected shot IDs and drops empty values', () => {
  assert.deepEqual(normalizeShotSeeds({ a: 123, b: '' }, ['a', 'b']), { a: 123 });
  assert.deepEqual(normalizeShotSeeds(undefined, ['a']), {});
  assert.throws(() => normalizeShotSeeds({ c: 1 }, ['a']), /未选择的分镜/);
  assert.throws(() => normalizeShotSeeds({ a: -1 }, ['a']), /非负安全整数/);
  assert.throws(() => normalizeShotSeeds([], ['a']), /映射的对象/);
});
