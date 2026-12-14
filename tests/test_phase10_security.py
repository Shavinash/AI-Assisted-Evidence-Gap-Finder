import ast
import re
import unittest
from pathlib import Path

from backend.middleware import PAGE_CSP, RateLimiter

ROOT = Path(__file__).resolve().parent.parent


class Limiter(unittest.TestCase):
    def test_blocks_after_limit_and_recovers(self):
        rl = RateLimiter(limit=3, window_seconds=10)
        self.assertEqual([rl.allow("a", now=t) for t in (0, 1, 2, 3)], [True, True, True, False])
        self.assertTrue(rl.allow("b", now=3))  # other clients unaffected
        self.assertTrue(rl.allow("a", now=12))  # window has passed


class StaticChecks(unittest.TestCase):
    def test_every_python_file_parses(self):
        for p in list(ROOT.glob("backend/**/*.py")) + list(ROOT.glob("ml/*.py")) + list(ROOT.glob("tests/*.py")):
            ast.parse(p.read_text(encoding="utf-8"), filename=str(p))

    def test_pages_have_no_inline_scripts_or_handlers(self):
        for html in ROOT.glob("frontend/*.html"):
            text = html.read_text(encoding="utf-8")
            for m in re.finditer(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", text, re.S):
                self.assertEqual(m.group(1).strip(), "", f"inline script in {html.name}")
            self.assertIsNone(re.search(r"\son(click|load|submit|change|error)\s*=", text), html.name)

    def test_csp_blocks_inline_script_and_plugins(self):
        self.assertIn("script-src 'self' https://cdn.jsdelivr.net", PAGE_CSP)
        self.assertNotIn("script-src 'self' 'unsafe-inline'", PAGE_CSP)
        self.assertIn("object-src 'none'", PAGE_CSP)

    def test_all_new_endpoints_require_authentication(self):
        for name in ("findings.py", "feedback.py"):
            src = (ROOT / "backend/routers" / name).read_text(encoding="utf-8")
            tree = ast.parse(src)
            for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
                deco_routes = [d for d in fn.decorator_list if isinstance(d, ast.Call) and getattr(d.func, "attr", "") in ("get", "post", "patch", "put", "delete")]
                if not deco_routes:
                    continue
                args = ast.dump(fn.args)
                self.assertTrue("get_current_user" in args or "require_admin" in args, f"{name}:{fn.name} has no auth dependency")

    def test_admin_endpoints_require_admin(self):
        tree = ast.parse((ROOT / "backend/routers/feedback.py").read_text(encoding="utf-8"))
        for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
            for d in fn.decorator_list:
                if isinstance(d, ast.Call) and d.args and isinstance(d.args[0], ast.Constant) and str(d.args[0].value).startswith("/api/admin/"):
                    self.assertIn("require_admin", ast.dump(fn.args), fn.name)

    def test_no_endpoint_deactivates_or_deletes_models(self):
        src = (ROOT / "backend/routers/feedback.py").read_text(encoding="utf-8")
        self.assertNotIn("db.delete(row)", src)
        self.assertNotIn("--overwrite", (ROOT / "backend/retraining.py").read_text(encoding="utf-8"))

    def test_user_text_is_never_rendered_unescaped_in_new_frontend(self):
        for name in ("findings.js", "admin.js"):
            text = (ROOT / "frontend/js" / name).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"innerHTML\s*=\s*[^;]*\+\s*(?!esc\()[a-z]+\.(statement|explanation|note|description|reasoning)")


if __name__ == "__main__":
    unittest.main()


class Asgi(unittest.TestCase):
    """Run the real middleware in a tiny Starlette app, calling it as a raw ASGI application."""

    @staticmethod
    def call(app, method, path, client=("1.2.3.4", 5)):
        import asyncio
        out = {}

        async def run():
            sent = []

            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(msg):
                sent.append(msg)
            await app({"type": "http", "method": method, "path": path, "raw_path": path.encode(), "query_string": b"",
                       "headers": [], "client": client, "server": ("t", 80), "scheme": "http", "http_version": "1.1"}, receive, send)
            out["status"] = sent[0]["status"]
            out["headers"] = {k.decode().lower(): v.decode() for k, v in sent[0]["headers"]}
        asyncio.run(run())
        return out

    def app(self):
        from starlette.applications import Starlette
        from starlette.responses import HTMLResponse, JSONResponse
        from starlette.routing import Route
        from backend.middleware import AuthRateLimit, SecurityHeaders
        app = Starlette(routes=[
            Route("/page", lambda r: HTMLResponse("<p>x</p>")),
            Route("/api/x", lambda r: JSONResponse({"a": 1})),
            Route("/api/auth/login", lambda r: JSONResponse({}), methods=["POST"])])
        app.add_middleware(AuthRateLimit)
        app.add_middleware(SecurityHeaders)
        return app

    def test_headers(self):
        app = self.app()
        h = self.call(app, "GET", "/page")["headers"]
        self.assertEqual(h["x-content-type-options"], "nosniff")
        self.assertIn("default-src 'self'", h["content-security-policy"])
        api = self.call(app, "GET", "/api/x")["headers"]
        self.assertEqual(api["cache-control"], "no-store")
        self.assertNotIn("content-security-policy", api)

    def test_login_rate_limit_returns_429(self):
        from backend import middleware
        middleware.AUTH_LIMITER.limit = 3
        try:
            app = self.app()
            codes = [self.call(app, "POST", "/api/auth/login", client=("9.9.9.9", 1))["status"] for _ in range(5)]
            self.assertEqual(codes, [200, 200, 200, 429, 429])
        finally:
            middleware.AUTH_LIMITER.limit = 20
