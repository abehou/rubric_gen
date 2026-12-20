"""Keep local SSE clients connected while the metered upstream buffers a judgment."""
import threading

def install(server, base, interval=90):
    current = threading.local()
    convert = base._chat_payload
    class Handler(server.RequestHandlerClass):
        def do_POST(self):
            self.done = threading.Event()
            self.heartbeat = None
            self.sent = False
            current.handler = self
            try:
                super().do_POST()
            finally:
                self.finish_heartbeat()
                del current.handler

        def finish_heartbeat(self):
            self.done.set()
            if self.heartbeat:
                self.heartbeat.join()

        def tick(self):
            try:
                while not self.done.wait(interval):
                    if not self.sent:
                        self.send_response(200)
                        self.send_header('Content-Type','text/event-stream')
                        self.send_header('Connection','close')
                        self.end_headers()
                        self.close_connection = True
                        self.sent = True
                    self.wfile.write(b': waiting for upstream\n\n')
                    self.wfile.flush()
            except OSError:
                return

        def _send(self, status, body, content_type='application/json'):
            self.finish_heartbeat()
            if not self.sent:
                return super()._send(status, body, content_type)
            if status != 200 or content_type != 'text/event-stream':
                body = b'event: error\ndata: {"type":"error","message":"Upstream judgment failed"}\n\n'
            self.wfile.write(body)
            self.wfile.flush()

    def convert_request(path, request):
        payload = convert(path, request)
        # Only authenticated, validated streaming Responses clients accept SSE comments.
        if path == '/v1/responses' and request.get('stream') is True:
            handler = current.handler
            handler.heartbeat = threading.Thread(target=handler.tick, daemon=True)
            handler.heartbeat.start()
        return payload

    base._chat_payload = convert_request
    server.RequestHandlerClass = Handler
