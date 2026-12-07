"""Vercel's public read-only API. Never loads .env or invokes remote models."""
import re
from urllib.parse import parse_qs, urlencode, urlsplit
from src.analytics import Engine
from src.server import handler_for

_base_handler = handler_for(Engine(), public=True)


class handler(_base_handler):
    def route(self):
        parsed = urlsplit(self.path)
        args = parse_qs(parsed.query)
        if 'route' in args:
            routes = args.pop('route')
            if len(routes)!=1 or not re.fullmatch(r'meta|analyze|query|records|replay|export|evidence/[a-f0-9]{64}',routes[0]):
                self.send(404,{'error':'接口不存在。'})
                return False
            self.path = '/api/' + routes[0] + ('?' + urlencode(args,doseq=True) if args else '')
        return True

    def do_GET(self):
        if self.route():super().do_GET()

    def do_POST(self):
        if self.route():super().do_POST()
