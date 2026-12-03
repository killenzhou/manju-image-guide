"""Pair the review UI with the existing Director Review wireless receiver."""
import io
import http.server
import os
import secrets
import sys
import threading
import time
import wave
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

APP = Path(os.environ.get('TX_MIC_APP', '<DIRECTOR_REVIEW_APP_DIR>'))
LIMIT = 48 * 1024**2


class Wireless:
    def __init__(self, setup_port=8774, port=8775):
        self.receiver = None
        self.error = ''
        self.client = {}
        self.lock = threading.Lock()
        self.current = None
        self.code = secrets.token_urlsafe(12)
        self.qr = None
        self.setup_port = setup_port
        self.port = port

    def start(self):
        threading.Thread(target=self._start, daemon=True).start()

    def _start(self):
        try:
            sys.path[:0] = [str(APP), str(APP / 'director_tool_env/Lib/site-packages')]
            import wireless_cert_helper as cert
            import websocket_receiver as existing
            from websockets.datastructures import Headers
            from websockets.http11 import Response
            parent = self

            class Paired(existing.WebSocketReceiver):
                def _start_http_setup_server(self):
                    receiver = self
                    class Setup(http.server.BaseHTTPRequestHandler):
                        def do_GET(self):
                            u = urlsplit(self.path)
                            code = parse_qs(u.query).get('pair', [''])[0]
                            paired = secrets.compare_digest(parent.code, code)
                            if u.path == '/ca.crt':
                                data = Path(receiver._cert_info['root_ca_cert']).read_bytes()
                                content = 'application/x-x509-ca-cert'
                            elif u.path in ('/', '/setup'):
                                text = existing._build_setup_html(receiver.primary_ip,
                                                                  receiver.http_setup_port, receiver.port)
                                if paired:
                                    text = text.replace(receiver.mic_url, parent.url)
                                    before = '<h2>第 1 步：'
                                    text = text.replace(before, f'<a class="btn btn-success" href="{parent.url}">证书已信任：直接打开踏星收音</a><br>{before}', 1)
                                else:
                                    text = text.replace(receiver.mic_url, '#').replace(
                                        '打开无线收音台 (HTTPS)', '信任证书后请回电脑审核页重新扫码')
                                data, content = text.encode('utf-8'), 'text/html; charset=utf-8'
                            else:
                                self.send_error(404)
                                return
                            self.send_response(200)
                            self.send_header('Content-Type', content)
                            self.send_header('Content-Length', str(len(data)))
                            self.send_header('Cache-Control', 'no-store')
                            self.send_header('Referrer-Policy', 'no-referrer')
                            if u.path == '/ca.crt':
                                self.send_header('Content-Disposition', 'attachment; filename="DirectorReviewRootCA.crt"')
                            self.end_headers()
                            self.wfile.write(data)

                        def log_message(self, format, *args):
                            pass

                    try:
                        receiver.http_server = existing._ThreadingHTTPServer((receiver.host, receiver.http_setup_port), Setup)
                        receiver.http_server.serve_forever()
                    except OSError as exc:
                        parent.error = '证书引导未启动：' + str(exc)

                def _process_https_request(self, connection, request):
                    u = urlsplit(request.path)
                    code = parse_qs(u.query).get('pair', [''])[0]
                    paired = secrets.compare_digest(parent.code, code)
                    if request.headers.get('Upgrade', '').lower() == 'websocket':
                        origin = request.headers.get('Origin')
                        if (not paired or u.path != '/ws' or self._clients or
                                origin != f'https://{self.primary_ip}:{self.port}'):
                            return Response(403, 'Forbidden', Headers(), b'Pair from TX review')
                        return None
                    if u.path in ('/mic', '/', '/index.html'):
                        if not paired:
                            return Response(403, 'Forbidden', Headers(), b'Pair from TX review')
                        page = existing._build_mic_html(self.primary_ip, self.http_setup_port, self.port)
                        page = page.replace('location.host}/ws', 'location.host}/ws?pair=' + parent.code)
                        page = page.replace('手机收音台', '踏星无线收音台')
                        return Response(200, 'OK', Headers([('Content-Type','text/html; charset=utf-8'),
                                                            ('Cache-Control','no-store')]), page.encode())
                    return super()._process_https_request(connection, request)

            ip = cert.get_primary_lan_ip()
            if ip == '127.0.0.1':
                raise ValueError('电脑尚未连接可用的局域网')
            self.receiver = Paired(host=ip, port=self.port, http_setup_port=self.setup_port,
                                   on_audio_callback=self.pcm, on_client_status_callback=self.set_client)
            self.receiver.start_server()
            self.qr = cert.make_qr_svg(self.setup_url)
        except Exception as exc:
            self.error = str(exc)

    @property
    def url(self):
        return self.receiver.mic_url + '?pair=' + self.code if self.receiver else ''

    @property
    def setup_url(self):
        return self.receiver.setup_url + '?pair=' + self.code if self.receiver else ''

    def set_client(self, data):
        with self.lock:
            self.client.update(data)
            if not self.client.get('connected'):
                self.client = {}

    def status(self):
        with self.lock:
            r = self.receiver
            ready = bool(r and r.server and r.server_thread.is_alive())
            return dict(ready=ready, connected=bool(self.client.get('connected') and
                        not self.client.get('muted') and self.client.get('mode') == 'pcm'),
                        url=self.url if ready else '', setup=self.setup_url if ready else '',
                        error=self.error or ('收音端口未启动' if r and r.server_thread and
                        not r.server_thread.is_alive() else ''))

    def pcm(self, data, rate):
        with self.lock:
            c = self.current
            if not c or not data or len(data) % 2 or not 8000 <= rate <= 96000:
                return
            if c['rate'] and rate != c['rate']:
                c['error'] = '录到一半更换了收音设备'
                return
            if len(data) + c['buf'].tell() > LIMIT:
                c['error'] = '录音超过大小上限'
                return
            if not c['rate']:
                c['rate'] = rate
                # The first PCM block was acquired before it reached the server.
                c['lead'] = max(0, round((time.perf_counter()-c['start']-len(data)/(2*rate))*1000))
            c['buf'].write(data)

    def begin(self, key, sid):
        if not self.status()['connected']:
            raise ValueError('请先扫码，在 iPhone 选麦克风并开始待命')
        with self.lock:
            if self.current:
                raise ValueError('已有一个镜头正在用 iPhone 录音')
            self.current = dict(key=key, sid=sid, start=time.perf_counter(), rate=0, lead=0,
                                error='', buf=io.BytesIO())
        self.receiver.broadcast_state({'is_recording':True,'status_text':'踏星审核正在录音'})

    def finish(self, key, sid, cancel=False):
        with self.lock:
            c = self.current
            if not c or (c['key'],c['sid']) != (key,sid):
                raise ValueError('录音会话不匹配')
            self.current = None
        self.receiver.broadcast_state({'is_recording':False,'status_text':'踏星审核待机中'})
        if cancel:
            return None, 0
        if c['error'] or not c['rate']:
            raise ValueError(c['error'] or '没有收到 iPhone 音频，请检查手机是否待命')
        out = io.BytesIO()
        with wave.open(out,'wb') as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(c['rate'])
            w.writeframes(c['buf'].getvalue())
        return out.getvalue(), c['lead']
