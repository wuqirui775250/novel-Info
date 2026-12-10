import fs from 'node:fs/promises';
import path from 'node:path';
import { createHash } from 'node:crypto';

// Keep the actual upload bytes, while making parameters readable without base64.
export async function archiveTelaRequest(directory, body) {
  await fs.mkdir(directory, { recursive: true });
  const files = [];
  const save = async (value, field, index = 0) => {
    if (typeof value !== 'string') return value;
    const match = /^data:([^;,]+);base64,([A-Za-z0-9+/=\r\n]+)$/.exec(value);
    if (!match) return value;
    const ext = { 'image/png': '.png', 'image/jpeg': '.jpg', 'image/webp': '.webp', 'audio/wav': '.wav', 'audio/mpeg': '.mp3', 'audio/flac': '.flac', 'audio/ogg': '.ogg', 'audio/mp4': '.m4a' }[match[1]] || '.bin';
    const filename = field + '-' + (index + 1) + ext;
    const bytes = Buffer.from(match[2], 'base64');
    await fs.writeFile(path.join(directory, filename), bytes);
    const file = { field, index, filename, mime: match[1], bytes: bytes.length, sha256: createHash('sha256').update(bytes).digest('hex') };
    files.push(file);
    return { uploaded_file: filename, mime: file.mime, bytes: file.bytes, sha256: file.sha256 };
  };
  const parameters = { ...body };
  if (body.refs) parameters.refs = await Promise.all(body.refs.map((v, i) => save(v, 'refs', i)));
  for (const field of ['first_frame', 'last_frame']) if (body[field]) parameters[field] = await save(body[field], field);
  const manifest = { createdAt: new Date().toISOString(), parameters, files };
  await fs.writeFile(path.join(directory, 'request.json'), JSON.stringify(manifest, null, 2));
  return manifest;
}
