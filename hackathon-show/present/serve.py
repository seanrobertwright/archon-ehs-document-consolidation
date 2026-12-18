"""Serves the presenting pages on http://127.0.0.1:<port> (local only, default 8917) so the presenter window can drive the
main window. Double-click START-PRESENTING.bat (Windows) or run ./start-presenting.sh, or: python serve.py [--port N] [--no-open].
Uses only the standard library. Ctrl+C to stop."""
import functools, http.server, os, socketserver, sys, threading, webbrowser

PORT = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8917
HERE = os.path.dirname(os.path.abspath(__file__))


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def end_headers(self):
        self.send_header("Cache-Control", "no-store"); super().end_headers()


def main():
    handler = functools.partial(Quiet, directory=HERE)
    try:
        socketserver.ThreadingTCPServer.allow_reuse_address = False
        httpd = socketserver.ThreadingTCPServer(("127.0.0.1", PORT), handler)
    except OSError:
        print(f"Port {PORT} is busy: the server is probably already running. Opening the pages anyway.")
        httpd = None
    if "--no-open" not in sys.argv:
        webbrowser.open(f"http://127.0.0.1:{PORT}/presenter.html")
        webbrowser.open(f"http://127.0.0.1:{PORT}/index.html")
    if httpd:
        print(f"Serving http://127.0.0.1:{PORT}/  (main: index.html, presenter: presenter.html). Ctrl+C to stop.")
        httpd.serve_forever()


if __name__ == "__main__":
    main()
