const novelImport = document.getElementById('novelImport');
const novelImportStatus = document.getElementById('novelImportStatus');
const imageFile = /\.(png|jpe?g|webp)$/i;
const audioFile = /\.(wav|mp3|flac|m4a|ogg)$/i;

function parseNovelBatch(batch) {
  if (batch?.format !== 'novel-tela-v1') throw new Error('请选择转换后的 tela-batch JSON 文件。');
  if (!Array.isArray(batch.shots) || batch.shots.length < 1 || batch.shots.length > 20 ||
      !Array.isArray(batch.refs) || batch.refs.length > 12) throw new Error('分镜或素材数量超出限制。');
  for (const size of [batch.width, batch.height]) {
    if (!Number.isInteger(size) || size < 256 || size > 2048 || size % 64) throw new Error('导入的宽高无效。');
  }
  const files = batch.refs.map(ref => {
    if (typeof ref?.name !== 'string' || typeof ref.data !== 'string') throw new Error('素材字段无效。');
    const kind = imageFile.test(ref.name) ? 'image' : audioFile.test(ref.name) ? 'audio' : '';
    if (!kind) throw new Error(`不支持的素材格式 ${ref.name}`);
    const bytes = Uint8Array.from(atob(ref.data), char => char.charCodeAt(0));
    if (!bytes.length || bytes.length > 20 * 1024 * 1024) throw new Error(`素材大小无效 ${ref.name}`);
    const mime = kind === 'audio' ? 'audio/' + (ref.name.split('.').at(-1).toLowerCase() === 'mp3' ? 'mpeg' : ref.name.split('.').at(-1).toLowerCase())
      : 'image/' + ref.name.split('.').at(-1).toLowerCase().replace(/^jpg$/, 'jpeg');
    return { file: new File([bytes], ref.name, {type: mime}), kind };
  });
  const importedShots = batch.shots.map((shot, index) => {
    if (typeof shot?.prompt !== 'string' || !shot.prompt.trim() || shot.prompt.length > 12000 ||
        !Number.isFinite(shot.duration) || shot.duration < 0.21 || shot.duration > 15.08 ||
        !Array.isArray(shot.refs) || new Set(shot.refs).size !== shot.refs.length ||
        shot.refs.some(ref => !Number.isInteger(ref) || ref < 0 || ref >= files.length)) {
      throw new Error(`镜头 ${index + 1} 的提示词、时长或素材编号无效。`);
    }
    return { prompt: shot.prompt, duration: shot.duration, chain: Boolean(index && shot.chain), refs: shot.refs };
  });
  return { files, importedShots };
}

novelImport.onchange = async () => {
  const file = novelImport.files[0];
  if (!file) return;
  novelImport.disabled = true;
  try {
    if ($('generate').disabled) throw new Error('请等待当前生成任务结束。');
    if (file.size > 100 * 1024 * 1024) throw new Error('JSON 文件超过 100 MB。');
    const batch = JSON.parse(await file.text());
    const { files, importedShots } = parseNovelBatch(batch);
    if ($('generate').disabled) throw new Error('请等待当前生成任务结束。');
    saveShot();
    if ((refs.length || shots.some(shot => shot.prompt.trim())) && !confirm('替换当前编辑器里的分镜和素材？')) return;
    refs.forEach(ref => URL.revokeObjectURL(ref.url));
    refs = files.map(ref => ({ ...ref, url: URL.createObjectURL(ref.file) }));
    shots = importedShots;
    selected = 0;
    $('width').value = batch.width;
    $('height').value = batch.height;
    renderAssets();
    loadShot();
    const numbers = batch.shots.map((shot, index) => shot.idx ?? index + 1).join('、');
    novelImportStatus.textContent = `已导入 ${batch.chapter || ''} 镜头 ${numbers}，${refs.length} 个参考素材`;
  } catch (error) {
    novelImportStatus.textContent = `导入失败：${error.message}`;
  } finally {
    novelImport.value = '';
    novelImport.disabled = false;
  }
};
