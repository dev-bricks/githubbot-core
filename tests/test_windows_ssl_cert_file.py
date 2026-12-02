"""Offline and loopback-TLS tests for Windows SSL_CERT_FILE / HTTPS_PROXY handling."""

from __future__ import annotations

import email.message
import http.server
import io
import json
import ssl
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from githubbot_core import transport as transport_mod
from githubbot_core import typed_actions
from githubbot_core.coordination import Coordinator
from githubbot_core.transport import GhCliTransport


def _x509_gh_failure():
    return SimpleNamespace(
        returncode=1,
        stdout="",
        stderr='Get "https://api.github.com/user": tls: failed to verify certificate: x509: certificate signed by unknown authority\n',
    )


def _fake_http_response(status: int, body: bytes, headers: list[tuple[str, str]] | None = None, reason: str = "OK"):
    msg = email.message.Message()
    for k, v in headers or []:
        msg.add_header(k, v)

    class _Resp(io.BytesIO):
        def __init__(self):
            super().__init__(body)
            self.status = status
            self.reason = reason
            self.headers = msg

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    return _Resp()


def test_gh_cli_transport_falls_back_to_verified_https_on_windows_x509(tmp_path, monkeypatch):
    pem = tmp_path / "proxy_ca.pem"
    pem.write_text("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n", encoding="utf-8")

    monkeypatch.setattr(transport_mod, "_is_windows", lambda: True)
    monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:65185")
    monkeypatch.setenv("GH_TOKEN", "synthetic-bot-token")

    seen_ssl_args = []
    seen_opener_handlers = []
    seen_requests = []

    def fake_create_default_context(*, cafile=None, capath=None, cadata=None):
        seen_ssl_args.append(cafile)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.check_hostname = True
        return ctx

    class _FakeOpener:
        def open(self, req, timeout=None):
            seen_requests.append((req.get_method(), req.full_url, dict(req.header_items()), req.data))
            return _fake_http_response(200, b'{"login":"ellmos-multi-bot"}')

    def fake_build_opener(*handlers):
        seen_opener_handlers.extend(handlers)
        for h in handlers:
            if isinstance(h, urllib.request.HTTPSHandler):
                assert h._context.verify_mode == ssl.CERT_REQUIRED
                assert h._context.check_hostname is True
        assert any(isinstance(h, urllib.request.ProxyHandler) for h in handlers)
        return _FakeOpener()

    monkeypatch.setattr(ssl, "create_default_context", fake_create_default_context)
    monkeypatch.setattr(urllib.request, "build_opener", fake_build_opener)

    transport = GhCliTransport(
        runner=lambda *a, **kw: _x509_gh_failure(),
        coordinator=Coordinator(tmp_path / "coord"),
    )
    data, error = transport.get("user")
    assert error is None
    assert data == {"login": "ellmos-multi-bot"}
    assert seen_ssl_args == [str(pem)]
    assert seen_requests[0][0] == "GET"
    assert seen_requests[0][1] == "https://api.github.com/user"
    headers_lower = {k.lower(): v for k, v in seen_requests[0][2].items()}
    assert headers_lower["authorization"] == "Bearer synthetic-bot-token"


def test_gh_cli_transport_https_fallback_handles_graphql_and_pagination(tmp_path, monkeypatch):
    pem = tmp_path / "proxy_ca.pem"
    pem.write_text("dummy", encoding="utf-8")
    monkeypatch.setattr(transport_mod, "_is_windows", lambda: True)
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(pem))
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.setenv("GH_TOKEN", "synthetic-bot-token")

    monkeypatch.setattr(ssl, "create_default_context", lambda **kw: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))

    urls = []

    class _FakeOpener:
        def open(self, req, timeout=None):
            urls.append((req.get_method(), req.full_url, req.data))
            if req.full_url.endswith("/graphql"):
                return _fake_http_response(200, b'{"data":{"viewer":{"login":"ellmos-multi-bot"}}}')
            if req.full_url.endswith("/issues"):
                return _fake_http_response(
                    200,
                    b'[{"number":1}]',
                    headers=[("Link", '<https://api.github.com/repos/ellmos-ai/r/issues?page=2>; rel="next"')],
                )
            return _fake_http_response(200, b'[{"number":2}]')

    monkeypatch.setattr(urllib.request, "build_opener", lambda *h: _FakeOpener())

    transport = GhCliTransport(
        runner=lambda *a, **kw: _x509_gh_failure(),
        coordinator=Coordinator(tmp_path / "coord"),
    )
    gql_data, gql_err = transport.request("POST", "graphql", {"query": "query { viewer { login } }"})
    assert gql_err is None
    assert gql_data == {"data": {"viewer": {"login": "ellmos-multi-bot"}}}

    items, page_err = transport.get_paginated("repos/ellmos-ai/r/issues")
    assert page_err is None
    assert items == [{"number": 1}, {"number": 2}]


def test_gh_cli_transport_https_fallback_preserves_rate_hold_and_redacts_token(tmp_path, monkeypatch):
    pem = tmp_path / "proxy_ca.pem"
    pem.write_text("dummy", encoding="utf-8")
    monkeypatch.setattr(transport_mod, "_is_windows", lambda: True)
    monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    token = "synthetic-secret-token-xyz"

    monkeypatch.setattr(ssl, "create_default_context", lambda **kw: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))

    opener_calls = []

    class _RateOpener:
        def open(self, req, timeout=None):
            opener_calls.append(req.full_url)
            hdrs = email.message.Message()
            hdrs.add_header("Retry-After", "90")
            raise urllib.error.HTTPError(
                req.full_url,
                429,
                "Too Many Requests",
                hdrs,
                io.BytesIO(f"rate limit for {token}".encode("utf-8")),
            )

    monkeypatch.setattr(urllib.request, "build_opener", lambda *h: _RateOpener())

    coord = Coordinator(tmp_path / "rate", clock=lambda: 1000)
    transport = GhCliTransport(runner=lambda *a, **kw: _x509_gh_failure(), coordinator=coord)
    data, error = transport.get_for_token(token, "user")
    assert opener_calls == ["https://api.github.com/user"]
    assert data is None and error == "GitHub rate HOLD; no automatic retry or account fallback"
    assert token not in error
    rate_state = json.loads((coord.root / "github-com-rate.json").read_text(encoding="utf-8"))
    assert rate_state["not_before"] == 1090
    # Rate hold persisted in coordinator so next call stops before transport
    data2, error2 = transport.get("user")
    assert data2 is None and "HOLD" in (error2 or "")


def test_gh_cli_transport_https_fallback_fails_closed_on_tls_error_without_token_leak(tmp_path, monkeypatch):
    pem = tmp_path / "proxy_ca.pem"
    pem.write_text("dummy", encoding="utf-8")
    monkeypatch.setattr(transport_mod, "_is_windows", lambda: True)
    monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    token = "synthetic-secret-tls-token"
    monkeypatch.setenv("GH_TOKEN", token)

    monkeypatch.setattr(ssl, "create_default_context", lambda **kw: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))

    opener_calls = []

    class _TlsFailOpener:
        def open(self, req, timeout=None):
            opener_calls.append(req.full_url)
            raise urllib.error.URLError(ssl.SSLError(f"CERTIFICATE_VERIFY_FAILED token={token}"))

    monkeypatch.setattr(urllib.request, "build_opener", lambda *h: _TlsFailOpener())

    transport = GhCliTransport(
        runner=lambda *a, **kw: _x509_gh_failure(),
        coordinator=Coordinator(tmp_path / "tlsfail"),
    )
    data, error = transport.get("user")
    assert opener_calls == ["https://api.github.com/user"]
    assert data is None and error
    assert token not in error


def test_real_loopback_tls_verification_with_ssl_cert_file(tmp_path, monkeypatch):
    pytest.importorskip("cryptography")
    from datetime import datetime, timedelta, timezone
    import ipaddress
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    ca_pem = tmp_path / "ca.pem"
    key_pem = tmp_path / "key.pem"
    ca_pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_pem.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            payload = b'{"login":"ellmos-multi-bot"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv_ctx.load_cert_chain(certfile=str(ca_pem), keyfile=str(key_pem))
    server.socket = srv_ctx.wrap_socket(server.socket, server_side=True)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setattr(transport_mod, "_is_windows", lambda: True)
        monkeypatch.setenv("SSL_CERT_FILE", str(ca_pem))
        monkeypatch.setenv("NO_PROXY", "127.0.0.1")
        monkeypatch.delenv("HTTPS_PROXY", raising=False)
        monkeypatch.delenv("https_proxy", raising=False)
        monkeypatch.setenv("GH_TOKEN", "synthetic-loopback-token")

        monkeypatch.setattr(transport_mod, "GITHUB_API_BASE", f"https://127.0.0.1:{port}")
        t = GhCliTransport(runner=lambda *a, **kw: _x509_gh_failure(), coordinator=Coordinator(tmp_path / "loop"))
        data, err = t.get("user")
        assert err is None and data == {"login": "ellmos-multi-bot"}

        # Wrong CA must fail closed (strict TLS verification, never CERT_NONE).
        wrong_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        wrong_cert = (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "wrong-ca")]))
            .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "wrong-ca")]))
            .public_key(wrong_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(wrong_key, hashes.SHA256())
        )
        wrong_pem = tmp_path / "wrong.pem"
        wrong_pem.write_bytes(wrong_cert.public_bytes(serialization.Encoding.PEM))
        monkeypatch.setenv("SSL_CERT_FILE", str(wrong_pem))
        data_bad, err_bad = t.get("user")
        assert data_bad is None and err_bad is not None
    finally:
        server.shutdown()
        server.server_close()


def test_git_base_environment_and_auth_config_honor_windows_ssl_cert_file(tmp_path, monkeypatch):
    pem = tmp_path / "proxy_ca.pem"
    pem.write_text("dummy", encoding="utf-8")
    monkeypatch.setattr(transport_mod, "_is_windows", lambda: True)
    monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    monkeypatch.setenv("GIT_SSL_NO_VERIFY", "1")
    env = typed_actions._git_base_environment()
    assert env["GIT_SSL_CAINFO"] == str(pem)
    assert "GIT_SSL_NO_VERIFY" not in env
    flags = typed_actions._git_auth_config("example/repo")
    assert "http.sslBackend=openssl" in flags
    assert "http.sslVerify=true" in flags

    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "missing.pem"))
    monkeypatch.delenv("REQUESTS_CA_BUNDLE", raising=False)
    env_missing = typed_actions._git_base_environment()
    assert "GIT_SSL_CAINFO" not in env_missing


@pytest.mark.parametrize(
    "args",
    [
        ["--hostname", "enterprise.internal", "user"],
        ["--hostname=enterprise.internal", "user"],
        ["--hostname"],
    ],
)
def test_https_fallback_rejects_unsupported_hostname_without_sending_token(tmp_path, monkeypatch, args):
    pem = tmp_path / "proxy_ca.pem"
    pem.write_text("dummy", encoding="utf-8")
    monkeypatch.setattr(transport_mod, "_is_windows", lambda: True)
    monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    monkeypatch.setenv("GH_TOKEN", "synthetic-secret-token")

    opened = []

    def fail_build_opener(*_handlers):
        opened.append(True)
        raise AssertionError("opener must not be called for unsupported hostname")

    monkeypatch.setattr(urllib.request, "build_opener", fail_build_opener)

    transport = GhCliTransport(
        runner=lambda *a, **kw: _x509_gh_failure(),
        coordinator=Coordinator(tmp_path / "badhost"),
    )
    res = transport._invoke_https_fallback(args)
    assert res.returncode == 1
    assert not opened
    with pytest.raises(ValueError, match="unsupported API hostname"):
        GhCliTransport._parse_api_args(args, None)


@pytest.mark.parametrize(
    ("args", "stdin"),
    [
        (["--input", "secret.json", "user"], "{}"),
        (["--input=secret.json", "user"], "{}"),
        (["--input", "-", "user"], None),
        (["--input=-", "user"], None),
        (["--input"], "{}"),
    ],
)
def test_https_fallback_rejects_unsupported_input_target(tmp_path, monkeypatch, args, stdin):
    pem = tmp_path / "proxy_ca.pem"
    pem.write_text("dummy", encoding="utf-8")
    monkeypatch.setattr(transport_mod, "_is_windows", lambda: True)
    monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    monkeypatch.setenv("GH_TOKEN", "synthetic-secret-token")

    opened = []

    def fail_build_opener(*_handlers):
        opened.append(True)
        raise AssertionError("opener must not be called for unsupported --input target")

    monkeypatch.setattr(urllib.request, "build_opener", fail_build_opener)

    transport = GhCliTransport(
        runner=lambda *a, **kw: _x509_gh_failure(),
        coordinator=Coordinator(tmp_path / "badinput"),
    )
    res = transport._invoke_https_fallback(args, stdin=stdin)
    assert res.returncode == 1
    assert not opened
    with pytest.raises(ValueError, match="unsupported --input target"):
        GhCliTransport._parse_api_args(args, stdin)
