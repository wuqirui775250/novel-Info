import base64, json, os, re, shutil, subprocess, threading, uuid
from native_proxy import proxy_native
from native_lifecycle import start_native_monitor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get('TELA_JOB_DIR', HERE / 'jobs')).resolve()
ROOT.mkdir(parents=True, exist_ok=True)
legacy_bin = Path('/root/tela-runtime/bin/tela')
BIN = os.environ.get('TELA_BIN', str(legacy_bin) if os.access(legacy_bin, os.X_OK) else 'tela')
MODEL = os.environ.get('TELA_INT8_MODEL', '/root/ComfyUI/models/diffusion_models/MiniMax/minimax_h3_ref2va_pruned_int8_convrot.safetensors')
jobs = {p.name: {'status': 'done'} for p in ROOT.iterdir() if p.is_dir() and re.fullmatch(r'[0-9a-f]{32}', p.name) and (p/'output.mp4').is_file()}
lock = threading.Lock()

def execute(jid, data, folder):
    try:
        refs=[]
        for i, ref in enumerate(data['refs']):
            raw=base64.b64decode(ref['data'], validate=True)
            if len(raw)>20*1024*1024: raise ValueError('素材超过 20 MB')
            ext=Path(ref['name']).suffix.lower()
            if ext not in ('.png','.jpg','.jpeg','.webp','.wav','.mp3','.flac','.m4a','.ogg'): raise ValueError('素材格式不支持')
            p=folder / ('ref%d%s'%(i+1,ext)); p.write_bytes(raw); refs.append(str(p))
        shots=[]
        for i,s in enumerate(data['shots']):
            shot={'prompt':s['prompt'],'frames':s['frames'],'seed':data['seed']+i if data['seed'] >= 0 else -1,'chain':bool(i and s['chain'])}
            selected_refs=[refs[n] for n in s['refs']]
            if selected_refs: shot['ref']=selected_refs
            if i and s['chain']: shot['first_frame']='prev'
            shots.append(shot)
        story=folder/'storyboard.json'; story.write_text(json.dumps(shots,ensure_ascii=False),encoding='utf8')
        model=MODEL if data['model']=='int8' else 'Cobijada_H3_Hybrid_Uncensored_pruned_hybrid_BF16_pruned.safetensors'
        cmd=[BIN,'render','--checkpoint',model,'--quant','dit='+data['model'],'--size',f"{data['width']}x{data['height']}",'--steps',str(data['steps']),'--audio',data['audio'],'--shots','@'+str(story),'-o',str(folder/'output.mp4')]
        with (folder/'render.log').open('w') as log:
            proc=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL)
        jobs[jid]['status']='done' if proc.returncode==0 and (folder/'output.mp4').is_file() else 'failed'
    except Exception as e:
        jobs[jid]['status']='failed'; (folder/'render.log').write_text(str(e))

class Handler(BaseHTTPRequestHandler):
    def send(self,code,body,typ='application/json'):
        self.send_response(code); self.send_header('Content-Type',typ); self.send_header('Content-Length',str(len(body))); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if proxy_native(self): return
        path=urlparse(self.path).path
        if path == '/':
            return self.send(200, (HERE / 'tela_director.html').read_bytes(), 'text/html; charset=utf-8')
        if path == '/tela-import.js':
            return self.send(200, (HERE / 'tela-import.js').read_bytes(), 'text/javascript; charset=utf-8')
        m=re.fullmatch(r'/api/jobs/([0-9a-f]{32})',path)
        if m and m[1] in jobs:
            jid=m[1]; p=ROOT/jid/'render.log'; log=p.read_text(errors='replace') if p.exists() else ''
            return self.send(200,json.dumps({'status':jobs[jid]['status'],'log':log},ensure_ascii=False).encode())
        m=re.fullmatch(r'/output/([0-9a-f]{32})',path)
        if m and m[1] in jobs and jobs[m[1]]['status']=='done':
            p=ROOT/m[1]/'output.mp4'; self.send_response(200); self.send_header('Content-Type','video/mp4'); self.send_header('Content-Length',str(p.stat().st_size)); self.end_headers()
            with p.open('rb') as f:
                while b:=f.read(1024*1024): self.wfile.write(b)
            return
        self.send(404,b'{}')
    def do_POST(self):
        if proxy_native(self): return
        if self.path!='/api/jobs': return self.send(404,b'{}')
        try:
            length=int(self.headers.get('Content-Length','0'))
            if length<=0 or length>100*1024*1024: raise ValueError('请求大小超出限制')
            d=json.loads(self.rfile.read(length)); shots=d['shots']; refs=d['refs']
            if not 1<=len(shots)<=20 or len(refs)>12 or any(not isinstance(s.get('prompt'),str) or not s['prompt'].strip() or len(s['prompt'])>12000 for s in shots): raise ValueError('分镜或参考图数量无效')
            if d['model'] not in ('int8','bf16') or d['audio'] not in ('generate','none'): raise ValueError('设置无效')
            for s in shots:
                if type(s.get('frames')) is not int or not 5<=s['frames']<=362 or (s['frames']-5)%17: raise ValueError('镜头帧数无效')
                if not isinstance(s.get('refs'),list) or len(set(s['refs']))!=len(s['refs']) or any(type(i) is not int or i<0 or i>=len(refs) for i in s['refs']): raise ValueError('镜头素材选择无效')
            for k,lo,hi in [('width',256,2048),('height',256,2048),('steps',1,100),('seed',-1,2147483600)]:
                if type(d[k]) is not int or not lo<=d[k]<=hi: raise ValueError(k+' 超出范围')
            if d['width']%64 or d['height']%64: raise ValueError('宽高必须为 64 的倍数')
            if not shutil.which(BIN):
                return self.send(503, json.dumps({'error': '找不到 Tela CLI，请在启动服务时配置 TELA_BIN 或将 tela 加入 PATH。'}, ensure_ascii=False).encode('utf-8'))
            with lock:
                if any(j['status']=='running' for j in jobs.values()): raise ValueError('已有任务运行中')
                jid=uuid.uuid4().hex; folder=ROOT/jid; folder.mkdir(); jobs[jid]={'status':'running'}
                threading.Thread(target=execute,args=(jid,d,folder),daemon=True).start()
            self.send(200,json.dumps({'id':jid}).encode())
        except Exception as e: self.send(400,json.dumps({'error':str(e)},ensure_ascii=False).encode())

    def do_DELETE(self):
        if proxy_native(self): return
        self.send(404,b'{}')

if __name__ == '__main__':
    start_native_monitor(HERE, BIN, MODEL)
    host = os.environ.get('TELA_HOST', '127.0.0.1')
    port = int(os.environ.get('TELA_PORT', '8189'))
    ThreadingHTTPServer((host, port), Handler).serve_forever()
