"""Official Meta Facebook Login for Business + Instagram publishing client.

Reels are uploaded directly to Meta's resumable endpoint. No public media
server, private Instagram API, password, or browser cookie is required.
"""
from __future__ import annotations

import http.client
import json
import math
import re
import ssl
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from .library import LibraryError

DEFAULT_GRAPH_VERSION = "v27.0"
SCOPES = ("instagram_basic", "instagram_content_publish", "instagram_manage_insights",
          "pages_show_list", "pages_read_engagement")
# Meta's Instagram overview lists these current Page tasks alongside the
# older task names. Each grants content creation or full control.
PAGE_CONTENT_TASKS = frozenset({"MANAGE", "CREATE_CONTENT", "PROFILE_PLUS_CREATE_CONTENT", "PROFILE_PLUS_FULL_CONTROL"})


class InstagramAPIError(LibraryError):
    def __init__(self, message, *, code=None, transient=False, uncertain=False, diagnostics=None, http_status=None):
        super().__init__(message)
        self.code, self.transient, self.uncertain = code, transient, uncertain
        self.diagnostics = diagnostics
        self.http_status = http_status


def safe_upload_diagnostics(value):
    """Allow only bounded diagnostic scalars, never provider prose or URLs."""
    if not isinstance(value, dict):
        return {}
    result = {}
    allowed = {
        "stage": {"preparing_file", "preparing_connection", "sending_headers", "sending_body",
                  "reading_response", "decoding_response", "validating_response"},
        "exception_type": {"InstagramAPIError", "LibraryError", "TimeoutError", "OSError",
            "ConnectionResetError", "ConnectionAbortedError", "ConnectionRefusedError", "BrokenPipeError",
            "FileNotFoundError", "PermissionError", "SSLError", "SSLEOFError", "SSLCertVerificationError",
            "HTTPException", "RemoteDisconnected", "BadStatusLine", "IncompleteRead",
            "CannotSendRequest", "CannotSendHeader", "ResponseNotReady", "JSONDecodeError", "UnicodeDecodeError"},
        "debug_type": {"ProcessingFailedError"},
    }
    for key, choices in allowed.items():
        item = value.get(key)
        if isinstance(item, str) and item in choices:
            result[key] = item
    bounds = {"body_bytes_sent": (0, 2**63-1), "file_size": (0, 2**63-1),
              "errno": (-2**31, 2**31-1), "http_status": (100, 599),
              "error_code": (0, 2**31-1), "error_subcode": (0, 2**31-1)}
    for key, (low, high) in bounds.items():
        item = value.get(key)
        if type(item) is int and low <= item <= high:
            result[key] = item
    elapsed = value.get("elapsed_seconds")
    if type(elapsed) in (int, float) and 0 <= elapsed <= 604800 and math.isfinite(elapsed):
        result["elapsed_seconds"] = round(elapsed, 3)
    if type(value.get("retriable")) is bool:
        result["retriable"] = value["retriable"]
    return result


def validate_version(value):
    if not isinstance(value, str) or not re.fullmatch(r"v\d{1,2}\.\d", value):
        raise LibraryError("Graph API version must look like v27.0")
    return value


def validate_redirect(value):
    if not isinstance(value, str) or len(value) > 2048:
        raise LibraryError("Provide the OAuth redirect URL registered in the Meta app")
    parsed = urlsplit(value)
    if (parsed.username or parsed.password or parsed.query or parsed.fragment
            or not parsed.hostname or parsed.path != "/instagram/callback"):
        raise LibraryError("OAuth redirect URL must end in /instagram/callback without query parameters")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}):
        raise LibraryError("OAuth redirects require HTTPS, except a localhost development callback")
    return value


def authorization_url(config, state):
    fields = {"client_id": config["app_id"], "redirect_uri": validate_redirect(config["redirect_uri"]),
              "state": state, "response_type": "code"}
    if config.get("config_id"):
        fields.update(config_id=config["config_id"], override_default_response_type="true")
    else:
        fields["scope"] = ",".join(SCOPES)
    return "https://www.facebook.com/" + validate_version(config["graph_version"]) + "/dialog/oauth?" + urlencode(fields)


def _http_json(method, url, headers, body, timeout):
    try:
        with urlopen(Request(url, data=body, headers=headers, method=method), timeout=timeout) as response:
            return json.loads(response.read(2 * 1024 * 1024))
    except HTTPError as exc:
        try:
            error = json.loads(exc.read(65536)).get("error", {})
            error = error if isinstance(error, dict) else {}
        except (ValueError, OSError, AttributeError):
            error = {}
        # Never include request URL/body: the OAuth exchange contains credentials.
        raise InstagramAPIError("Meta rejected the request (HTTP %s, code %s)" % (exc.code, error.get("code", "unknown")),
                                code=error.get("code"), transient=bool(error.get("is_transient") or exc.code == 429 or exc.code >= 500),
                                uncertain=method == "POST" and exc.code >= 500, http_status=exc.code) from None
    except (URLError, TimeoutError, OSError) as exc:
        raise InstagramAPIError("Meta could not be reached; check the connection and retry",
                                transient=True, uncertain=method == "POST") from None
    except (ValueError, TypeError):
        raise InstagramAPIError("Meta returned an unreadable response", uncertain=method == "POST") from None


class InstagramClient:
    def __init__(self, graph_version=DEFAULT_GRAPH_VERSION, *, transport=None):
        self.version = validate_version(graph_version)
        self.base = "https://graph.facebook.com/" + self.version
        self.transport = transport or _http_json

    def request(self, method, path, *, token=None, fields=None):
        if not isinstance(path, str) or not re.fullmatch(r"/[A-Za-z0-9_/-]+", path):
            raise LibraryError("Invalid Meta API path")
        fields = {key: value for key, value in (fields or {}).items() if value is not None}
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        url, body = self.base + path, None
        if method == "GET":
            if fields:
                url += "?" + urlencode(fields)
        else:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            body = urlencode(fields).encode()
        data = self.transport(method, url, headers, body, 40)
        if not isinstance(data, dict):
            raise InstagramAPIError("Meta returned an unexpected response", uncertain=method == "POST")
        return data

    def exchange_code(self, config, app_secret, code):
        short = self.request("GET", "/oauth/access_token", fields={"client_id": config["app_id"],
            "client_secret": app_secret, "redirect_uri": config["redirect_uri"], "code": code})
        token = short.get("access_token")
        if not isinstance(token, str) or not token:
            raise InstagramAPIError("Meta did not return an access token")
        long = self.request("GET", "/oauth/access_token", fields={"grant_type": "fb_exchange_token",
            "client_id": config["app_id"], "client_secret": app_secret, "fb_exchange_token": token})
        if not isinstance(long.get("access_token"), str) or not long["access_token"]:
            raise InstagramAPIError("Meta did not return a long-lived access token")
        return long

    def find_account(self, user_token, expected_username, *, expected_page_id=""):
        """Inspect only the Pages returned for the authenticated user.

        Pagination is bounded and rebuilt from the provider cursor rather than
        following an arbitrary URL containing an access token. An explicitly
        configured Page may be inspected directly when enumeration finds no
        matching account; that route independently requires a Page token,
        the exact professional Instagram identity, and explicit content-access
        evidence from Page can_post, an active User role, or Instagram's
        publishing-permission-protected quota endpoint.
        """
        if (not isinstance(expected_page_id, str)
                or (expected_page_id and not re.fullmatch(r"\d{5,40}", expected_page_id))):
            raise LibraryError("Facebook Page ID must contain 5–40 digits or be empty")
        after = None
        # Counts only: never attach Page responses, tokens, provider URLs, or
        # profile payloads to an error displayed by the local callback.
        diagnostics = {"returned_pages": 0, "invalid_page_id": 0,
                       "missing_page_token": 0, "missing_content_task": 0,
                       "missing_instagram_business_account": 0, "username_mismatch": 0}
        for _ in range(20):
            pages = self.request("GET", "/me/accounts", token=user_token,
                                 fields={"fields": "id,name,access_token,tasks", "limit": 100, "after": after})
            for page in pages.get("data", []):
                diagnostics["returned_pages"] += 1
                page_id, page_token = str(page.get("id", "")), page.get("access_token")
                if not page_id.isdigit():
                    diagnostics["invalid_page_id"] += 1
                    continue
                if expected_page_id and page_id != expected_page_id:
                    diagnostics["unexpected_page_id"] = diagnostics.get("unexpected_page_id", 0) + 1
                    continue
                if not isinstance(page_token, str):
                    diagnostics["missing_page_token"] += 1
                    continue
                if not PAGE_CONTENT_TASKS.intersection(page.get("tasks") or []):
                    diagnostics["missing_content_task"] += 1
                    continue
                details = self.request("GET", "/" + page_id, token=page_token,
                                       fields={"fields": "instagram_business_account"})
                account_id = str((details.get("instagram_business_account") or {}).get("id", ""))
                if not account_id.isdigit():
                    diagnostics["missing_instagram_business_account"] += 1
                    continue
                profile = self.request("GET", "/" + account_id, token=user_token,
                                       fields={"fields": "id,username"})
                username = str(profile.get("username", "")).lstrip("@").lower()
                if str(profile.get("id", "")) != account_id:
                    diagnostics["instagram_id_mismatch"] = diagnostics.get("instagram_id_mismatch", 0) + 1
                    continue
                if username == expected_username.lstrip("@").lower():
                    return {"account_id": account_id, "username": username,
                            "account_type": "PROFESSIONAL", "page_id": page_id,
                            "page_name": page.get("name"), "page_access_token": page_token}
                diagnostics["username_mismatch"] += 1
            after = ((pages.get("paging") or {}).get("cursors") or {}).get("after")
            if not (pages.get("paging") or {}).get("next") or not after:
                break
        if expected_page_id:
            # Business-assigned Pages may be missing from /me/accounts. The
            # supplied ID is a discovery hint, never proof of access. Meta
            # must return a usable Page token. Each content-access evidence
            # basis is checked independently and recorded honestly.
            try:
                details = self.request("GET", "/" + expected_page_id, token=user_token,
                    fields={"fields": "id,name,access_token,instagram_business_account,can_post"})
            except InstagramAPIError as exc:
                raise InstagramAPIError("Configured Facebook Page check: " + str(exc), code=exc.code,
                    transient=exc.transient, uncertain=exc.uncertain,
                    diagnostics={**diagnostics, "configured_page_request_failed": 1}) from None
            page_token = details.get("access_token")
            account = details.get("instagram_business_account")
            account_id = str(account.get("id", "")) if isinstance(account, dict) else ""
            page_matches = str(details.get("id", "")) == expected_page_id
            token_present = isinstance(page_token, str) and bool(page_token.strip())
            association_present = account_id.isdigit()
            diagnostics["configured_page_id_match"] = int(page_matches)
            diagnostics["configured_page_token_present"] = int(token_present)
            diagnostics["configured_page_instagram_business_account_present"] = int(association_present)
            if "can_post" not in details:
                diagnostics["configured_page_can_post_missing"] = 1
            elif details["can_post"] is True:
                diagnostics["configured_page_can_post_true"] = 1
            elif details["can_post"] is False:
                diagnostics["configured_page_can_post_false"] = 1
            else:
                diagnostics["configured_page_can_post_invalid"] = 1
            if details.get("can_post") is not True:
                diagnostics["configured_page_can_post_not_confirmed"] = 1
            if not page_matches:
                diagnostics["configured_page_id_mismatch"] = 1
            if not token_present:
                diagnostics["configured_page_token_missing"] = 1
            if not association_present:
                diagnostics["configured_page_instagram_business_account_missing"] = 1
            if page_matches and token_present and association_present:
                access_basis = "can_post" if details.get("can_post") is True else None
                if access_basis is None and self._configured_page_role_access(user_token, page_token, expected_page_id, diagnostics):
                    access_basis = "active_user_content_role"
                try:
                    profile = self.request("GET", "/" + account_id, token=user_token,
                                           fields={"fields": "id,username"})
                except InstagramAPIError as exc:
                    summary = ", ".join("%s=%s" % (key, count) for key, count in diagnostics.items()
                                        if key == "returned_pages" or count)
                    raise InstagramAPIError("Configured Page Instagram profile check: " + str(exc) + ". Discovery: " + summary + ".", code=exc.code,
                        transient=exc.transient, uncertain=exc.uncertain,
                        diagnostics={**diagnostics, "configured_instagram_request_failed": 1}) from None
                username = str(profile.get("username", "")).lstrip("@").lower()
                diagnostics["configured_instagram_id_match"] = int(str(profile.get("id", "")) == account_id)
                diagnostics["configured_instagram_username_match"] = int(username == expected_username.lstrip("@").lower())
                # This ID came from Page.instagram_business_account. The
                # documented IGUser node represents a Business/Creator
                # account; it does not expose an account_type field.
                diagnostics["configured_instagram_professional"] = int(str(profile.get("id", "")) == account_id)
                if str(profile.get("id", "")) != account_id:
                    diagnostics["configured_instagram_id_mismatch"] = 1
                elif username != expected_username.lstrip("@").lower():
                    diagnostics["configured_instagram_username_mismatch"] = 1
                else:
                    if access_basis is None and self._configured_instagram_publish_access(account_id, user_token, diagnostics):
                        access_basis = "publishing_limit_preflight"
                    if access_basis:
                        return {"account_id": account_id, "username": username,
                                "account_type": "PROFESSIONAL", "page_id": expected_page_id,
                                "page_name": details.get("name"), "page_access_token": page_token,
                                "discovery_method": "configured_page", "page_access_basis": access_basis}
                    diagnostics["configured_page_content_access_unconfirmed"] = 1
        summary = ", ".join("%s=%s" % (key, count) for key, count in diagnostics.items()
                            if key == "returned_pages" or count)
        raise InstagramAPIError("The authorized Facebook Pages do not include @%s. Use a Creator/Business Instagram account linked to a Page you manage and allow that Page during Meta authorization. Discovery: %s." % (expected_username, summary),
                                diagnostics=diagnostics)

    def _configured_page_role_access(self, user_token, page_token, page_id, diagnostics):
        """Read one bounded roles edge; only the authenticated active User counts.

        Business-assigned people may not appear here. Missing rows, inactive
        roles, errors, or insufficient tasks never imply ownership/access.
        Only counts and numeric provider error codes enter diagnostics.
        """
        diagnostics["configured_page_roles_checked"] = 1
        try:
            user = self.request("GET", "/me", token=user_token, fields={"fields": "id"})
            user_id = str(user.get("id", ""))
            if not user_id.isdigit():
                diagnostics["configured_page_current_user_unresolved"] = 1
                return False
            roles = self.request("GET", "/" + page_id + "/roles", token=page_token,
                                 fields={"uid": user_id, "fields": "id,is_active,tasks", "limit": 100})
        except InstagramAPIError as exc:
            diagnostics["configured_page_role_lookup_failed"] = 1
            if type(exc.code) is int:
                diagnostics["configured_page_role_error_code"] = exc.code
            return False
        rows = roles.get("data", [])
        rows = rows[:100] if isinstance(rows, list) else []
        diagnostics["configured_page_role_rows"] = len(rows)
        diagnostics["configured_page_active_user_content_role"] = 0
        for row in rows:
            if (isinstance(row, dict) and str(row.get("id", "")) == user_id
                    and row.get("is_active") is True
                    and PAGE_CONTENT_TASKS.intersection(row.get("tasks") or [])):
                diagnostics["configured_page_active_user_content_role"] = 1
                return True
        return False

    def _configured_instagram_publish_access(self, account_id, user_token, diagnostics):
        """Read Instagram's publishing-permission-protected quota endpoint.

        This is independent of Facebook Page visitor-posting capability and
        does not upload or publish. A full quota still proves the request was
        authorized; the actual worker checks remaining quota before posting.
        """
        diagnostics["configured_instagram_publishing_limit_checked"] = 1
        try:
            response = self.publishing_limit(account_id, user_token)
        except InstagramAPIError as exc:
            diagnostics["configured_instagram_publishing_limit_request_failed"] = 1
            if type(exc.code) is int:
                diagnostics["configured_instagram_publishing_limit_error_code"] = exc.code
            return False
        rows = response.get("data", [])
        rows = rows[:10] if isinstance(rows, list) else []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("config"), dict):
                continue
            usage = row.get("quota_usage")
            total = row["config"].get("quota_total")
            duration = row["config"].get("quota_duration")
            if (type(usage) is int and usage >= 0 and type(total) is int and total > 0
                    and type(duration) is int and duration > 0):
                diagnostics["configured_instagram_publishing_limit_confirmed"] = 1
                return True
        diagnostics["configured_instagram_publishing_limit_malformed"] = 1
        return False

    def permissions(self, user_token):
        response = self.request("GET", "/me/permissions", token=user_token)
        return sorted({row["permission"] for row in response.get("data", [])
                       if isinstance(row, dict) and row.get("status") == "granted" and isinstance(row.get("permission"), str)})

    def create_reel(self, account_id, token, caption):
        return self.request("POST", "/" + str(account_id) + "/media", token=token,
                            fields={"media_type": "REELS", "upload_type": "resumable", "caption": caption,
                                    "share_to_feed": "true"})

    def upload_file(self, upload_uri, token, path):
        """Stream one file without loading the MP4 into 16 GB shared memory."""
        if not isinstance(upload_uri, str):
            raise InstagramAPIError("Meta returned an unexpected upload destination")
        try:
            parsed = urlsplit(upload_uri)
            port = parsed.port
        except ValueError:
            raise InstagramAPIError("Meta returned an unexpected upload destination") from None
        if (parsed.scheme != "https" or parsed.hostname != "rupload.facebook.com"
                or port not in {None, 443} or parsed.username or parsed.password
                or not re.fullmatch(r"/ig-api-upload/" + re.escape(self.version) + r"/\d+", parsed.path)
                or parsed.fragment or parsed.query):
            raise InstagramAPIError("Meta returned an unexpected upload destination")
        path = Path(path)
        connection, size, sent = None, None, 0
        stage, started, details = "preparing_file", time.monotonic(), {}
        def diagnostic(exc):
            return safe_upload_diagnostics({**details, "stage": stage,
                "elapsed_seconds": time.monotonic() - started, "file_size": size,
                "body_bytes_sent": sent, "exception_type": type(exc).__name__,
                "errno": getattr(exc, "errno", None)})
        target = parsed.path + ("?" + parsed.query if parsed.query else "")
        try:
            size = path.stat().st_size
            stage = "preparing_connection"
            connection = http.client.HTTPSConnection("rupload.facebook.com", timeout=120,
                                                     context=ssl.create_default_context())
            stage = "sending_headers"
            connection.putrequest("POST", target)
            connection.putheader("Authorization", "OAuth " + token)
            connection.putheader("offset", "0")
            connection.putheader("file_size", str(size))
            connection.putheader("Content-Length", str(size))
            connection.putheader("Content-Type", "application/octet-stream")
            connection.endheaders()
            stage = "sending_body"
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    connection.send(chunk)
                    # Completed send calls only; partial failed sends and
                    # remote receipt cannot be inferred from this counter.
                    sent += len(chunk)
            stage = "reading_response"
            response = connection.getresponse()
            details["http_status"] = response.status
            raw = response.read(65536)
            stage = "decoding_response"
            try:
                data = json.loads(raw)
            except ValueError:
                if response.status < 400:
                    raise
                data = None
            error = data.get("error") if isinstance(data, dict) else None
            error = error if isinstance(error, dict) else {}
            debug = data.get("debug_info") if isinstance(data, dict) else None
            debug = debug if isinstance(debug, dict) else {}
            details.update(error_code=error.get("code"), error_subcode=error.get("error_subcode"),
                           debug_type=debug.get("type"), retriable=debug.get("retriable"))
            stage = "validating_response"
            if response.status >= 400:
                # Keep only a numeric provider code and HTTP status. The
                # provider message/body can contain credentials or URLs.
                code = safe_upload_diagnostics(details).get("error_code")
                diagnostic_text = "HTTP %s" % response.status
                if code is not None:
                    diagnostic_text += ", code %s" % code
                raise InstagramAPIError("Meta video upload failed (%s)" % diagnostic_text,
                                        code=code, http_status=response.status,
                                        transient=response.status >= 500)
            if not isinstance(data, dict) or data.get("success") is not True:
                raise InstagramAPIError("Meta did not confirm the video upload")
            return data
        except LibraryError as exc:
            # LibraryError derives from ValueError. Preserve deliberate,
            # controlled failures instead of relabeling them as transport
            # interruptions in the broad handler below.
            exc.diagnostics = diagnostic(exc)
            raise
        except (TimeoutError, OSError, http.client.HTTPException, ValueError) as exc:
            raise InstagramAPIError("Video upload was interrupted; its saved container requires reconciliation",
                                    transient=True, diagnostics=diagnostic(exc)) from None
        finally:
            if connection is not None:
                connection.close()

    def container_status(self, container_id, token):
        return self.request("GET", "/" + str(container_id), token=token,
                            fields={"fields": "status_code,status"})

    def publish(self, account_id, container_id, token):
        return self.request("POST", "/" + str(account_id) + "/media_publish", token=token,
                            fields={"creation_id": str(container_id)})

    def media_details(self, media_id, token):
        return self.request("GET", "/" + str(media_id), token=token,
                            fields={"fields": "id,permalink,timestamp,media_type"})

    def publishing_limit(self, account_id, token):
        return self.request("GET", "/" + str(account_id) + "/content_publishing_limit", token=token,
                            fields={"fields": "config,quota_usage"})

    def media_insights(self, media_id, token):
        return self.request("GET", "/" + str(media_id) + "/insights", token=token,
                            fields={"metric": "views,reach,likes,comments,saved,shares,total_interactions,ig_reels_avg_watch_time"})
