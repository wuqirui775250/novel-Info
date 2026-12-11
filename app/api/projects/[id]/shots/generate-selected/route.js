import { NextResponse } from 'next/server';
import { Shots, Projects } from '@/lib/core/index.js';
import { startSelectedShotVideoJob, activeJobOfChapter } from '@/lib/agent/index.js';
import { broadcast } from '@/lib/ws.js';
import { normalizeShotSeeds } from '@/lib/core/seed.js';

export const dynamic = 'force-dynamic';
export async function POST(req, { params }) {
  const { id } = await params;
  if (!Projects.get(id)) return NextResponse.json({ error: '项目不存在' }, { status: 404 });
  const body = await req.json().catch(() => null);
  const ids = body?.shotIds;
  if (!Array.isArray(ids) || !ids.length || ids.length > 200 || ids.some(x => typeof x !== 'string') || new Set(ids).size !== ids.length)
    return NextResponse.json({ error: '请选择 1–200 个分镜' }, { status: 400 });
  const shots = ids.map(sid => Shots.get(sid));
  if (shots.some(s => !s || s.project_id !== id)) return NextResponse.json({ error: '分镜不存在' }, { status: 404 });
  if (shots.some(s => activeJobOfChapter(id, s.chapter)))
    return NextResponse.json({ error: '所选章节已有任务，请等待结束或先停止' }, { status: 409 });
  try {
    const seeds = normalizeShotSeeds(body?.seeds, ids);
    return NextResponse.json(startSelectedShotVideoJob({ projectId: id, shotIds: ids, seeds, onProgress: broadcast }));
  } catch (e) { return NextResponse.json({ error: e.message }, { status: 400 }); }
}
