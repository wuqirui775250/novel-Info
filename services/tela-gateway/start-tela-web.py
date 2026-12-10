#!/usr/bin/env python3
"""Start the gateway, native API monitor, request audit and readiness checks."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

OPENER = build_opener(ProxyHandler({}))

def started(pid):
    try:
        return Path('/proc',str(pid),'stat').read_text().rsplit(')',1)[1].split()[19]
    except OSError:
        return None

def listener_targets(port):
    targets = set()
    for name in ('tcp','tcp6'):
        p=Path('/proc/net')/name
        if not p.exists(): continue
        for row in p.read_text().splitlines()[1:]:
            fields=row.split()
            if fields[3]=='0A' and int(fields[1].rsplit(':',1)[1],16)==port:
                targets.add('socket:['+fields[9]+']')
    return targets

def listeners(port, retries=1):
    targets=listener_targets(port)
    owners={}; observed=set()
    for process in Path('/proc').iterdir():
        if not process.name.isdecimal() or not targets: continue
        pid=int(process.name);stamp=started(pid)
        if stamp is None: continue
        matches=set()
        try:
            for fd in (process/'fd').iterdir():
                try: target=os.readlink(fd)
                except OSError: continue
                if target in targets: matches.add(target)
        except OSError: continue
        if matches and started(pid)==stamp:
            owners[pid]=stamp;observed.update(matches)
    current=listener_targets(port)
    if not current:
        return {}
    if not current.issubset(observed):
        if retries:
            return listeners(port,retries-1)
        raise RuntimeError('Cannot identify every listener on port '+str(port))
    return owners

def is_gateway(pid,root):
    try:
        args=Path('/proc',str(pid),'cmdline').read_bytes().split(b'\0')
        cwd=Path('/proc',str(pid),'cwd').resolve()
        for arg in args[1:]:
            p=Path(os.fsdecode(arg))
            if p.name=='tela_web.py' and (p if p.is_absolute() else cwd/p).resolve()==root/'tela_web.py':
                return True
    except OSError: pass
    return False

def managed(pid,root):
    try:
        marker=json.loads((root/'tela-native-manager.json').read_text())
        return marker.get('pid')==pid and marker.get('start_time')==started(pid) and marker.get('version')==1
    except (OSError,ValueError): return False

def native_health():
    try:
        with OPENER.open('http://127.0.0.1:8765/health',timeout=3) as response:
            return json.load(response)
    except (URLError,OSError,ValueError): return {}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--restart',action='store_true',help='Restart only this directory\'s gateway; keep the native API alive')
    parser.add_argument('--timeout',type=int,default=180,help='Seconds to wait for model readiness')
    options=parser.parse_args()
    if options.timeout<1: raise RuntimeError('--timeout must be positive')
    root=Path(__file__).resolve().parent
    port=int(os.environ.get('TELA_PORT','8188'))
    if not 1<=port<=65535 or port==8765: raise RuntimeError('TELA_PORT must be 1–65535 and must differ from 8765')
    host=os.environ.get('TELA_HOST','0.0.0.0')
    bind_ips={item[4][0] for item in socket.getaddrinfo(host,port,socket.AF_INET)}
    for name in ('tela_web.py','native_proxy.py','native_lifecycle.py','request_audit.py','tela_director.html','tela-import.js'):
        if not (root/name).is_file(): raise RuntimeError('Missing required file: '+str(root/name))
    explicit=os.environ.get('TELA_BIN')
    binary=shutil.which(explicit) if explicit else None
    if not explicit:
        for candidate in ['/root/tela-runtime/releases/v0.5.18-cu134/bin/tela',shutil.which('tela'),'/root/tela-runtime/bin/tela']:
            if candidate and os.access(candidate,os.X_OK): binary=candidate;break
    if not binary: raise RuntimeError('Set TELA_BIN to the native Tela executable')
    version=subprocess.run([binary,'--version'],capture_output=True,text=True,timeout=10)
    match=re.search(r'(?<!\d)(\d+)\.(\d+)\.(\d+)',version.stdout+version.stderr)
    if version.returncode or not match or tuple(map(int,match.groups()))<(0,5,18):
        raise RuntimeError('Tela 0.5.18 or newer is required for the native video API')
    model_candidates=[os.environ.get('TELA_INT8_MODEL'),
        '/root/ComfyUI/models/diffusion_models/MiniMax/minimax_h3_ref2va_pruned_int8_convrot.safetensors',
        '/chenyudata/ComfyUI/models/diffusion_models/MiniMax/minimax_h3_ref2va_pruned_int8_convrot.safetensors']
    model=next((Path(p).resolve() for p in model_candidates if p and Path(p).is_file()),None)
    if model is None: raise RuntimeError('Set TELA_INT8_MODEL to an existing readable H3 checkpoint')
    owners=listeners(port)
    if any(not is_gateway(pid,root) for pid in owners):
        raise RuntimeError('Port '+str(port)+' belongs to another service; no process was stopped')
    restart=options.restart or any(not managed(pid,root) for pid in owners)
    if owners and restart:
        health=native_health()
        if health.get('jobs_in_progress',0) or health.get('jobs_queued',0):
            raise RuntimeError('Native video jobs are active; retry gateway restart after they finish')
        for pid in owners:
            for process in Path('/proc').iterdir():
                if not process.name.isdecimal(): continue
                try:
                    stat=(process/'stat').read_text().rsplit(')',1)[1].split()
                    args=(process/'cmdline').read_bytes().split(b'\0')
                    if int(stat[1])==pid and b'render' in args:
                        raise RuntimeError('A legacy CLI render is active; wait for it before restarting')
                except OSError: pass
        for pid,stamp in owners.items():
            if started(pid)==stamp:
                os.kill(pid,signal.SIGTERM)
                print('Restarting gateway PID '+str(pid),flush=True)
        deadline=time.monotonic()+8
        while listeners(port) and time.monotonic()<deadline: time.sleep(.2)
        if listeners(port): raise RuntimeError('Gateway did not stop; no forced termination was attempted')
        owners={}
    log_path=root/'tela_web.log'
    if not owners:
        env=dict(os.environ,TELA_BIN=str(Path(binary).resolve()),TELA_INT8_MODEL=str(model),
                 TELA_HOST=host,TELA_PORT=str(port),TELA_JOB_DIR=str(Path(os.environ.get('TELA_JOB_DIR',root/'jobs')).resolve()))
        with log_path.open('a') as log:
            log.write('\n=== '+time.strftime('%Y-%m-%d %H:%M:%S')+' unified Python startup ===\n');log.flush()
            process=subprocess.Popen([sys.executable,'-B',str(root/'tela_web.py')],cwd=root,env=env,
                                     stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        pid=process.pid
        (root/'tela_web.pid').write_text(str(pid))
        print('Started gateway PID '+str(pid)+' on '+host+':'+str(port),flush=True)
    else:
        process=None;pid=next(iter(owners));print('Reusing managed gateway PID '+str(pid),flush=True)
    probe_host='127.0.0.1' if '0.0.0.0' in bind_ips or '127.0.0.1' in bind_ips else sorted(bind_ips)[0]
    deadline=time.monotonic()+options.timeout
    previous=None
    while time.monotonic()<deadline:
        if process is not None and process.poll() is not None:
            raise RuntimeError('Gateway exited; see '+str(log_path))
        try:
            with OPENER.open('http://'+probe_host+':'+str(port)+'/tela-import.js',timeout=2) as response:
                web_ready=response.status==200 and response.read()==(root/'tela-import.js').read_bytes()
            with OPENER.open('http://'+probe_host+':'+str(port)+'/health',timeout=3) as response:
                health=json.load(response)
            state=health.get('status','unknown')
            if web_ready and state=='ok' and health.get('ready') is True and managed(pid,root):
                print('READY: gateway '+str(port)+' + native API 127.0.0.1:8765; Tela '+str(health.get('version')),flush=True)
                print('Request uploads are privately archived. Logs: tela_web.log and tela-native.log',flush=True)
                return
        except (URLError,OSError,ValueError): state='starting'
        if state!=previous:
            print('Waiting for native API/model: '+state,flush=True);previous=state
        time.sleep(1)
    raise RuntimeError('Services remain in the background but are not fully ready; see '+str(root/'tela-native.log'))

if __name__=='__main__':
    try: main()
    except (RuntimeError,ValueError,OSError) as exc:
        print('STARTUP FAILED: '+str(exc),file=sys.stderr)
        sys.exit(1)
