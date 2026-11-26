"""Serve the presentation folder (deck + sim-view side by side) on http://localhost:8080/deck/ .
No dependencies. Run from anywhere: python presentation/deck/serve.py [port]"""
import http.server, os, sys, functools

port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
root = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))


class H(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()


H.extensions_map.update({'.woff2': 'font/woff2', '.json': 'application/json', '.js': 'text/javascript'})
handler = functools.partial(H, directory=root)
print(f'Deck: http://localhost:{port}/deck/   Presenter: press S in the deck')
http.server.ThreadingHTTPServer(('127.0.0.1', port), handler).serve_forever()
