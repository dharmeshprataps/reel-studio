"""Loopback HTTPS OAuth callback; no tunnel or system certificate installation."""
from __future__ import annotations

import html
import os
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .library import LibraryError


def callback_certificate(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    directory.chmod(0o700)
    certificate, key = directory / "localhost-cert.pem", directory / "localhost-key.pem"
    if certificate.is_file() and key.is_file():
        key.chmod(0o600)
        return certificate, key
    config = directory / "openssl.cnf"
    config.write_text("[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n[dn]\nCN=localhost\n[ext]\nsubjectAltName=DNS:localhost,IP:127.0.0.1\nbasicConstraints=CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n")
    # Precreate the private key with restrictive mode before openssl writes it.
    fd = os.open(key, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    os.close(fd)
    try:
        result = subprocess.run(["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(key), "-out", str(certificate), "-days", "365", "-config", str(config)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=20)
        if result.returncode:
            raise LibraryError("Could not create the local OAuth HTTPS certificate")
    except (OSError, subprocess.TimeoutExpired):
        raise LibraryError("OpenSSL is required for the local HTTPS OAuth callback") from None
    finally:
        key.chmod(0o600)
    return certificate, key


class LocalInstagramCallback:
    def __init__(self, service, redirect_uri, *, portal_url="http://127.0.0.1:8878/#instagram"):
        parsed = urlsplit(redirect_uri)
        if parsed.scheme != "https" or parsed.hostname not in {"localhost", "127.0.0.1"} or not parsed.port:
            raise LibraryError("Local callback requires an HTTPS localhost URL with an explicit port")
        certificate, key = callback_certificate(service.store.dbpath.parent / "instagram-tls")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(str(certificate), str(key))

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                # The query contains a short-lived authorization code.
                pass

            def do_GET(self):
                target = urlsplit(self.path)
                try:
                    host = urlsplit("//" + self.headers.get("Host", ""))
                    valid_host = (host.hostname in {"localhost", "127.0.0.1"} and host.port == parsed.port
                                  and not host.username and not host.password)
                except ValueError:
                    valid_host = False
                if not valid_host or target.path != "/instagram/callback" or len(self.path) > 16384:
                    return self._page(404, "Callback not found")
                if not target.query:
                    return self._page(200, "Secure local callback is ready",
                        "This certificate is used only on localhost. Return to Reel Studio and choose Connect Instagram.")
                try:
                    service.complete_redirect(parsed._replace(query=target.query).geturl())
                except LibraryError as exc:
                    return self._page(400, "Instagram connection needs attention", str(exc))
                self.send_response(303)
                self.send_header("Location", portal_url)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def _page(self, status, title, message=""):
                payload = ("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
                    "<title>Reel Studio · Instagram</title><body style='font:18px system-ui;max-width:640px;margin:10vh auto;padding:24px'>"
                    "<h1>" + html.escape(title) + "</h1><p>" + html.escape(message) + "</p><a href='" + html.escape(portal_url, quote=True)
                    + "'>Return to Reel Studio</a></body></html>").encode()
                self.send_response(status)
                for name, value in {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(payload)),
                    "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
                    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(("127.0.0.1", parsed.port), Handler)
        self.server.daemon_threads = True
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .2},
                                       name="instagram-oauth-callback", daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
