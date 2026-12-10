"""Deploy an already-built Studio image, preserving the current container settings."""
import argparse
import copy
import http.client
import json
import shutil
import socket
import sqlite3
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


class DockerConnection(http.client.HTTPConnection):
    def __init__(self):
        super().__init__('localhost', timeout=90)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect('/var/run/docker.sock')


def docker_api(method, path, body=None):
    conn = DockerConnection()
    data = None if body is None else json.dumps(body).encode()
    conn.request(method, path, body=data, headers={'Content-Type': 'application/json'})
    response = conn.getresponse()
    content = response.read()
    conn.close()
    if response.status >= 400:
        raise RuntimeError('Docker API ' + str(response.status) + ': ' + content.decode()[:500])
    return json.loads(content) if content else {}


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def read_api(path, body=None):
    req = urllib.request.Request('http://127.0.0.1:4600/novel' + path,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'})
    try:
        response = OPENER.open(req, timeout=10)
    except urllib.error.HTTPError as exc:
        response = exc
    data = response.read()
    return response.code, data


def wait_ready():
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            status, _ = read_api('/api/health')
            if status == 200:
                return
        except (OSError, TimeoutError):
            pass
        time.sleep(2)
    raise RuntimeError('Studio did not become ready in 90 seconds')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--image', required=True)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    old = docker_api('GET', '/containers/novel-info/json')
    image = docker_api('GET', '/images/' + urllib.parse.quote(args.image, safe='') + '/json')
    assert image['Architecture'] == 'amd64', 'Expected Linux AMD64 image'
    assert image['Config']['Labels'].get('org.opencontainers.image.revision') == args.revision
    assert old['HostConfig']['NetworkMode'] == 'host', 'Unexpected network configuration'
    prefix = dict(e.split('=', 1) for e in old['Config']['Env'] if '=' in e).get('NEXT_PUBLIC_IC_BASE_PATH')
    assert prefix == '/novel', 'Unexpected Studio prefix'
    projects = []
    page = 1
    while True:
        status, data = read_api('/api/projects?pageSize=100&page=' + str(page))
        assert status == 200
        result = json.loads(data)
        projects.extend(result.get('items', []) if isinstance(result, dict) else result)
        if not isinstance(result, dict) or not result.get('hasMore'):
            break
        page += 1
    for project in projects:
        status, data = read_api('/api/projects/' + project['id'] + '/jobs')
        assert status == 200
        jobs = json.loads(data)
        if isinstance(jobs, dict):
            jobs = jobs.get('items', jobs.get('jobs', []))
        assert not any(j['status'] in ('running', 'queued') for j in jobs), 'Active generation jobs exist'
    print('PREFLIGHT_OK', 'projects=' + str(len(projects)), flush=True)
    if not args.apply:
        return

    stamp = time.strftime('%Y%m%d-%H%M%S')
    backup = Path('/root/studio-tela-deployment') / stamp
    backup.mkdir(parents=True, mode=0o700)
    config_file = backup / 'previous-container.json'
    config_file.write_text(json.dumps(old))
    config_file.chmod(0o600)
    for mount in old['Mounts']:
        if mount['Destination'] != '/data':
            continue
        source = Path(mount['Source'])
        db = source / 'ic.db'
        if db.exists():
            with sqlite3.connect('file:' + str(db) + '?mode=ro', uri=True) as live:
                with sqlite3.connect(backup / 'ic.db') as snapshot:
                    live.backup(snapshot)
        if (source / 'config.json').exists():
            shutil.copy2(source / 'config.json', backup / 'config.json')
            (backup / 'config.json').chmod(0o600)

    new_config = copy.deepcopy(old['Config'])
    new_config['Image'] = args.image
    new_config['Hostname'] = ''
    new_config['Labels'] = {**(new_config.get('Labels') or {}), **(image['Config'].get('Labels') or {})}
    new_config['HostConfig'] = old['HostConfig']
    candidate_name = 'novel-info-next-' + stamp
    new_id = docker_api('POST', '/containers/create?name=' + candidate_name, new_config)['Id']
    static_root = Path('/var/www/infinite-creation-novel/static')
    assert static_root.is_dir(), 'Nginx static directory is missing'
    subprocess.run(['docker', 'cp', new_id + ':/app/.next/static/.', str(static_root)], check=True)
    old_id = old['Id']
    rollback_name = 'novel-info-before-' + stamp
    old_stopped = False
    old_renamed = False
    new_renamed = False
    try:
        docker_api('POST', '/containers/' + old_id + '/stop?t=30')
        old_stopped = True
        docker_api('POST', '/containers/' + old_id + '/rename?name=' + rollback_name)
        old_renamed = True
        docker_api('POST', '/containers/' + new_id + '/rename?name=novel-info')
        new_renamed = True
        docker_api('POST', '/containers/' + new_id + '/start')
        wait_ready()
        assert read_api('')[0] == 200, 'Studio page check failed'
        invalid_status = None
        if projects:
            invalid_status, _ = read_api('/api/projects/' + projects[0]['id'] + '/shots/generate-selected', {})
            assert invalid_status == 400, 'Batch API did not reject an empty selection'
        current = docker_api('GET', '/containers/' + new_id + '/json')
        environment = lambda values: dict(item.split('=', 1) for item in values if '=' in item)
        previous_env = environment(old['Config']['Env'])
        current_env = environment(current['Config']['Env'])
        assert all(current_env.get(key) == value for key, value in previous_env.items()), 'An existing environment setting changed'
        mounts = lambda info: sorted((mount['Source'], mount['Destination'], mount['RW']) for mount in info['Mounts'])
        assert mounts(old) == mounts(current), 'A data mount changed'
        root = Path('/proc') / str(current['State']['Pid']) / 'root/app'
        assert (root / 'app/api/projects/[id]/shots/generate-selected/route.js').is_file()
        build_id = (root / '.next/BUILD_ID').read_text().strip()
        report = {'image': args.image, 'imageId': image['Id'], 'revision': args.revision,
                  'containerId': new_id, 'rollbackContainer': rollback_name, 'backup': str(backup),
                  'buildId': build_id, 'healthStatus': 200, 'batchValidationStatus': invalid_status,
                  'completedAt': time.strftime('%Y-%m-%d %H:%M:%S')}
        (backup / 'deployment.json').write_text(json.dumps(report, indent=2))
        Path('/root/studio-tela-deployment/latest.json').write_text(json.dumps(report, indent=2))
        print('DEPLOYMENT_VERIFIED', json.dumps(report), flush=True)
    except Exception:
        if old_stopped:
            try:
                docker_api('POST', '/containers/' + new_id + '/stop?t=10')
                if new_renamed:
                    docker_api('POST', '/containers/' + new_id + '/rename?name=novel-info-failed-' + stamp)
                if old_renamed:
                    docker_api('POST', '/containers/' + old_id + '/rename?name=novel-info')
                docker_api('POST', '/containers/' + old_id + '/start')
                wait_ready()
                print('ROLLED_BACK_TO_PREVIOUS_CONTAINER', flush=True)
            except Exception as rollback_error:
                print('ROLLBACK_ERROR', str(rollback_error), flush=True)
        raise


if __name__ == '__main__':
    main()
