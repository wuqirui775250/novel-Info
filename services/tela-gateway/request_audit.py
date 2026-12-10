import base64, hashlib, json, os, re, uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(os.environ.get('TELA_AUDIT_DIR', Path(__file__).resolve().parent / 'request-audit'))

def save_request(body, content_type):
    request_id = uuid.uuid4().hex
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(ROOT, 0o700)
    folder = ROOT / request_id
    folder.mkdir(mode=0o700)
    files = []
    def clean(value, field='body'):
        if isinstance(value, dict):
            return {k: clean(v, field + '.' + k) for k,v in value.items()}
        if isinstance(value, list):
            return [clean(v, field + '.' + str(i)) for i,v in enumerate(value)]
        if isinstance(value, str) and value.startswith('data:'):
            m = re.fullmatch(r'data:([^;,]+);base64,([A-Za-z0-9+/=\r\n]+)', value)
            if m:
                data = base64.b64decode(m[2], validate=True)
                ext = {'image/jpeg':'.jpg','image/png':'.png','image/webp':'.webp','audio/wav':'.wav','audio/mpeg':'.mp3','audio/mp4':'.m4a','audio/flac':'.flac','audio/ogg':'.ogg'}.get(m[1], '.bin')
                name = 'reference-' + str(len(files)+1) + ext
                (folder/name).write_bytes(data)
                record = {'field':field, 'filename':name, 'mime':m[1], 'bytes':len(data), 'sha256':hashlib.sha256(data).hexdigest()}
                files.append(record)
                return {'uploaded_file':name, 'mime':m[1], 'bytes':len(data), 'sha256':record['sha256']}
        return value
    try:
        parameters = clean(json.loads(body))
    except Exception as exc:
        (folder/'request-body.bin').write_bytes(body)
        parameters = {'raw_body_file':'request-body.bin','parse_error':str(exc)}
        files.append({'filename':'request-body.bin','bytes':len(body),'mime':content_type})
    receipt = {'id':request_id,'receivedAt':datetime.now(timezone.utc).isoformat(),'contentType':content_type,'bodyBytes':len(body),'parameters':parameters,'files':files}
    (folder/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2))
    return request_id
