import test from 'node:test';
import assert from 'node:assert/strict';
import { runShotSequence, orderSelectedShots } from '../lib/agent/shot-sequence.js';

test('cross-chapter selection follows chapter order before per-chapter shot numbers', () => {
  const all = [{ id: 'b1', chapter: 'B', idx: 1 }, { id: 'a2', chapter: 'A', idx: 2 }, { id: 'a1', chapter: 'A', idx: 1 }];
  assert.deepEqual(orderSelectedShots(all, ['b1', 'a2', 'a1'], [{ title: 'A' }, { title: 'B' }]).map(s => s.id), ['a1', 'a2', 'b1']);
  assert.throws(() => orderSelectedShots(all, ['a1', 'missing'], []), /不存在/);
  assert.throws(() => orderSelectedShots(all, ['a1', 'a1'], []), /重复/);
});

test('selected shots finish one at a time and continue after an individual failure', async () => {
  const events = [];
  const result = await runShotSequence([{ idx: 1 }, { idx: 3 }, { idx: 8 }], async shot => {
    events.push('start' + shot.idx);
    await new Promise(resolve => setTimeout(resolve, 5));
    events.push('end' + shot.idx);
    if (shot.idx === 3) throw new Error('test failure');
  }, () => false);
  assert.deepEqual(events, ['start1', 'end1', 'start3', 'end3', 'start8', 'end8']);
  assert.equal(result.completed, 2);
  assert.equal(result.failures.length, 1);
});

test('cancelling a sequence keeps completed work and never starts the next shot', async () => {
  let stopped = false;
  const rendered = [];
  const result = await runShotSequence([{ idx: 1 }, { idx: 2 }], async shot => { rendered.push(shot.idx); stopped = true; }, () => stopped);
  assert.deepEqual(rendered, [1]);
  assert.equal(result.completed, 1);
  assert.equal(result.aborted, true);
});
