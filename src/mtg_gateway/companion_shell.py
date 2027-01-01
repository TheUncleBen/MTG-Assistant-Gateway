from __future__ import annotations

import json
import re
from types import SimpleNamespace
from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response

from . import app_page, theme
from .companion import (
    ICON_HEADERS,
    OFFLINE_SCRIPT,
    SHORTCUT_ICON,
    STATIC_DIR,
    _static_payload,
    offline_page,
    short_name,
)
from .theme import (
    STYLESHEETS,
    static_version,
)

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer


def add_shell_routes(server: MCPServer, h: SimpleNamespace) -> None:
    s = h.s

    @server.custom_route("/app.webmanifest", methods=["GET"], include_in_schema=False)
    async def manifest(_request: Request) -> Response:
        data = {
            "name": s.server_name,
            "short_name": short_name(s.server_name),
            "description": "Your Magic: The Gathering decks on Archidekt, with an assistant that proposes "
            "changes, which wait for your approval unless your approval mode lets it apply them.",
            "id": "/",
            "start_url": "/decks",
            "scope": "/",
            "display": "standalone",
            "background_color": "#181818",
            "theme_color": "#111111",
            "icons": [
                {
                    "src": "/static/gateway-icon-192.png",
                    "sizes": "192x192",
                    "type": "image/png",
                    "purpose": "any",
                },
                {
                    "src": "/static/gateway-icon-512.png",
                    "sizes": "512x512",
                    "type": "image/png",
                    "purpose": "any",
                },
                {
                    "src": "/static/gateway-icon-maskable-192.png",
                    "sizes": "192x192",
                    "type": "image/png",
                    "purpose": "maskable",
                },
                {
                    "src": "/static/gateway-icon-maskable-512.png",
                    "sizes": "512x512",
                    "type": "image/png",
                    "purpose": "maskable",
                },
            ],
            "shortcuts": [
                {"name": "Decks", "url": "/decks", "icons": [SHORTCUT_ICON]},
                {"name": "Scan", "url": "/scan", "icons": [SHORTCUT_ICON]},
                {"name": "Proposals", "url": "/proposals", "icons": [SHORTCUT_ICON]},
                {"name": "Reports", "url": "/reports", "icons": [SHORTCUT_ICON]},
            ]
            + (
                [{"name": "Watchlist", "url": "/watchlist", "icons": [SHORTCUT_ICON]}]
                if theme.WATCHLISTS
                else []
            ),
        }
        return JSONResponse(
            data, media_type="application/manifest+json", headers={"Cache-Control": "public, max-age=3600"}
        )

    @server.custom_route("/robots.txt", methods=["GET"], include_in_schema=False)
    async def robots(_request: Request) -> Response:
        return Response(
            "User-agent: *\nDisallow: /\n",
            media_type="text/plain",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @server.custom_route("/sw.js", methods=["GET"], include_in_schema=False)
    async def service_worker(_request: Request) -> Response:
        js = (
            "self.addEventListener('install',()=>self.skipWaiting());"
            "self.addEventListener('activate',e=>e.waitUntil(Promise.all([self.clients.claim(),"
            "self.registration.navigationPreload?self.registration.navigationPreload.enable():null])));"
            "const RETRY=[500,1000,1500,2000];"
            "const wait=ms=>new Promise(r=>setTimeout(r,ms));"
            "const tryFetch=(req,i)=>fetch(req).catch(err=>"
            "i<RETRY.length&&self.navigator.onLine!==false?wait(RETRY[i]).then(()=>tryFetch(req,i+1))"
            ":Promise.reject(err));"
            "const PAGE=" + json.dumps(offline_page(s.server_name)) + ";"
            "const theme=()=>(self.cookieStore?self.cookieStore.get('mtg_theme'):Promise.resolve(null))"
            ".then(c=>c&&(c.value==='light'||c.value==='dark')?c.value:'').catch(()=>'');"
            "const offline=t=>new Response(PAGE.replace(\"<html lang='en'>\","
            "t?`<html lang='en' data-theme='${t}'>`:\"<html lang='en'>\"),"
            "{status:503,headers:{'Content-Type':'text/html; charset=utf-8',"
            "'Cache-Control':'no-store','X-MTG-Offline':'1',"
            "'Content-Security-Policy':\"default-src 'none'; script-src 'self'; connect-src 'self'; "
            "style-src 'unsafe-inline'; img-src data:; base-uri 'none'; frame-ancestors 'none'\"}});"
            "const OFFLINE_JS=" + json.dumps(OFFLINE_SCRIPT) + ";"
            "self.addEventListener('fetch',e=>{"
            "if(e.request.method==='GET'&&e.request.url===self.location.origin+'/static/offline.js'){"
            "e.respondWith(new Response(OFFLINE_JS,{headers:{'Content-Type':'text/javascript; charset=utf-8',"
            "'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}}));return;}"
            "if(e.request.mode!=='navigate'||e.request.method!=='GET')return;"
            "e.respondWith(Promise.resolve(e.preloadResponse).catch(()=>null)"
            ".then(r=>r||tryFetch(e.request,0)).catch(()=>theme().then(offline)));"
            "});"
        )
        return Response(js, media_type="application/javascript", headers={"Cache-Control": "no-store"})

    @server.custom_route("/.well-known/assetlinks.json", methods=["GET"], include_in_schema=False)
    async def assetlinks(_request: Request) -> Response:
        return JSONResponse(app_page.assetlinks(), headers={"Cache-Control": "public, max-age=3600"})

    @server.custom_route("/favicon.ico", methods=["GET"], include_in_schema=False)
    async def favicon(_request: Request) -> Response:
        return FileResponse(STATIC_DIR / "favicon.ico", media_type="image/x-icon", headers=ICON_HEADERS)

    @server.custom_route("/apple-touch-icon.png", methods=["GET"], include_in_schema=False)
    async def touch_icon(_request: Request) -> Response:
        return FileResponse(STATIC_DIR / "gateway-icon-180.png", media_type="image/png", headers=ICON_HEADERS)

    @server.custom_route("/static/{path:path}", methods=["GET"], include_in_schema=False)
    async def static(request: Request) -> Response:
        rel = request.path_params["path"]
        if not re.fullmatch(r"(?:logos/)?[A-Za-z0-9_.-]{1,80}", rel):
            return Response("not found", 404)
        if rel not in STYLESHEETS:
            target = (STATIC_DIR / rel).resolve()
            if not str(target).startswith(str(STATIC_DIR.resolve()) + "/") or not target.is_file():
                return Response("not found", 404)
        version = static_version(rel)
        if version is None:
            return Response("not found", 404)
        headers = {
            "Cache-Control": "public, max-age=31536000, immutable"
            if request.query_params.get("v") == version
            else "public, max-age=300",
            "ETag": f'W/"{version}"',
            "X-Content-Type-Options": "nosniff",
        }
        body, gz, media_type = _static_payload(rel)
        if gz is not None:
            headers["Vary"] = "Accept-Encoding"
        if headers["ETag"] in request.headers.get("if-none-match", ""):
            return Response(status_code=304, headers=headers)
        if gz is not None and "gzip" in request.headers.get("accept-encoding", ""):
            headers["Content-Encoding"] = "gzip"
            return Response(gz, media_type=media_type, headers=headers)
        return Response(body, media_type=media_type, headers=headers)
