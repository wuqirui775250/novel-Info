import { createWriteStream } from 'node:fs';
import fs from 'node:fs/promises';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { setTimeout as delay } from 'node:timers/promises';
import { videoSizeFor } from '../shared/index.js';

export const usesTela = (cfg) => cfg?.tela?.enabled === true;
const activeTelaJobs = (globalThis.__infiniteCreationTelaJobs ||= new Map());
export const isTelaRendering = (jobId) => activeTelaJobs.has(jobId);

export async function withTelaJob(jobId, task) {
  if (!jobId) return task();
  activeTelaJobs.set(jobId, (activeTelaJobs.get(jobId) || 0) + 1);
  try {
    return await task();
  } finally {
    const remaining = activeTelaJobs.get(jobId) - 1;
    if (remaining > 0) activeTelaJobs.set(jobId, remaining);
    else activeTelaJobs.delete(jobId);
  }
}

export function telaBaseUrl(cfg) {
  const url = new URL(String(cfg?.tela?.baseUrl || 'http://127.0.0.1:8765').trim());
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash) {
    throw new Error('Tela Base URL 必须是无账号密码、查询参数或片段的 HTTP(S) 地址');
  }
  return url.toString().replace(/\/+$/, '').replace(/\/v1$/, '');
}

async function request(cfg, pathname, { timeoutMs = 20_000, onResponse, ...options } = {}) {
  const token = process.env.IC_TELA_API_KEY;
  const res = await fetch(telaBaseUrl(cfg) + pathname, {
    ...options,
    signal: AbortSignal.timeout(timeoutMs),
    redirect: 'error',
    headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...options.headers },
  });
  onResponse?.(res);
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    throw new Error(`Tela HTTP ${res.status}${data?.error ? `：${errorMessage(data.error)}` : ''}`);
  }
  return res;
}

function errorMessage(error) {
  return String(error?.message || error?.code || error || '服务未返回失败原因').slice(0, 800);
}

export async function checkTela(cfg) {
  const health = await (await request(cfg, '/health', { timeoutMs: 5000 })).json();
  if (health.status !== 'ok') throw new Error('Tela 未就绪：' + errorMessage(health.error || health.status));
  return health;
}

const mime = {
  '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp',
  '.wav': 'audio/wav', '.mp3': 'audio/mpeg', '.flac': 'audio/flac', '.ogg': 'audio/ogg', '.m4a': 'audio/mp4',
};

async function mediaData(filename, projectRoot) {
  const full = await fs.realpath(filename);
  const relative = path.relative(projectRoot, full);
  if (!relative || relative === '..' || relative.startsWith('..' + path.sep) || path.isAbsolute(relative)) {
    throw new Error('Tela 参考素材必须位于当前项目目录内');
  }
  const type = mime[path.extname(filename).toLowerCase()];
  if (!type) throw new Error('Tela 不支持的参考素材格式：' + path.extname(filename));
  return `data:${type};base64,${(await fs.readFile(full)).toString('base64')}`;
}

export async function buildTelaVideoRequest({ prompt, references, firstFrame, lastFrame, projectRoot, duration, resolution, ratio, width, height, seed }) {
  const root = await fs.realpath(projectRoot);
  const tags = { image: 0, audio: 0 };
  const labels = references.map(({ type }) => type === 'audio' ? `<Audio ${++tags.audio}>` : `<Picture ${++tags.image}>`);
  if (firstFrame) labels.push(`<Picture ${++tags.image}>`);
  if (lastFrame) labels.push(`<Picture ${++tags.image}>`);
  const resolvedPrompt = prompt.replace(/__MINIMAX_H3_REF_(\d+)__/g, (token, index) => {
    const label = labels[Number(index) - 1];
    if (!label) throw new Error('Tela 分镜提示词引用了缺少的素材：' + token);
    return label;
  });
  const [w, h] = resolution === 'custom' ? [width, height] : videoSizeFor(resolution, ratio);
  const frames = Math.max(5, Math.round(((Number(duration) || 5) * 24 - 5) / 17) * 17 + 5);
  const body = { prompt: resolvedPrompt, frames, size: `${w}x${h}`, seed, audio: 'generate' };
  if (references.length) body.refs = await Promise.all(references.map(({ filename }) => mediaData(filename, root)));
  if (firstFrame) body.first_frame = await mediaData(firstFrame, root);
  if (lastFrame) body.last_frame = await mediaData(lastFrame, root);
  return body;
}

export async function renderTelaVideo(cfg, body, destination, { timeoutMs = 7_200_000, pollMs = 2000, isAborted, onSubmitted, onProgress, onReceived } = {}) {
  const cancelled = () => {
    if (isAborted?.()) throw Object.assign(new Error('Tela 视频任务已停止等待'), { interrupted: true });
  };
  cancelled();
  const submitted = await request(cfg, '/v1/videos', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), timeoutMs: 90_000,
    onResponse: response => {
      const receipt = response.headers.get('x-tela-request-id');
      if (receipt && /^[a-f0-9]{32}$/.test(receipt)) onReceived?.(receipt);
    },
  });
  const { id } = await submitted.json();
  if (typeof id !== 'string' || !/^vid_[A-Za-z0-9_-]+$/.test(id)) throw new Error('Tela 未返回有效的视频任务 ID');
  const job = '/v1/videos/' + id;
  const temporary = destination + '.' + randomUUID() + '.part';
  const deadline = Date.now() + (timeoutMs || 7_200_000);
  try {
    onSubmitted?.(id);
    let previousProgress;
    for (;;) {
      cancelled();
      if (Date.now() >= deadline) throw new Error('Tela 视频任务超时：' + id);
      const data = await (await request(cfg, job)).json();
      if (data.status === 'completed') break;
      if (data.status === 'failed' || data.status === 'cancelled') throw new Error('Tela 视频生成失败：' + errorMessage(data.error || data.status));
      if (!['queued', 'in_progress'].includes(data.status)) throw new Error('Tela 返回未知任务状态：' + data.status);
      const progress = [data.status, data.progress].join(':');
      if (progress !== previousProgress) onProgress?.(data);
      previousProgress = progress;
      await delay(pollMs);
    }
    cancelled();
    const output = await request(cfg, job + '/content', { timeoutMs: 180_000 });
    if (!output.body || !/^video\/mp4\b/i.test(output.headers.get('content-type') || '')) throw new Error('Tela 未返回 MP4 视频');
    await fs.mkdir(path.dirname(destination), { recursive: true });
    await pipeline(Readable.fromWeb(output.body), createWriteStream(temporary, { flags: 'wx' }));
    cancelled();
    if (!(await fs.stat(temporary)).size) throw new Error('Tela 返回了空视频');
    await fs.rename(temporary, destination);
    return id;
  } finally {
    await fs.rm(temporary, { force: true }).catch(() => {});
    // Tela 允许删除排队或已结束任务。进行中的任务由 Tela 自行收尾。
    await request(cfg, job, { method: 'DELETE', timeoutMs: 5000 }).then((res) => res.body?.cancel()).catch(() => {});
  }
}
