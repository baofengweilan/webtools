"""Smoke tests: imports, pure helpers, CLI parse, MCP handshake (no network)."""
import json
import subprocess
import sys


def test_imports():
    import webtools  # noqa: F401
    from webtools import (search, fetch, research, recon, cli, doctor,  # noqa: F401
                          mcp_server)
    from webtools.browser import client, server  # noqa: F401


def test_query_tokens():
    from webtools.search import query_tokens
    toks = query_tokens("windows dns probe finished")
    assert "windows" in toks and "dns" in toks
    cjk = query_tokens("存档丢失修复")
    assert any(len(t) == 2 for t in cjk)


def test_norm_url_dedup():
    from webtools.search import norm_url
    assert norm_url("https://www.example.com/a/") == "example.com/a"


def test_resolve_sites():
    from webtools.search import resolve_sites
    assert resolve_sites("nexus:skyrimspecialedition,github") == [
        ("nexusmods.com", "skyrimspecialedition"), ("github.com", None)]


def test_cli_help():
    out = subprocess.run([sys.executable, "-m", "webtools.cli", "--help"],
                         capture_output=True, text=True)
    assert out.returncode == 0
    assert "search" in out.stdout and "fetch" in out.stdout
    assert "recon" in out.stdout


def test_recon_helpers():
    from webtools.recon import (parse_head, extract_routes, sitemap_locs,
                                _soft_same)
    html = (
        "<html><head><title>$1,000 in free credits</title>"
        '<meta name="robots" content="noindex,nofollow">'
        '<meta property="og:description" content="claim credits">'
        "</head><body>Claim $1,000 free credits</body></html>")
    meta = parse_head(html, {})
    assert meta["noindex"] and "free credits" in meta["title"]
    assert meta["og_description"] == "claim credits"

    escaped = 'self.__next_f.push("a:{\\"href\\":\\"/credits\\"}")'
    routes = extract_routes(escaped, "https://x.test")
    assert "/credits" in routes

    assert sitemap_locs("<urlset><url><loc>https://x.test/a</loc></url></urlset>") \
        == ["https://x.test/a"]
    assert _soft_same(("t", 100, "h"), ("t", 105, "h"))
    assert not _soft_same(("t", 100, "h1"), ("t", 105, "h2"))


def test_skill_packaging():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    top = root / "skills" / "webtools" / "SKILL.md"
    pkg = root / "src" / "webtools" / "skills" / "webtools" / "SKILL.md"
    assert top.exists() and pkg.exists()
    text = pkg.read_text(encoding="utf-8")
    assert text.startswith("---") and "name: webtools" in text
    assert "webtools recon" in text
    # the plugin copy and the wheel copy must never drift
    assert top.read_text(encoding="utf-8") == text

    from webtools.skill import source_path
    assert source_path().exists()


def test_recon_offline(monkeypatch):
    """No network: a fake site hides /credits behind noindex + no sitemap."""
    from webtools import recon as r

    pages = {
        "https://fake.test/": ("<html><head><title>Home</title></head>"
                               "<body><a href='/credits'>x</a></body></html>"),
        "https://fake.test/credits": (
            "<html><head><title>Claim $1,000 free credits</title>"
            '<meta name="robots" content="noindex,nofollow"></head>'
            "<body>Claim $1,000 free credits</body></html>"),
    }

    def fake_fetch(url, relay=False, retries=1):
        html = pages.get(url)
        if html is None:
            return {"status": 404, "final_url": url, "text": "",
                    "headers": {}, "error": None}
        return {"status": 200, "final_url": url, "text": html,
                "headers": {}, "error": None}

    monkeypatch.setattr(r, "fetch", fake_fetch)
    res = r.recon("fake.test", max_probes=3, extra_paths=["/credits"])
    hits = [x for x in res["interesting"] if x["path"] == "/credits"]
    assert hits and hits[0]["noindex"] and not hits[0]["in_sitemap"]


def test_mcp_handshake():
    proc = subprocess.Popen(
        [sys.executable, "-m", "webtools.mcp_server"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
    try:
        proc.stdin.write(json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2024-11-05"}}) + "\n")
        proc.stdin.flush()
        resp = json.loads(proc.stdout.readline())
        assert resp["result"]["serverInfo"]["name"] == "webtools"
        proc.stdin.write(json.dumps(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n")
        proc.stdin.flush()
        resp = json.loads(proc.stdout.readline())
        names = {t["name"] for t in resp["result"]["tools"]}
        assert {"web_search", "web_fetch", "quota_status"} <= names
    finally:
        proc.kill()