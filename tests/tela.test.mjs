import { createServer } from 'node:http';
import { once } from 'node:events';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import assert from 'node:assert/strict';
import test from 'node:test';
import { buildTelaVideoRequest, checkTela, isTelaRendering, renderTelaVideo, withTelaJob } from '../lib/core/tela.js';
import { pickShotFields } from '../lib/core/shot-write.js';

test('Tela translates the original prompt and combines refs with a first and last frame', async (t) => {
  const root = await mkdtemp(path.join(os.tmpdir(), 'ic-tela-assets-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const [image, voice, firstFrame, lastFrame] = ['image.png', 'voice.mp3', 'first.png', 'last.png'].map(file => path.join(root, file));
  await Promise.all([image, voice, firstFrame, lastFrame].map(file => writeFile(file, 'fake input')));
  const input = { projectRoot: root, prompt: '__MINIMAX_H3_REF_1__ __MINIMAX_H3_REF_2__ __MINIMAX_H3_REF_3__ __MINIMAX_H3_REF_4__',
    references: [{ type: 'image', filename: image }, { type: 'audio', filename: voice }], firstFrame, lastFrame,
    duration: 4, resolution: 'custom', width: 1024, height: 576, seed: 42 };
  const body = await buildTelaVideoRequest(input);
  assert.equal(body.prompt, '<Picture 1> <Audio 1> <Picture 2> <Picture 3>');
  assert.equal(body.frames, 90);
  assert.equal(body.size, '1024x576');
  assert.match(body.refs[1], /^data:audio\/mpeg;base64,/);
  assert.match(body.first_frame, /^data:image\/png;base64,/);
  assert.match(body.last_frame, /^data:image\/png;base64,/);
  await assert.rejects(buildTelaVideoRequest({ ...input, prompt: '__MINIMAX_H3_REF_5__' }), /缺少的素材/);
  assert.deepEqual(pickShotFields({ tela_chain: true }).patch, { tela_chain: true });
  assert.ok(pickShotFields({ tela_chain: 'true' }).errors.length);
});

test('Tela API polls, saves video only on success and releases the remote artifact', async (t) => {
  const requests = [];
  let fail = false;
  let count = 0;
  const server = createServer(async (req, res) => {
    const body = [];
    for await (const chunk of req) body.push(chunk);
    requests.push([req.method, req.url, Buffer.concat(body).toString()]);
    const json = (value, status = 200) => { res.writeHead(status, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(value)); };
    if (req.url === '/health') return json({ status: 'ok', version: '0.5.18' });
    if (req.method === 'POST') {
      res.setHeader('X-Tela-Request-Id', 'abcdef0123456789abcdef0123456789');
      return json({ id: 'vid_test' }, 202);
    }
    if (req.method === 'DELETE') return json({ deleted: true });
    if (req.url.endsWith('/content')) { res.writeHead(200, { 'Content-Type': 'video/mp4' }); return res.end('test mp4'); }
    if (fail) return json({ status: 'failed', error: { message: 'GPU out of memory' } });
    const status = ['queued', 'in_progress', 'completed'][count++];
    return json({ status, progress: count * 25 });
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const root = await mkdtemp(path.join(os.tmpdir(), 'ic-tela-render-'));
  t.after(() => { server.close(); return rm(root, { recursive: true, force: true }); });
  const cfg = { tela: { baseUrl: `http://127.0.0.1:${server.address().port}/v1/` } };
  assert.equal((await checkTela(cfg)).version, '0.5.18');
  const output = path.join(root, 'nested', 'shot.mp4');
  const progress = [];
  const body = { prompt: 'hello', frames: 90, refs: ['data:image/png;base64,eA=='], first_frame: 'data:image/png;base64,eQ==' };
  const receipts = [];
  const id = await renderTelaVideo(cfg, body, output, { pollMs: 1, onProgress: item => progress.push(item.status), onReceived: receipt => receipts.push(receipt) });
  assert.deepEqual(receipts, ['abcdef0123456789abcdef0123456789']);
  assert.equal(id, 'vid_test');
  assert.deepEqual(JSON.parse(requests.find(([method]) => method === 'POST')[2]), body);
  assert.deepEqual(progress, ['queued', 'in_progress']);
  assert.equal(await readFile(output, 'utf8'), 'test mp4');
  assert.equal(requests.at(-1)[0], 'DELETE');
  fail = true;
  const failed = path.join(root, 'failed.mp4');
  await assert.rejects(withTelaJob('failure', () => {
    assert.equal(isTelaRendering('failure'), true);
    return renderTelaVideo(cfg, body, failed, { pollMs: 1 });
  }), /GPU out of memory/);
  assert.equal(isTelaRendering('failure'), false);
  await assert.rejects(readFile(failed), { code: 'ENOENT' });
  assert.equal(requests.at(-1)[0], 'DELETE');
});
