"""Local Ubuntu Docker Engine launcher. Keep Ollama listening on localhost."""
import http.client
import ipaddress
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Relay(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path not in ('/api/chat', '/api/embed'):
            return self.send_error(404)
        size = int(self.headers.get('Content-Length', '0'))
        if not 0 < size <= 1048576:
            return self.send_error(400)
        upstream = http.client.HTTPConnection('127.0.0.1', 11434, timeout=160)
        try:
            upstream.request('POST', self.path, self.rfile.read(size),
                             {'Content-Type': 'application/json'})
            response = upstream.getresponse()
            self.send_response(response.status)
            self.send_header('Content-Type', response.getheader('Content-Type', 'application/json'))
            self.end_headers()
            while block := response.read1(16384):
                self.wfile.write(block)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            upstream.close()


if __name__ == '__main__':
    gateway = ipaddress.IPv4Address(sys.argv[1])
    if not gateway.is_private or gateway.is_unspecified or gateway.is_loopback:
        sys.exit('Expected a private local Docker bridge address.')
    with ThreadingHTTPServer((str(gateway), 11435), Relay) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        os.environ['OLLAMA_URL'] = f'http://{gateway}:11435'
        try:
            subprocess.run([sys.executable, 'run.py', 'start'], check=True)
            print('NimbusDesk is running. Keep this terminal open. Ctrl+C to stop.', flush=True)
            threading.Event().wait()
        except KeyboardInterrupt:
            subprocess.run([sys.executable, 'run.py', 'stop'], check=True)
        finally:
            server.shutdown()
