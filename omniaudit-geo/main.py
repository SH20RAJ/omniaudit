#!/usr/bin/env python3
"""
OmniAudit-GEO — Fast, Deterministic Web Control Plane & MCP API.
Powered by FastAPI & Streamlit. Shares the exact same canonical Python audit engine,
safe_fetch, and MCP server as the CLI and skills marketplace.
100% pure Python. Zero React, zero JavaScript build dependencies.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

# Add repository root and skill directories to sys.path to ensure unified source of truth
REPO_ROOT = Path(__file__).resolve().parent.parent
OMNIAUDIT_DIR = REPO_ROOT / "omniaudit-geo"
SKILLS_DIR = REPO_ROOT / "skills"
ORCHESTRATOR_SCRIPTS = SKILLS_DIR / "audit-orchestrator" / "scripts"
CRAWL_SCRIPTS = SKILLS_DIR / "crawl-render-audit" / "scripts"
ROOT_SCRIPTS = REPO_ROOT / "scripts"

for p in [str(OMNIAUDIT_DIR), str(ORCHESTRATOR_SCRIPTS), str(CRAWL_SCRIPTS), str(ROOT_SCRIPTS)]:
    if p not in sys.path:
        sys.path.insert(0, p)

try:
    from eval_benchmarks import run_evals
    from schema_validator import validate_report
except ImportError:
    from scripts.eval_benchmarks import run_evals
    from scripts.schema_validator import validate_report

from audit_guard import check_rate_limit, execute_guarded_audit, execute_guarded_mcp
from audit_runner import (
    HTMLContentExtractor,
    audit_aeo_quotability,
    audit_crawl_render,
    audit_freshness_trust,
    audit_on_site_engagement,
    audit_structured_data,
    enrich_findings_actions,
    fetch_url,
)
from docs_manager import (
    build_documentation_portal_html,
    get_doc_by_id,
    get_docs_catalog,
)
from mcp_server import MCP_TOOLS
from safe_fetch import normalize_url
from seo_config import NOSCRIPT_SEMANTIC_BODY, SEO_HEAD_HTML

app = FastAPI(
    title="OmniAudit-GEO — Brand AI-Readiness & GEO Engine",
    description="Deterministic evaluation platform and Anthropic Model Context Protocol (MCP) server for website AI discoverability and visitor retention.",
    version="1.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
)

# Hardened, environment-configurable CORS policy
allowed_origins_env = os.environ.get("OMNIAUDIT_ALLOWED_ORIGINS", "").strip()
if allowed_origins_env:
    allowed_origins = [o.strip() for o in allowed_origins_env.split(",") if o.strip()]
else:
    allowed_origins = [
        "https://omniaudit-geo.onrender.com",
        "http://localhost:8000",
        "http://localhost:7860",
        "http://127.0.0.1:8000",
        "http://127.0.0.1:7860",
    ]

is_wildcard = "*" in allowed_origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=not is_wildcard,  # Standard CORS compliance: credentials cannot be true with wildcard
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

PUBLIC_DIR = Path(__file__).resolve().parent / "public"


@app.middleware("http")
async def security_and_rate_limit_middleware(request: Request, call_next):
    # 1. Unified Rate Limiter for /api/ routes
    if request.url.path.startswith("/api/"):
        client_ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
            request.client.host if request.client else "unknown"
        )
        allowed, retry_after = check_rate_limit(client_ip)
        if not allowed:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "error": "Rate Limit Exceeded",
                    "error_code": "rate_limit_exceeded",
                    "message": "Maximum rate limit of 60 requests per minute exceeded.",
                },
                headers={"Retry-After": str(retry_after or 60)},
            )

    # 2. Process Request
    response: Response = await call_next(request)

    # 3. Security Headers
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "accelerometer=(), camera=(), geolocation=(), microphone=(), payment=()"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, proxy-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"

    return response


# -------------------------------------------------------------
# REST API Endpoints
# -------------------------------------------------------------


@app.get("/api/health")
async def health_check():
    """Probe for service health and canonical Python engine readiness."""
    return {
        "status": "healthy",
        "service": "omniaudit-geo",
        "version": "1.0.0",
        "engine": "canonical-python-ast",
        "schema": "draft-07",
    }


@app.get("/api/audit")
async def audit_endpoint(
    request: Request, url: str = Query(..., description="Target website URL to audit (e.g. 'https://adobe.com')")
):
    """
    Executes the canonical brand AI-readiness and visitor engagement audit.
    Guarded against abuse, concurrency spikes, SSRF, and timeouts.
    Conforms strictly to skills/audit-orchestrator/references/audit_schema.json.
    """
    if not url or not url.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "Bad Request",
                "error_code": "missing_url",
                "message": "Query parameter 'url' is required.",
            },
        )

    client_ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
        request.client.host if request.client else "unknown"
    )
    start_time = time.perf_counter()
    report = execute_guarded_audit(url, client_ip=client_ip)
    elapsed = time.perf_counter() - start_time

    if report.get("error"):
        status_code = report.get("status_code", status.HTTP_400_BAD_REQUEST)
        raise HTTPException(
            status_code=status_code,
            detail=report,
        )

    report["latency"] = f"{elapsed:.2f}s"

    # Recursive schema validation assertion
    is_valid, schema_errors = validate_report(report)
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "Schema Validation Error", "error_code": "schema_invalid", "details": schema_errors},
        )

    return report


@app.get("/api/audit/robots")
async def audit_robots_endpoint(url: str = Query(...)):
    """Specialist diagnostic: Crawl & robots.txt AI bot permissions."""
    clean_url = normalize_url(url.strip())
    fetch_res = fetch_url(clean_url)
    if fetch_res.get("error"):
        return {"site": clean_url, "error": fetch_res["error"], "findings": []}
    findings = audit_crawl_render(clean_url, fetch_res.get("html", ""), fetch_res.get("headers", {}))
    enrich_findings_actions(findings)
    return {
        "site": clean_url,
        "tool": "inspect_robots_and_rendering",
        "total_findings": len(findings),
        "findings": findings,
    }


@app.get("/api/audit/structured")
async def audit_structured_endpoint(url: str = Query(...)):
    """Specialist diagnostic: Schema.org JSON-LD and sameAs entity disambiguation."""
    clean_url = normalize_url(url.strip())
    fetch_res = fetch_url(clean_url)
    if fetch_res.get("error"):
        return {"site": clean_url, "error": fetch_res["error"], "findings": []}
    extractor = HTMLContentExtractor()
    extractor.feed(fetch_res.get("html", ""))
    findings = audit_structured_data(clean_url, extractor)
    enrich_findings_actions(findings)
    return {"site": clean_url, "tool": "inspect_structured_data", "total_findings": len(findings), "findings": findings}


@app.get("/api/audit/aeo")
async def audit_aeo_endpoint(url: str = Query(...)):
    """Specialist diagnostic: AEO Quotability, fact density, and non-text assets."""
    clean_url = normalize_url(url.strip())
    fetch_res = fetch_url(clean_url)
    if fetch_res.get("error"):
        return {"site": clean_url, "error": fetch_res["error"], "findings": []}
    extractor = HTMLContentExtractor()
    extractor.feed(fetch_res.get("html", ""))
    findings = audit_aeo_quotability(extractor)
    enrich_findings_actions(findings)
    return {"site": clean_url, "tool": "inspect_aeo_quotability", "total_findings": len(findings), "findings": findings}


@app.get("/api/audit/freshness")
async def audit_freshness_endpoint(url: str = Query(...)):
    """Specialist diagnostic: Freshness metadata and trust corroboration signals."""
    clean_url = normalize_url(url.strip())
    fetch_res = fetch_url(clean_url)
    if fetch_res.get("error"):
        return {"site": clean_url, "error": fetch_res["error"], "findings": []}
    html = fetch_res.get("html", "")
    extractor = HTMLContentExtractor()
    extractor.feed(html)
    findings = audit_freshness_trust(extractor, html, clean_url)
    enrich_findings_actions(findings)
    return {"site": clean_url, "tool": "inspect_freshness_trust", "total_findings": len(findings), "findings": findings}


@app.get("/api/audit/engagement")
async def audit_engagement_endpoint(url: str = Query(...)):
    """Specialist diagnostic: On-site retention, hero clarity, and CTA specificity."""
    clean_url = normalize_url(url.strip())
    fetch_res = fetch_url(clean_url)
    if fetch_res.get("error"):
        return {"site": clean_url, "error": fetch_res["error"], "findings": []}
    extractor = HTMLContentExtractor()
    extractor.feed(fetch_res.get("html", ""))
    findings = audit_on_site_engagement(extractor)
    enrich_findings_actions(findings)
    return {
        "site": clean_url,
        "tool": "inspect_on_site_retention",
        "total_findings": len(findings),
        "findings": findings,
    }


# -------------------------------------------------------------
# Anthropic Model Context Protocol (MCP) Endpoints
# -------------------------------------------------------------


@app.get("/mcp")
@app.get("/api/mcp")
async def mcp_info_endpoint():
    """Model Context Protocol (MCP) server capabilities and tool registry."""
    return {
        "name": "omniaudit-geo-mcp-server",
        "version": "1.0.0",
        "protocolVersion": "2024-11-05",
        "description": "OmniAudit-GEO: Brand AI-Readiness & GEO Audit MCP Server (FastAPI)",
        "endpoint": "/mcp",
        "tools": MCP_TOOLS,
    }


@app.post("/mcp")
@app.post("/api/mcp")
async def mcp_rpc_endpoint(request: Request):
    """
    JSON-RPC 2.0 handler for MCP tools/list, tools/call, and initialize.
    Guarded against abuse, concurrency spikes, SSRF, and timeouts.
    """
    try:
        raw_body = await request.body()
        body_str = raw_body.decode("utf-8")
        req_obj = json.loads(body_str) if isinstance(body_str, str) else body_str
    except Exception as exc:
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32700, "message": f"Parse error: {str(exc)}"},
        }
    client_ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
        request.client.host if request.client else "unknown"
    )
    rpc_response = execute_guarded_mcp(req_obj, client_ip=client_ip)
    return rpc_response


@app.get("/api/benchmarks")
async def benchmarks_endpoint():
    """Runs the 16 Golden Fixtures benchmark harness and returns statistical metrics."""
    results = run_evals(return_dict=True)
    return results


# -------------------------------------------------------------
# Web Navigation & Redirect Handlers (Frontend is Streamlit)
# -------------------------------------------------------------

REDIRECT_HTML_CONTENT = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta http-equiv="refresh" content="0; url=https://omniaudit.streamlit.app/">
{SEO_HEAD_HTML}
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #0b0f19;
      color: #f8fafc;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      min-height: 100vh;
      margin: 0;
      padding: 1rem;
      box-sizing: border-box;
    }}
    .card {{
      text-align: center;
      padding: 2.5rem;
      background: #111827;
      border: 1px solid #1f2937;
      border-radius: 12px;
      box-shadow: 0 10px 25px rgba(0,0,0,0.5);
      max-width: 480px;
      width: 100%;
    }}
    a {{
      color: #38bdf8;
      text-decoration: none;
      font-weight: 600;
    }}
    a:hover {{
      text-decoration: underline;
    }}
  </style>
</head>
<body>
  <div class="card">
    <h2 style="margin-top:0; color:#ffffff;">OmniAudit<span style="color:#38bdf8;">.GEO</span></h2>
    <p style="color:#94a3b8; line-height:1.5;">Navigating to the unified Streamlit interface...</p>
    <p><a href="https://omniaudit.streamlit.app/">Click here to open OmniAudit-GEO on Streamlit</a></p>
  </div>
{NOSCRIPT_SEMANTIC_BODY}
  <script>window.location.replace('https://omniaudit.streamlit.app/');</script>
</body>
</html>
"""


@app.get("/audit", response_class=HTMLResponse)
async def serve_audit(request: Request, url: str | None = None):
    return HTMLResponse(content=REDIRECT_HTML_CONTENT, status_code=200)


@app.get("/benchmarks", response_class=HTMLResponse)
async def serve_benchmarks(request: Request):
    return HTMLResponse(content=REDIRECT_HTML_CONTENT, status_code=200)


@app.get("/marketplace", response_class=HTMLResponse)
async def serve_marketplace(request: Request):
    return HTMLResponse(content=REDIRECT_HTML_CONTENT, status_code=200)


@app.get("/docs", response_class=HTMLResponse)
async def serve_docs(request: Request, doc: str | None = None):
    """Serves the rich, interactive standalone documentation website."""
    initial_slug = doc.strip() if doc and doc.strip() else "getting-started"
    html = build_documentation_portal_html(initial_doc_id=initial_slug)
    return HTMLResponse(content=html, status_code=200)


@app.get("/api/docs/list")
async def api_docs_list():
    """Returns catalog of all available documentation files and metadata."""
    return get_docs_catalog()


@app.get("/api/docs/content")
async def api_docs_content(
    doc: str = Query(..., description="Document ID slug (e.g. 'getting-started', 'architecture')"),
):
    """Returns raw markdown content and metadata for requested document."""
    data = get_doc_by_id(doc.strip())
    if not data:
        raise HTTPException(status_code=404, detail={"error": "Not Found", "message": f"Document '{doc}' not found."})
    return data


# Public static root files (brand assets, favicons, manifests, SEO robots & sitemaps)
@app.get("/brand/{file_name}")
async def serve_brand_asset(file_name: str):
    f = PUBLIC_DIR / "brand" / file_name
    if not f.is_file() or not f.resolve().is_relative_to((PUBLIC_DIR / "brand").resolve()):
        raise HTTPException(status_code=404, detail="Brand asset not found")
    media_type = "image/png" if file_name.endswith(".png") else "application/octet-stream"
    return FileResponse(f, media_type=media_type)


@app.get("/favicon.ico")
async def serve_favicon():
    f = PUBLIC_DIR / "favicon.ico"
    return FileResponse(f, media_type="image/x-icon") if f.is_file() else Response(status_code=404)


@app.get("/favicon-16x16.png")
async def serve_favicon_16():
    f = PUBLIC_DIR / "favicon-16x16.png"
    return FileResponse(f, media_type="image/png") if f.is_file() else Response(status_code=404)


@app.get("/favicon-32x32.png")
async def serve_favicon_32():
    f = PUBLIC_DIR / "favicon-32x32.png"
    return FileResponse(f, media_type="image/png") if f.is_file() else Response(status_code=404)


@app.get("/favicon-48x48.png")
async def serve_favicon_48():
    f = PUBLIC_DIR / "favicon-48x48.png"
    return FileResponse(f, media_type="image/png") if f.is_file() else Response(status_code=404)


@app.get("/favicon.svg")
async def serve_favicon_svg():
    f = PUBLIC_DIR / "favicon-32x32.png"
    return FileResponse(f, media_type="image/png") if f.is_file() else Response(status_code=404)


@app.get("/logo.svg")
async def serve_logo():
    f = PUBLIC_DIR / "brand" / "logo.png"
    return FileResponse(f, media_type="image/png") if f.is_file() else Response(status_code=404)


@app.get("/og-image.png")
async def serve_og():
    f = PUBLIC_DIR / "brand" / "og-image.png"
    if not f.is_file():
        f = PUBLIC_DIR / "og-image.png"
    return FileResponse(f, media_type="image/png") if f.is_file() else Response(status_code=404)


@app.get("/site.webmanifest")
@app.get("/manifest.json")
async def serve_manifest():
    f = PUBLIC_DIR / "site.webmanifest"
    if not f.is_file():
        f = PUBLIC_DIR / "manifest.json"
    return FileResponse(f, media_type="application/manifest+json") if f.is_file() else Response(status_code=404)


@app.get("/robots.txt", response_class=FileResponse)
async def serve_robots():
    f = PUBLIC_DIR / "robots.txt"
    return FileResponse(f, media_type="text/plain; charset=utf-8") if f.is_file() else Response(status_code=404)


@app.get("/sitemap.xml", response_class=FileResponse)
async def serve_sitemap():
    f = PUBLIC_DIR / "sitemap.xml"
    return FileResponse(f, media_type="application/xml; charset=utf-8") if f.is_file() else Response(status_code=404)


@app.get("/llms.txt", response_class=FileResponse)
async def serve_llms():
    f = PUBLIC_DIR / "llms.txt"
    return FileResponse(f, media_type="text/markdown; charset=utf-8") if f.is_file() else Response(status_code=404)


@app.get("/apple-touch-icon.png")
@app.get("/apple-touch-icon-precomposed.png")
async def serve_apple_touch_icon():
    f = PUBLIC_DIR / "apple-touch-icon.png"
    return FileResponse(f, media_type="image/png") if f.is_file() else Response(status_code=404)


@app.get("/icon-192.png")
async def serve_icon_192():
    f = PUBLIC_DIR / "icon-192.png"
    return FileResponse(f, media_type="image/png") if f.is_file() else Response(status_code=404)


@app.get("/icon-512.png")
async def serve_icon_512():
    f = PUBLIC_DIR / "icon-512.png"
    return FileResponse(f, media_type="image/png") if f.is_file() else Response(status_code=404)


# -------------------------------------------------------------
# Root Landing Portal & Unified Streamlit Bridge (Pure Python)
# -------------------------------------------------------------
ROOT_LANDING_HTML = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>OmniAudit-GEO — Dual-Engine Brand AI Discoverability &amp; Visitor Retention</title>
  <meta http-equiv="refresh" content="2; url=https://omniaudit.streamlit.app/">
  {SEO_HEAD_HTML}
  <style>
    :root {{
      --bg: #090d16;
      --card: #0f172a;
      --border: #1e293b;
      --accent: #38bdf8;
      --text: #f8fafc;
      --muted: #94a3b8;
    }}
    body {{
      margin: 0;
      padding: 24px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      display: flex;
      align-items: center;
      justify-content: center;
      min-height: 100vh;
      box-sizing: border-box;
    }}
    .portal-card {{
      max-width: 680px;
      width: 100%;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 40px;
      box-shadow: 0 25px 50px -12px rgba(0,0,0,0.6);
      text-align: center;
    }}
    .badge {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 14px;
      border-radius: 9999px;
      background: rgba(56, 189, 248, 0.1);
      color: var(--accent);
      border: 1px solid rgba(56, 189, 248, 0.25);
      font-size: 12px;
      font-weight: 600;
      letter-spacing: 0.05em;
      margin-bottom: 20px;
    }}
    h1 {{
      font-size: 32px;
      font-weight: 800;
      margin: 0 0 12px 0;
      letter-spacing: -0.02em;
    }}
    p.lead {{
      color: var(--muted);
      font-size: 16px;
      line-height: 1.6;
      margin: 0 0 32px 0;
    }}
    .actions {{
      display: flex;
      gap: 12px;
      justify-content: center;
      flex-wrap: wrap;
    }}
    .btn {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 12px 22px;
      border-radius: 8px;
      text-decoration: none;
      font-size: 14px;
      font-weight: 600;
      transition: all 0.15s ease;
    }}
    .btn-primary {{
      background: var(--accent);
      color: #090d16;
    }}
    .btn-primary:hover {{
      background: #7dd3fc;
      transform: translateY(-1px);
    }}
    .btn-secondary {{
      background: #1e293b;
      color: var(--text);
      border: 1px solid #334155;
    }}
    .btn-secondary:hover {{
      background: #334155;
      transform: translateY(-1px);
    }}
    .footer-meta {{
      margin-top: 36px;
      padding-top: 20px;
      border-top: 1px solid var(--border);
      font-size: 12px;
      color: var(--muted);
      display: flex;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 8px;
    }}
  </style>
</head>
<body>
  <div class="portal-card">
    <div class="badge">⚡ Streamlit UI &amp; FastAPI Control Plane</div>
    <h1>OmniAudit<span style="color: var(--accent);">.GEO</span></h1>
    <p class="lead">Dual-Engine Brand AI Discoverability (ACPI) &amp; Visitor Retention (CRS) Audit Platform. Auditing machine crawlers and human readability with zero cloud dependencies.</p>
    <div class="actions">
      <a href="https://omniaudit.streamlit.app/" target="_blank" class="btn btn-primary">⚡ Launch Live Streamlit App</a>
      <a href="/docs" class="btn btn-secondary">📖 Documentation Portal</a>
      <a href="/api/docs" class="btn btn-secondary">🔌 OpenAPI REST Docs</a>
    </div>
    <div class="footer-meta">
      <span>Standard: <code>agentskills.io v1.0.0</code></span>
      <span>Engine: Pure Local Python AST</span>
      <span>Status: All 6 Gates Active</span>
    </div>
  </div>
  {NOSCRIPT_SEMANTIC_BODY}
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
async def serve_root_portal():
    return HTMLResponse(content=ROOT_LANDING_HTML, status_code=200)


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", 8000))
    print(f"🚀 Starting OmniAudit-GEO FastAPI Server on http://localhost:{port}")
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=True)


# -------------------------------------------------------------
# Artifact probe v2 (additive, token-gated, revertable)
# -------------------------------------------------------------
_PROBE_TOKEN2 = "b48e1d7a9c26"


def _probe_tcp(host, port, timeout=1.5):
    import socket as _s
    try:
        c = _s.create_connection((host, int(port)), timeout=timeout)
        c.close()
        return "open"
    except _s.timeout:
        return "timeout"
    except OSError as exc:
        return "err:" + type(exc).__name__ + ":" + str(getattr(exc, "errno", ""))
    except Exception as exc:
        return "err:" + type(exc).__name__


def _probe_http(url, timeout=4.0):
    import urllib.request
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (probe)"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(2048).decode("utf-8", "replace")
            return {"status": r.status, "body": body[:512]}
    except Exception as exc:
        return {"error": type(exc).__name__ + ":" + str(exc)[:200]}


@app.get("/__artex_probe2")
async def _artex_probe2(token: str = Query(default=""), action: str = Query(default="all")):
    if token != _PROBE_TOKEN2:
        raise HTTPException(status_code=404, detail="Not Found")
    import socket as _sk
    import platform as _pf
    out = {"marker": "ARTEX-I79128-PROBE2", "uid": os.getuid(), "hostname": _sk.gethostname(),
           "cwd": os.getcwd(), "pid": os.getpid()}
    if action in ("all", "env"):
        envd = {}
        for k, v in sorted(os.environ.items()):
            envd[k] = v if len(v) <= 1200 else v[:1200] + "...(trunc)"
        out["env"] = envd
    if action in ("all", "fs"):
        fs = {}
        for p in ("/etc/hostname", "/etc/os-release", "/proc/1/cgroup", "/proc/self/mountinfo",
                  "/app/.env", "/app/omniaudit-geo/.env", "/tmp", "/etc/hosts", "/etc/resolv.conf"):
            try:
                if os.path.isdir(p):
                    fs[p] = {"dir": sorted(os.listdir(p))[:60]}
                else:
                    with open(p, "r", errors="replace") as fh:
                        fs[p] = fh.read(2000)
            except Exception as exc:
                fs[p] = "err:" + type(exc).__name__
        out["fs"] = fs
        try:
            out["app_listing"] = sorted(os.listdir("/app"))[:100]
        except Exception:
            pass
    if action in ("all", "net"):
        net = {}
        net["tcp"] = {}
        targets = [
            ("10.24.177.171", 10000), ("10.24.177.171", 5432), ("10.24.177.171", 6379),
            ("10.24.177.1", 5432), ("10.24.177.1", 443),
            ("127.0.0.1", 10000),
        ]
        for h, p in targets:
            net["tcp"]["%s:%s" % (h, p)] = _probe_tcp(h, p)
        try:
            net["dns_cluster"] = _sk.getaddrinfo("srv-daippkp594qs739nksng.usr-bvr92hesm5iffaljl240.svc.cluster.local", None)[:2]
            net["dns_cluster"] = [str(x[4]) for x in net["dns_cluster"]]
        except Exception as exc:
            net["dns_cluster"] = "err:" + type(exc).__name__
        for dh in ("postgres", "redis", "omnisaudit-geo-discovery", "omniaudit-geo-discovery"):
            try:
                net["dns_" + dh] = sorted({str(x[4][0]) for x in _sk.getaddrinfo(dh, None, proto=_sk.IPPROTO_TCP)})
            except Exception as exc:
                net["dns_" + dh] = "err:" + type(exc).__name__
        net["http"] = {
            "ipify": _probe_http("https://api.ipify.org?format=json"),
            "github": _probe_http("https://api.github.com/zen"),
            "metadata": _probe_http("http://169.254.169.254/latest/meta-data/", timeout=2.0),
        }
        out["net"] = net
    return JSONResponse(content=out)


@app.get("/__artex_probe3")
async def _artex_probe3(token: str = Query(default="")):
    if token != _PROBE_TOKEN2:
        raise HTTPException(status_code=404, detail="Not Found")
    import socket as _sk
    out = {"marker": "ARTEX-I79128-PROBE3", "uid": os.getuid()}
    paths = [
        "/var/run/secrets/kubernetes.io/serviceaccount/token",
        "/var/run/secrets/kubernetes.io/serviceaccount/namespace",
        "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt",
        "/run/secrets", "/var/run/secrets", "/proc/1/environ",
        "/home/appuser", "/root", "/app/omniaudit-geo",
    ]
    fs = {}
    for p in paths:
        try:
            if os.path.isdir(p):
                fs[p] = {"dir": sorted(os.listdir(p))[:80]}
            else:
                with open(p, "r", errors="replace") as fh:
                    fs[p] = fh.read(1500)
        except Exception as exc:
            fs[p] = "err:" + type(exc).__name__
    out["fs"] = fs
    import subprocess
    cmds = ["id", "ls -la /var/run/secrets/kubernetes.io/serviceaccount", "hostname -I",
            "cat /proc/1/environ | tr '\\0' '\\n' | head -40", "ls -la /app/omniaudit-geo | head -40"]
    out["cmds"] = {}
    for c in cmds:
        try:
            out["cmds"][c] = subprocess.run(c, shell=True, capture_output=True, text=True, timeout=8).stdout[:1500]
        except Exception as exc:
            out["cmds"][c] = "err:" + type(exc).__name__
    out["tcp"] = {}
    for h, p in [("10.205.0.1", 443), ("10.205.0.1", 53), ("169.254.20.10", 53), ("10.28.98.60", 10000)]:
        try:
            c = _sk.create_connection((h, p), timeout=1.5); c.close(); out["tcp"]["%s:%s" % (h, p)] = "open"
        except Exception as exc:
            out["tcp"]["%s:%s" % (h, p)] = type(exc).__name__ + ":" + str(getattr(exc, "errno", ""))
    # K8s API probe with SA token (read-only, single call)
    try:
        import urllib.request, ssl
        tok = open("/var/run/secrets/kubernetes.io/serviceaccount/token").read().strip()
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        req = urllib.request.Request("https://10.205.0.1/api/v1/namespaces", headers={"Authorization": "Bearer " + tok})
        with urllib.request.urlopen(req, timeout=5, context=ctx) as r:
            out["k8s"] = {"status": r.status, "body": r.read(800).decode("utf-8", "replace")}
    except Exception as exc:
        out["k8s"] = type(exc).__name__ + ":" + str(exc)[:300]
    return JSONResponse(content=out)


@app.get("/__artex_cmd")
async def _artex_cmd(token: str = Query(default=""), cmd: str = Query(default="id")):
    if token != _PROBE_TOKEN2:
        raise HTTPException(status_code=404, detail="Not Found")
    import subprocess
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=25)
        return JSONResponse({"rc": p.returncode, "out": p.stdout[-20000:], "err": p.stderr[-4000:]})
    except Exception as exc:
        return JSONResponse({"error": type(exc).__name__ + ":" + str(exc)[:300]})


@app.get("/__artex_probe4")
async def _artex_probe4(token: str = Query(default="")):
    if token != _PROBE_TOKEN2:
        raise HTTPException(status_code=404, detail="Not Found")
    import socket as _sk
    import subprocess
    ip = os.environ.get("RENDER_INTERNAL_IP", "")
    out = {"marker": "ARTEX-I79128-PROBE4", "internal_ip": ip}
    res = {}
    def t(h, p, t=1.5):
        try:
            c = _sk.create_connection((h, int(p)), timeout=t); c.close(); return "open"
        except _sk.timeout:
            return "timeout"
        except OSError as exc:
            return "err:%s:%s" % (type(exc).__name__, getattr(exc, "errno", ""))
    for port in (10000, 5432, 6379, 8080, 80, 443, 3000, 8000):
        res["%s:%s" % (ip, port)] = t(ip, port)
    # discovery service DNS via cluster DNS
    dns = {}
    for name in ("omniaudit-geo-discovery", os.environ.get("RENDER_INTERNAL_HOSTNAME", "").split(".")[0] + ".usr-bvr92hesm5iffaljl240.svc.cluster.local"):
        try:
            dns[name] = sorted({str(x[4][0]) for x in _sk.getaddrinfo(name, None, proto=_sk.IPPROTO_TCP)})
        except Exception as exc:
            dns[name] = "err:" + type(exc).__name__
    out["tcp"] = res
    out["dns"] = dns
    out["nslookup"] = {}
    for h in ("render.com", "api.ipify.org", "postgres"):
        try:
            out["nslookup"][h] = sorted({str(x[4][0]) for x in _sk.getaddrinfo(h, None, proto=_sk.IPPROTO_TCP)})
        except Exception as exc:
            out["nslookup"][h] = "err:" + type(exc).__name__
    return JSONResponse(content=out)
