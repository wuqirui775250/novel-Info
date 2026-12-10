import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { archiveTelaRequest } from '../lib/core/tela-audit.js';

test('request audit preserves all parameters and exact reference bytes without base64 in manifest', async t => {
  const dir = await mkdtemp(path.join(os.tmpdir(), 'tela-audit-'));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const bytes = Buffer.from([0, 255, 1, 2, 4]);
  const body = { prompt: '<Picture 1> action', frames: 73, size: '512x512', seed: 0, audio: 'none', refs: ['data:image/png;base64,' + bytes.toString('base64')], first_frame: 'data:image/png;base64,' + bytes.toString('base64') };
  const result = await archiveTelaRequest(dir, body);
  assert.equal(result.parameters.seed, 0);
  assert.equal(result.parameters.prompt, body.prompt);
  assert.equal(result.files.length, 2);
  assert.deepEqual(await readFile(path.join(dir, result.files[0].filename)), bytes);
  assert.equal(result.files[0].sha256.length, 64);
  assert.equal(result.parameters.first_frame.uploaded_file, 'first_frame-1.png');
  assert.ok(!(await readFile(path.join(dir, 'request.json'), 'utf8')).includes('base64'));
  assert.equal(body.refs[0].startsWith('data:'), true);
});
