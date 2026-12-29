"""Offline HTTP integration test, with all course contents served over loopback."""
from test_app import fixture, bb, f
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from playwright.sync_api import sync_playwright
from pathlib import Path
import json, threading, tempfile

routes = fixture().routes

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Cookie")!="test=local":
            self.send_error(401)
            return
        entry=routes.get(self.path)
        if entry is None:
            self.send_error(404)
            return
        binary=isinstance(entry,bytes)
        payload=entry if binary else json.dumps(entry).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream" if binary else "application/json")
        self.send_header("Content-Length",str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format, *args):pass

server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
endpoint=f"http://127.0.0.1:{server.server_port}"
real_base=bb.BASE

class LoopbackResponse:
    def __init__(self,response):
        self.inner=response
        assert response.url.startswith(endpoint+"/")
        self.url=real_base + response.url[len(endpoint):]
    def __getattr__(self,key):
        return getattr(self.inner,key)

class Client:
    pages=[]
    def __init__(self,request):
        self.request=self
        self.real=request
    def get(self,url,**kwargs):
        assert url.startswith(real_base + "/")
        return LoopbackResponse(self.real.get(endpoint + url[len(real_base):], **kwargs))

try:
    with sync_playwright() as pw, tempfile.TemporaryDirectory() as tmp:
        request=pw.request.new_context(extra_http_headers={"Cookie":"test=local"})
        try:
            reader=bb.Reader(Client(request),print,threading.Event())
            courses=reader.courses()
            found=[]
            assert reader.scan(courses[0],found.append)==0
            assert len(found)==4
            lib=f.Library(tmp)
            try:
                paths=[lib.save(item,reader.download)[1] for item in found]
                assert all(p.is_file() for p in paths)
                assert paths[2].read_bytes()==b"%PDF-mock lecture"
                print("HTTP loopback passed",len(courses),"courses",len(found),"downloads")
            finally:
                lib.close()
        finally:
            request.dispose()
finally:
    server.shutdown()
    server.server_close()
