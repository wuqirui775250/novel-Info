from request_audit import save_request
"""Route the native Tela API through the existing web entry point."""
import http.client
import json
from urllib.parse import urlsplit

def proxy_native(handler):
    path = urlsplit(handler.path).path
    if not (path == '/health' or path == '/v1/models' or path.startswith('/v1/models/') or path == '/v1/videos' or path.startswith('/v1/videos/')):
        return False
    upstream = http.client.HTTPConnection('127.0.0.1', 8765, timeout=180)
    try:
        length = int(handler.headers.get('Content-Length', '0'))
        if length < 0 or length > 100 * 1024 * 1024:
            handler.send(413, b'{"error":"Request body exceeds 100 MiB"}')
            return True
        body = handler.rfile.read(length) if length else None
        headers = {k: v for k, v in handler.headers.items()
                   if k.lower() not in ('host', 'connection', 'transfer-encoding', 'content-length')}
        if body is not None:
            headers['Content-Length'] = str(len(body))
        receipt_id = save_request(body or b'', handler.headers.get('Content-Type','')) if handler.command == 'POST' and path == '/v1/videos' else None
        upstream.request(handler.command, handler.path, body=body, headers=headers)
        response = upstream.getresponse()
        handler.send_response(response.status)
        if receipt_id: handler.send_header('X-Tela-Request-Id', receipt_id)
        for k, v in response.getheaders():
            if k.lower() not in ('connection', 'transfer-encoding', 'server', 'date'):
                handler.send_header(k, v)
        handler.send_header('Connection', 'close')
        handler.end_headers()
        handler.close_connection = True
        while chunk := response.read(65536):
            handler.wfile.write(chunk)
    except (BrokenPipeError, ConnectionResetError):
        pass
    except (OSError, http.client.HTTPException, ValueError) as exc:
        handler.send(502, json.dumps({'error': 'Tela native API unavailable: ' + str(exc)}).encode())
    finally:
        upstream.close()
    return True
