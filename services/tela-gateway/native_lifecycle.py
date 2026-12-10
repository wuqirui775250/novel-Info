"""Start and monitor the local native Tela API without spawning duplicates."""
import fcntl
import json
import os
from pathlib import Path
import socket
import subprocess
import threading
import time

_lock = threading.Lock()
_monitor = None
_last_attempt = 0.0

def _is_listening():
    try:
        with socket.create_connection(('127.0.0.1', 8765), timeout=2):
            return True
    except ConnectionRefusedError:
        return False
    except OSError:
        # A slow or unreachable existing listener must not trigger a second model load.
        return True

def _existing_native_alive(root, binary):
    try:
        pid = int((root / 'tela-native.pid').read_text().strip())
        args = Path('/proc', str(pid), 'cmdline').read_bytes().split(b'\0')
        return (Path(os.fsdecode(args[0])).resolve() == Path(binary).resolve()
                and b'serve' in args and b'127.0.0.1:8765' in args)
    except (OSError, ValueError):
        return False

def _log(root, message):
    with (root / 'tela-native.log').open('a') as log:
        log.write('[native-manager] ' + time.strftime('%Y-%m-%d %H:%M:%S') + ' ' + message + '\n')

def ensure_native_running(root, binary, checkpoint):
    global _last_attempt
    root = Path(root)
    with _lock:
        with (root / '.tela-native-start.lock').open('a') as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                if _is_listening():
                    return None
                if _existing_native_alive(root, binary):
                    return None
                if time.monotonic() - _last_attempt < 30:
                    return None
                binary = str(Path(binary).resolve())
                checkpoint = str(Path(checkpoint).resolve())
                if not os.access(binary, os.X_OK) or not Path(checkpoint).is_file():
                    raise RuntimeError('Native Tela executable or checkpoint is unavailable')
                steps = int(os.environ.get('TELA_NATIVE_STEPS', '8'))
                if not 1 <= steps <= 100:
                    raise ValueError('TELA_NATIVE_STEPS must be between 1 and 100')
                _last_attempt = time.monotonic()
                command = [binary, 'serve', '--listen', '127.0.0.1:8765',
                           '--checkpoint', checkpoint, '--quant', 'dit=int8', '--steps', str(steps)]
                with (root / 'tela-native.log').open('a') as log:
                    proc = subprocess.Popen(command, cwd=root, stdin=subprocess.DEVNULL,
                                            stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                (root / 'tela-native.pid').write_text(str(proc.pid))
                _log(root, 'Started native API pid=' + str(proc.pid))
                # Hold the cross-process lock until the new process binds or exits.
                for _ in range(20):
                    if _is_listening() or proc.poll() is not None:
                        break
                    time.sleep(.25)
                return proc
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

def start_native_monitor(root, binary, checkpoint):
    global _monitor
    if _monitor is not None and _monitor.is_alive():
        return _monitor
    def watch():
        process = None
        while True:
            try:
                if process is not None and process.poll() is not None:
                    _log(Path(root), 'Native API exited with code ' + str(process.returncode))
                    process = None
                started = ensure_native_running(root, binary, checkpoint)
                if started is not None:
                    process = started
            except Exception as exc:
                _log(Path(root), 'Native API monitor: ' + str(exc))
            time.sleep(5)
    _monitor = threading.Thread(target=watch, name='tela-native-monitor', daemon=True)
    _monitor.start()
    root = Path(root)
    started = Path('/proc/self/stat').read_text().rsplit(')', 1)[1].split()[19]
    marker = root / 'tela-native-manager.json'
    marker.write_text(json.dumps({'pid': os.getpid(), 'start_time': started, 'version': 1}))
    marker.chmod(0o600)
    return _monitor
