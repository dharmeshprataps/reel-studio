"""Meta protocol and secret-boundary tests; no network or real Keychain calls."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from clip_pipeline.instagram_client import (
    InstagramAPIError, InstagramClient, SCOPES, _http_json,
    authorization_url, safe_upload_diagnostics, validate_redirect, validate_version,
)
from clip_pipeline.instagram_secrets import MacKeychain
from clip_pipeline.library import LibraryError


class ScriptedTransport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append({"method": method, "url": url, "headers": headers,
                           "body": body, "timeout": timeout})
        if not self.responses:
            raise AssertionError("Unexpected extra Meta request")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class Response:
    def __init__(self, data, status=200):
        self.data = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.status = status

    def read(self, limit=-1):
        return self.data if limit < 0 else self.data[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def query(call):
    return parse_qs(urlsplit(call["url"]).query)


class InstagramOAuthTests(unittest.TestCase):
    def config(self, **changes):
        return {"app_id": "12345", "redirect_uri": "https://localhost:8879/instagram/callback",
                "graph_version": "v27.0", **changes}

    def test_oauth_uses_meta_host_and_exact_registered_redirect_and_state(self):
        state = "one-use-state-with-+&/?characters"
        parsed = urlsplit(authorization_url(self.config(), state))
        fields = parse_qs(parsed.query)
        self.assertEqual((parsed.scheme, parsed.hostname, parsed.path),
                         ("https", "www.facebook.com", "/v27.0/dialog/oauth"))
        self.assertEqual(fields["redirect_uri"], [self.config()["redirect_uri"]])
        self.assertEqual(fields["state"], [state])
        self.assertEqual(fields["response_type"], ["code"])
        self.assertEqual(set(fields["scope"][0].split(",")), set(SCOPES))
        self.assertNotIn("password", fields)
        self.assertNotIn("client_secret", fields)

    def test_business_configuration_replaces_scope(self):
        fields = parse_qs(urlsplit(authorization_url(self.config(config_id="9988"), "state")).query)
        self.assertEqual(fields["config_id"], ["9988"])
        self.assertEqual(fields["override_default_response_type"], ["true"])
        self.assertNotIn("scope", fields)

    def test_redirect_rejects_credentials_query_fragment_and_wrong_path(self):
        for value in ["https://name:secret@example.com/instagram/callback",
                      "https://localhost/instagram/callback?code=secret",
                      "https://localhost/instagram/callback#secret", "https://localhost/elsewhere",
                      "http://remote.example/instagram/callback", "file:///instagram/callback"]:
            with self.subTest(value=value), self.assertRaises(LibraryError):
                validate_redirect(value)
        self.assertEqual(validate_redirect(self.config()["redirect_uri"]), self.config()["redirect_uri"])

    def test_graph_version_rejects_path_or_query_injection(self):
        for value in [None, "27.0", "v27.0/else", "v27.0?secret=x", "https://evil.example"]:
            with self.subTest(value=value), self.assertRaises(LibraryError):
                validate_version(value)
        self.assertEqual(validate_version("v27.0"), "v27.0")

    def test_code_exchange_then_long_lived_exchange_remains_server_side(self):
        transport = ScriptedTransport({"access_token": "short-private"},
                                      {"access_token": "long-private", "expires_in": 5184000})
        result = InstagramClient(transport=transport).exchange_code(self.config(), "app-private", "code-private")
        self.assertEqual(result["access_token"], "long-private")
        self.assertEqual(query(transport.calls[0])["redirect_uri"], [self.config()["redirect_uri"]])
        self.assertEqual(query(transport.calls[0])["code"], ["code-private"])
        self.assertEqual(query(transport.calls[1])["grant_type"], ["fb_exchange_token"])
        self.assertEqual(query(transport.calls[1])["fb_exchange_token"], ["short-private"])
        self.assertTrue(all(urlsplit(call["url"]).hostname == "graph.facebook.com" for call in transport.calls))

    def test_missing_short_token_stops_before_long_token_exchange(self):
        transport = ScriptedTransport({"expires_in": 100})
        with self.assertRaises(InstagramAPIError):
            InstagramClient(transport=transport).exchange_code(self.config(), "secret", "code")
        self.assertEqual(len(transport.calls), 1)

    def test_empty_long_lived_token_is_rejected(self):
        transport = ScriptedTransport({"access_token": "short"}, {"access_token": ""})
        with self.assertRaises(InstagramAPIError):
            InstagramClient(transport=transport).exchange_code(self.config(), "secret", "code")


class InstagramAccountTests(unittest.TestCase):
    def page(self, identifier="11", **changes):
        return {"id": identifier, "name": "Managed page", "access_token": "page-private",
                "tasks": ["MANAGE", "CREATE_CONTENT"], **changes}

    def test_account_selection_matches_username_not_first_page(self):
        transport = ScriptedTransport(
            {"data": [self.page("11"), self.page("22")]},
            {"instagram_business_account": {"id": "111"}},
            {"id": "111", "username": "another_account", "account_type": "BUSINESS"},
            {"instagram_business_account": {"id": "222"}},
            {"id": "222", "username": "IndianRightWing_Geopolitics", "account_type": "MEDIA_CREATOR"})
        account = InstagramClient(transport=transport).find_account("user-private", "@indianrightwing_geopolitics")
        self.assertEqual(account["account_id"], "222")
        self.assertEqual(account["username"], "indianrightwing_geopolitics")
        self.assertEqual(account["page_id"], "22")
        self.assertEqual(account["page_access_token"], "page-private")
        self.assertEqual(account["account_type"], "PROFESSIONAL")
        self.assertEqual(query(transport.calls[2])["fields"], ["id,username"])
        self.assertEqual(transport.calls[2]["headers"]["Authorization"], "Bearer user-private")

    def test_similar_username_is_not_authorized_as_target(self):
        transport = ScriptedTransport(
            {"data": [self.page()]}, {"instagram_business_account": {"id": "111"}},
            {"id": "111", "username": "indianrightwing_geopolitics_backup"})
        with self.assertRaisesRegex(InstagramAPIError, "do not include"):
            InstagramClient(transport=transport).find_account("user-private", "indianrightwing_geopolitics")

    def test_empty_page_discovery_explains_no_assets_without_exposing_payload(self):
        transport = ScriptedTransport({"data": [], "access_token": "provider-private"})
        with self.assertRaises(InstagramAPIError) as caught:
            InstagramClient(transport=transport).find_account("user-private", "target")
        error = caught.exception
        self.assertIn("Discovery: returned_pages=0", str(error))
        self.assertEqual(error.diagnostics["returned_pages"], 0)
        self.assertTrue(all(type(value) is int for value in error.diagnostics.values()))
        self.assertNotIn("provider-private", str(error))
        self.assertNotIn("user-private", str(error))

    def test_discovery_counts_distinguish_skipped_pages_missing_link_and_wrong_user(self):
        transport = ScriptedTransport(
            {"data": [self.page("11", access_token=None), self.page("22", tasks=["ANALYZE"]),
                      self.page("33"), self.page("44")]},
            {}, {"instagram_business_account": {"id": "444"}},
            {"id": "444", "username": "other_account", "private": "profile-private"})
        with self.assertRaises(InstagramAPIError) as caught:
            InstagramClient(transport=transport).find_account("user-private", "target")
        error = caught.exception
        self.assertEqual(error.diagnostics, {"returned_pages": 4, "invalid_page_id": 0,
            "missing_page_token": 1, "missing_content_task": 1,
            "missing_instagram_business_account": 1, "username_mismatch": 1})
        for reason in ["missing_page_token=1", "missing_content_task=1",
                       "missing_instagram_business_account=1", "username_mismatch=1"]:
            self.assertIn(reason, str(error))
        public = str(error) + json.dumps(error.diagnostics)
        for secret in ["user-private", "page-private", "profile-private", "other_account"]:
            self.assertNotIn(secret, public)
        self.assertEqual(len(transport.calls), 4)

    def test_connected_instagram_field_does_not_bypass_required_business_association(self):
        transport = ScriptedTransport({"data": [self.page()]},
                                      {"connected_instagram_account": {"id": "111"}})
        with self.assertRaises(InstagramAPIError) as caught:
            InstagramClient(transport=transport).find_account("user-private", "target")
        self.assertEqual(caught.exception.diagnostics["missing_instagram_business_account"], 1)
        self.assertEqual(len(transport.calls), 2)

    def test_discovery_counts_bad_page_ids_without_returning_untrusted_identifier(self):
        transport = ScriptedTransport({"data": [self.page("../private-value")]})
        with self.assertRaises(InstagramAPIError) as caught:
            InstagramClient(transport=transport).find_account("user-private", "target")
        self.assertEqual(caught.exception.diagnostics["invalid_page_id"], 1)
        self.assertNotIn("private-value", str(caught.exception))
        self.assertEqual(len(transport.calls), 1)

    def test_page_without_content_permissions_cannot_be_selected(self):
        for tasks in [[], ["ANALYZE"], ["ADVERTISE", "MODERATE"]]:
            transport = ScriptedTransport(
                {"data": [self.page(tasks=tasks)]}, {"instagram_business_account": {"id": "111"}},
                {"id": "111", "username": "target"})
            with self.subTest(tasks=tasks), self.assertRaises(InstagramAPIError):
                InstagramClient(transport=transport).find_account("user-private", "target")

    def test_documented_profile_plus_content_and_full_control_tasks_are_eligible(self):
        for task in ["PROFILE_PLUS_CREATE_CONTENT", "PROFILE_PLUS_FULL_CONTROL"]:
            transport = ScriptedTransport({"data": [self.page(tasks=[task])]},
                {"instagram_business_account": {"id": "111"}},
                {"id": "111", "username": "target", "account_type": "MEDIA_CREATOR"})
            with self.subTest(task=task):
                account = InstagramClient(transport=transport).find_account("user-private", "target")
                self.assertEqual(account["account_id"], "111")

    def configured_page(self, **changes):
        return {"id": "12345", "name": "Known Page", "access_token": "direct-page-private",
                "can_post": True, "instagram_business_account": {"id": "111"}, **changes}

    def test_explicit_page_fallback_requires_and_returns_exact_professional_identity(self):
        transport = ScriptedTransport({"data": []}, self.configured_page(),
            {"id": "111", "username": "Target", "account_type": "MEDIA_CREATOR"})
        account = InstagramClient(transport=transport).find_account("user-private", "@target", expected_page_id="12345")
        self.assertEqual(account["page_id"], "12345")
        self.assertEqual(account["username"], "target")
        self.assertEqual(account["page_access_basis"], "can_post")
        self.assertEqual(account["discovery_method"], "configured_page")
        self.assertEqual(transport.calls[1]["headers"]["Authorization"], "Bearer user-private")
        self.assertEqual(query(transport.calls[1])["fields"], ["id,name,access_token,instagram_business_account,can_post"])
        self.assertEqual(transport.calls[2]["headers"]["Authorization"], "Bearer user-private")
        self.assertEqual(query(transport.calls[2])["fields"], ["id,username"])
        self.assertEqual(account["account_type"], "PROFESSIONAL")

    def test_documented_ig_user_identity_needs_no_unsupported_account_type_field(self):
        transport = ScriptedTransport({"data": []}, self.configured_page(),
            {"id": "111", "username": "target"})
        account = InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id="12345")
        self.assertEqual(account["account_type"], "PROFESSIONAL")
        self.assertEqual(query(transport.calls[2])["fields"], ["id,username"])
        self.assertEqual(transport.calls[2]["headers"]["Authorization"], "Bearer user-private")

    def test_explicit_page_fallback_rejects_false_missing_or_nonboolean_post_access(self):
        for access in [False, None, 1, "true"]:
            transport = ScriptedTransport({"data": []}, self.configured_page(can_post=access),
                {"id": "76543"}, {"data": []}, {"id": "111", "username": "target", "account_type": "BUSINESS"}, {})
            with self.subTest(can_post=access), self.assertRaisesRegex(InstagramAPIError, "configured_page_can_post_not_confirmed=1"):
                InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id="12345")
            self.assertEqual(len(transport.calls), 6)

    def test_active_exact_current_user_content_role_is_separate_access_proof(self):
        for task in ["MANAGE", "CREATE_CONTENT", "PROFILE_PLUS_CREATE_CONTENT", "PROFILE_PLUS_FULL_CONTROL"]:
            transport = ScriptedTransport({"data": []}, self.configured_page(can_post=False),
                {"id": "76543"}, {"data": [{"id": "76543", "is_active": True, "tasks": [task]}]},
                {"id": "111", "username": "target", "account_type": "MEDIA_CREATOR"})
            with self.subTest(task=task):
                account = InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id="12345")
                self.assertEqual(account["page_access_basis"], "active_user_content_role")
                self.assertEqual(account["username"], "target")
                self.assertEqual(urlsplit(transport.calls[2]["url"]).path, "/v27.0/me")
                self.assertEqual(transport.calls[2]["headers"]["Authorization"], "Bearer user-private")
                self.assertEqual(urlsplit(transport.calls[3]["url"]).path, "/v27.0/12345/roles")
                self.assertEqual(transport.calls[3]["headers"]["Authorization"], "Bearer direct-page-private")
                self.assertEqual(query(transport.calls[3]), {"uid": ["76543"], "fields": ["id,is_active,tasks"], "limit": ["100"]})

    def test_direct_discovery_diagnoses_all_available_fields_before_rejecting_access(self):
        details = self.configured_page()
        del details["can_post"]
        transport = ScriptedTransport({"data": []}, details, {"id": "76543"}, {"data": []},
            {"id": "111", "username": "target", "account_type": "BUSINESS"}, {})
        with self.assertRaises(InstagramAPIError) as caught:
            InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id="12345")
        diagnostics = caught.exception.diagnostics
        for key in ["configured_page_id_match", "configured_page_token_present",
                    "configured_page_instagram_business_account_present", "configured_page_can_post_missing",
                    "configured_instagram_id_match", "configured_instagram_username_match",
                    "configured_instagram_professional", "configured_page_content_access_unconfirmed"]:
            self.assertEqual(diagnostics[key], 1, key)
        self.assertEqual(diagnostics["configured_page_active_user_content_role"], 0)
        self.assertNotIn("direct-page-private", str(caught.exception))

    def test_roles_proof_rejects_wrong_user_inactive_missing_tasks_and_permission_failures(self):
        cases = [
            {"data": [{"id": "99999", "is_active": True, "tasks": ["MANAGE"]}]},
            {"data": [{"id": "76543", "is_active": False, "tasks": ["MANAGE"]}]},
            {"data": [{"id": "76543", "is_active": 1, "tasks": ["MANAGE"]}]},
            {"data": [{"id": "76543", "tasks": ["MANAGE"]}]},
            {"data": [{"id": "76543", "is_active": True, "tasks": ["ANALYZE"]}]},
            {"data": [{"id": "76543", "is_active": True}]},
            InstagramAPIError("Meta rejected the request (HTTP 400, code 200)", code=200),
        ]
        for roles in cases:
            transport = ScriptedTransport({"data": []}, self.configured_page(can_post=False),
                {"id": "76543"}, roles, {"id": "111", "username": "target", "account_type": "BUSINESS"}, {})
            with self.subTest(roles=str(roles)), self.assertRaises(InstagramAPIError) as caught:
                InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id="12345")
            self.assertEqual(caught.exception.diagnostics["configured_page_content_access_unconfirmed"], 1)
            if isinstance(roles, InstagramAPIError):
                self.assertEqual(caught.exception.diagnostics["configured_page_role_error_code"], 200)

    def test_invalid_current_user_id_never_enters_role_query(self):
        transport = ScriptedTransport({"data": []}, self.configured_page(can_post=False),
            {"id": "../not-a-user"}, {"id": "111", "username": "target", "account_type": "BUSINESS"}, {})
        with self.assertRaises(InstagramAPIError) as caught:
            InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id="12345")
        self.assertEqual(caught.exception.diagnostics["configured_page_current_user_unresolved"], 1)
        self.assertFalse(any("/roles" in call["url"] for call in transport.calls))

    def publishing_preflight_transport(self, response, *, username="target"):
        return ScriptedTransport({"data": []}, self.configured_page(can_post=False),
            {"id": "76543"}, {"data": []}, {"id": "111", "username": username}, response)

    def test_instagram_publishing_preflight_confirms_access_even_with_exhausted_quota(self):
        for usage in [0, 100, 101]:
            transport = self.publishing_preflight_transport({"data": [{"quota_usage": usage,
                "config": {"quota_total": 100, "quota_duration": 86400}}]})
            with self.subTest(usage=usage):
                account = InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id="12345")
                self.assertEqual(account["page_access_basis"], "publishing_limit_preflight")
                self.assertEqual(account["account_type"], "PROFESSIONAL")
                self.assertEqual(urlsplit(transport.calls[-1]["url"]).path, "/v27.0/111/content_publishing_limit")
                self.assertEqual(transport.calls[-1]["headers"]["Authorization"], "Bearer user-private")
                self.assertEqual(query(transport.calls[-1])["fields"], ["config,quota_usage"])

    def test_publishing_preflight_rejects_malformed_missing_negative_and_boolean_quotas(self):
        valid = {"quota_usage": 0, "config": {"quota_total": 100, "quota_duration": 86400}}
        rows = [None, {}, {"quota_usage": 0}, {"quota_usage": -1, "config": valid["config"]},
                {"quota_usage": True, "config": valid["config"]}, {"quota_usage": 0.0, "config": valid["config"]},
                {"quota_usage": 0, "config": {"quota_total": 0, "quota_duration": 86400}},
                {"quota_usage": 0, "config": {"quota_total": True, "quota_duration": 86400}},
                {"quota_usage": 0, "config": {"quota_total": 100}},
                {"quota_usage": 0, "config": {"quota_total": 100, "quota_duration": 0}},
                {"quota_usage": 0, "config": {"quota_total": 100, "quota_duration": -1}},
                {"quota_usage": 0, "config": {"quota_total": 100, "quota_duration": True}}]
        for row in rows:
            transport = self.publishing_preflight_transport({"data": [row]})
            with self.subTest(row=row), self.assertRaises(InstagramAPIError) as caught:
                InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id="12345")
            self.assertEqual(caught.exception.diagnostics["configured_instagram_publishing_limit_malformed"], 1)
            self.assertEqual(caught.exception.diagnostics["configured_page_content_access_unconfirmed"], 1)

    def test_denied_publishing_preflight_is_safe_failure_not_access_evidence(self):
        transport = self.publishing_preflight_transport(InstagramAPIError("private-provider-detail", code=200))
        with self.assertRaises(InstagramAPIError) as caught:
            InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id="12345")
        self.assertEqual(caught.exception.diagnostics["configured_instagram_publishing_limit_request_failed"], 1)
        self.assertEqual(caught.exception.diagnostics["configured_instagram_publishing_limit_error_code"], 200)
        for value in ["private-provider-detail", "user-private", "direct-page-private"]:
            self.assertNotIn(value, str(caught.exception))

    def test_wrong_instagram_identity_never_sends_publishing_preflight(self):
        transport = self.publishing_preflight_transport({"data": [{"quota_usage": 0,
            "config": {"quota_total": 100, "quota_duration": 86400}}]}, username="other_account")
        with self.assertRaises(InstagramAPIError) as caught:
            InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id="12345")
        self.assertEqual(caught.exception.diagnostics["configured_instagram_username_mismatch"], 1)
        self.assertEqual(len(transport.calls), 5)
        self.assertFalse(any("content_publishing_limit" in call["url"] for call in transport.calls))

    def test_missing_token_and_association_are_reported_together_with_false_can_post(self):
        transport = ScriptedTransport({"data": []}, {"id": "12345", "can_post": False})
        with self.assertRaises(InstagramAPIError) as caught:
            InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id="12345")
        self.assertEqual(caught.exception.diagnostics["configured_page_can_post_false"], 1)
        self.assertEqual(caught.exception.diagnostics["configured_page_token_missing"], 1)
        self.assertEqual(caught.exception.diagnostics["configured_page_instagram_business_account_missing"], 1)
        self.assertEqual(len(transport.calls), 2)

    def test_explicit_page_fallback_rejects_wrong_page_or_missing_token_and_association(self):
        cases = [({"id": "99999"}, "configured_page_id_mismatch"),
                 ({"access_token": None}, "configured_page_token_missing"),
                 ({"access_token": ""}, "configured_page_token_missing"),
                 ({"access_token": "   "}, "configured_page_token_missing"),
                 ({"instagram_business_account": None, "connected_instagram_account": {"id": "111"}},
                  "configured_page_instagram_business_account_missing")]
        for changes, reason in cases:
            transport = ScriptedTransport({"data": []}, self.configured_page(**changes))
            with self.subTest(changes=changes), self.assertRaisesRegex(InstagramAPIError, reason + "=1"):
                InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id="12345")
            self.assertEqual(len(transport.calls), 2)

    def test_explicit_page_fallback_rejects_wrong_instagram_node_or_username(self):
        for profile, reason in [({"id": "999", "username": "target", "account_type": "BUSINESS"}, "configured_instagram_id_mismatch"),
            ({"id": "111", "username": "target_backup", "account_type": "BUSINESS"}, "configured_instagram_username_mismatch")]:
            transport = ScriptedTransport({"data": []}, self.configured_page(), profile)
            with self.subTest(profile=profile), self.assertRaisesRegex(InstagramAPIError, reason + "=1") as caught:
                InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id="12345")
            self.assertNotIn("direct-page-private", str(caught.exception))
            self.assertNotIn("user-private", str(caught.exception))

    def test_explicit_page_identity_also_filters_enumerated_pages(self):
        transport = ScriptedTransport({"data": [self.page("99999")]}, self.configured_page(),
            {"id": "111", "username": "target", "account_type": "BUSINESS"})
        account = InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id="12345")
        self.assertEqual(account["page_id"], "12345")
        self.assertFalse(any(urlsplit(call["url"]).path.endswith("/99999") for call in transport.calls))

    def test_invalid_configured_page_id_cannot_trigger_any_request(self):
        for value in ["../12345", "1234", "1" * 41, 12345, None, "12345?access_token=private"]:
            transport = ScriptedTransport()
            with self.subTest(value=value), self.assertRaises(LibraryError):
                InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id=value)
            self.assertEqual(transport.calls, [])

    def test_direct_page_and_profile_errors_identify_bounded_stage_without_changing_code(self):
        for responses, stage, reason in [
            ([{"data": []}, InstagramAPIError("Meta rejected the request (HTTP 400, code 200)", code=200)],
             "Configured Facebook Page check", "configured_page_request_failed"),
            ([{"data": []}, self.configured_page(), InstagramAPIError("Meta rejected the request (HTTP 400, code 100)", code=100)],
             "Configured Page Instagram profile check", "configured_instagram_request_failed")]:
            transport = ScriptedTransport(*responses)
            with self.subTest(stage=stage), self.assertRaises(InstagramAPIError) as caught:
                InstagramClient(transport=transport).find_account("user-private", "target", expected_page_id="12345")
            self.assertIn(stage, str(caught.exception))
            self.assertIn(caught.exception.code, {100, 200})
            self.assertEqual(caught.exception.diagnostics[reason], 1)
            if reason == "configured_instagram_request_failed":
                self.assertIn("configured_page_token_present=1", str(caught.exception))
                self.assertIn("configured_page_instagram_business_account_present=1", str(caught.exception))

    def test_pagination_rebuilds_fixed_meta_url_and_uses_cursor(self):
        transport = ScriptedTransport(
            {"data": [], "paging": {"next": "https://attacker.example/?access_token=private",
                                     "cursors": {"after": "next cursor+/="}}},
            {"data": [self.page()]}, {"instagram_business_account": {"id": "111"}},
            {"id": "111", "username": "target"})
        account = InstagramClient(transport=transport).find_account("user-private", "target")
        self.assertEqual(account["account_id"], "111")
        self.assertEqual(query(transport.calls[1])["after"], ["next cursor+/="])
        self.assertTrue(all(urlsplit(call["url"]).hostname == "graph.facebook.com" for call in transport.calls))
        self.assertNotIn("user-private", transport.calls[1]["url"])

    def test_repeated_pagination_is_bounded(self):
        page = {"data": [], "paging": {"next": "https://graph.facebook.com/more", "cursors": {"after": "same"}}}
        transport = ScriptedTransport(*([page] * 20))
        with self.assertRaises(InstagramAPIError):
            InstagramClient(transport=transport).find_account("user-private", "target")
        self.assertLessEqual(len(transport.calls), 20)

    def test_unusable_page_identifier_is_not_inserted_in_api_path(self):
        transport = ScriptedTransport({"data": [self.page("../secret"), self.page("22")]},
            {"instagram_business_account": {"id": "222"}}, {"id": "222", "username": "target"})
        self.assertEqual(InstagramClient(transport=transport).find_account("private", "target")["account_id"], "222")
        self.assertTrue(all("../secret" not in call["url"] for call in transport.calls))


class InstagramTransportTests(unittest.TestCase):
    def test_get_places_bearer_in_header_and_rejects_arbitrary_api_path(self):
        transport = ScriptedTransport({"id": "123"})
        client = InstagramClient(transport=transport)
        client.request("GET", "/123", token="token-private", fields={"fields": "id,username", "after": None})
        call = transport.calls[0]
        self.assertEqual(call["headers"]["Authorization"], "Bearer token-private")
        self.assertNotIn("token-private", call["url"])
        self.assertNotIn("after", query(call))
        for path in ["https://attacker.example/123", "/123?access_token=x", "/../123", "/123#x"]:
            with self.subTest(path=path), self.assertRaises(LibraryError):
                client.request("GET", path, token="token-private")
        self.assertEqual(len(transport.calls), 1)

    def test_create_upload_container_then_publish_have_distinct_contracts(self):
        transport = ScriptedTransport({"id": "123", "uri": "https://rupload.facebook.com/ig-api-upload/v27.0/123"},
                                      {"status_code": "FINISHED"}, {"id": "888", "config_issue": "CAPTION_NOT_ATTACHED"})
        client = InstagramClient(transport=transport)
        client.create_reel("777", "private", "A question?\nShow credit")
        form = parse_qs(transport.calls[0]["body"].decode())
        self.assertEqual(form["media_type"], ["REELS"])
        self.assertEqual(form["upload_type"], ["resumable"])
        self.assertEqual(form["caption"], ["A question?\nShow credit"])
        self.assertNotIn("video_url", form)
        client.container_status("123", "private")
        self.assertEqual(query(transport.calls[1])["fields"], ["status_code,status"])
        published = client.publish("777", "123", "private")
        self.assertEqual(parse_qs(transport.calls[2]["body"].decode())["creation_id"], ["123"])
        self.assertEqual(published["id"], "888")
        self.assertEqual(published["config_issue"], "CAPTION_NOT_ATTACHED")

    def test_empty_insights_are_unavailable_and_not_invented_zero_metrics(self):
        transport = ScriptedTransport({"data": []})
        result = InstagramClient(transport=transport).media_insights("123", "private")
        self.assertEqual(result, {"data": []})
        metrics = set(query(transport.calls[0])["metric"][0].split(","))
        self.assertTrue({"views", "reach", "likes", "comments", "saved", "shares"}.issubset(metrics))
        self.assertFalse({"impressions", "plays"} & metrics)

    def test_non_object_response_is_controlled_and_mutation_is_uncertain(self):
        for method in ["GET", "POST"]:
            for response in [None, [], "wrong", 1]:
                with self.subTest(method=method, response=response), self.assertRaises(InstagramAPIError) as raised:
                    InstagramClient(transport=ScriptedTransport(response)).request(method, "/123")
                self.assertEqual(raised.exception.uncertain, method == "POST")

    def test_http_errors_expose_codes_but_redact_provider_text_and_request_secrets(self):
        secret = "never-display-private-secret"
        for status in [400, 503]:
            exc = HTTPError("https://graph.facebook.com/?client_secret=" + secret, status, "bad", {},
                            io.BytesIO(json.dumps({"error": {"message": secret, "code": 190}}).encode()))
            with patch("clip_pipeline.instagram_client.urlopen", side_effect=exc), self.assertRaises(InstagramAPIError) as raised:
                _http_json("POST", "https://graph.facebook.com/?client_secret=" + secret, {}, secret.encode(), 1)
            self.assertNotIn(secret, str(raised.exception))
            self.assertEqual(raised.exception.code, 190)
            self.assertEqual(raised.exception.transient, status >= 500)
            self.assertEqual(raised.exception.uncertain, status >= 500)
            self.assertEqual(raised.exception.http_status, status)

    def test_http_throttle_without_graph_code_retains_safe_status(self):
        exc = HTTPError("https://graph.facebook.com/?access_token=private", 429, "slow down", {},
                        io.BytesIO(b'{"error":{"message":"private"}}'))
        with patch("clip_pipeline.instagram_client.urlopen", side_effect=exc):
            with self.assertRaises(InstagramAPIError) as raised:
                _http_json("GET", "https://graph.facebook.com/?access_token=private", {}, None, 1)
        self.assertEqual(raised.exception.http_status, 429)
        self.assertIsNone(raised.exception.code)
        self.assertTrue(raised.exception.transient)
        self.assertFalse(raised.exception.uncertain)
        self.assertNotIn("private", str(raised.exception))

    def test_http_malformed_error_payload_is_still_a_redacted_controlled_error(self):
        for payload in [b"not json", b"[]", b'{"error":"provider-private-secret"}']:
            exc = HTTPError("https://graph.facebook.com/?client_secret=private", 503, "bad", {}, io.BytesIO(payload))
            with self.subTest(payload=payload):
                with patch("clip_pipeline.instagram_client.urlopen", side_effect=exc):
                    with self.assertRaises(InstagramAPIError) as raised:
                        _http_json("POST", "https://graph.facebook.com/?client_secret=private", {}, None, 1)
                self.assertNotIn("private", str(raised.exception))

    def test_network_errors_never_echo_url_and_post_result_is_uncertain(self):
        for method in ["GET", "POST"]:
            with patch("clip_pipeline.instagram_client.urlopen", side_effect=URLError("secret-token-url")):
                with self.assertRaises(InstagramAPIError) as raised:
                    _http_json(method, "https://graph.facebook.com/?access_token=secret", {}, None, 1)
            self.assertNotIn("secret", str(raised.exception))
            self.assertTrue(raised.exception.transient)
            self.assertEqual(raised.exception.uncertain, method == "POST")


class InstagramUploadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.video = Path(self.temp.name) / "reel.mp4"
        self.video.write_bytes(b"0123456789" * 140000)
        self.uri = "https://rupload.facebook.com/ig-api-upload/v27.0/123456"

    def connection(self, response=None):
        connection = Mock()
        connection.getresponse.return_value = response or Response({"success": True})
        return connection

    def test_streams_original_bytes_with_oauth_and_size_without_one_large_read(self):
        connection = self.connection()
        with patch("clip_pipeline.instagram_client.http.client.HTTPSConnection", return_value=connection) as factory:
            result = InstagramClient().upload_file(self.uri, "token-private", self.video)
        self.assertTrue(result["success"])
        self.assertEqual(factory.call_args.args, ("rupload.facebook.com",))
        connection.putrequest.assert_called_once_with("POST", "/ig-api-upload/v27.0/123456")
        headers = dict(call.args for call in connection.putheader.call_args_list)
        self.assertEqual(headers["Authorization"], "OAuth token-private")
        self.assertEqual(headers["offset"], "0")
        self.assertEqual(headers["file_size"], str(self.video.stat().st_size))
        self.assertEqual(headers["Content-Length"], headers["file_size"])
        chunks = [call.args[0] for call in connection.send.call_args_list]
        self.assertGreater(len(chunks), 1)
        self.assertLessEqual(max(map(len, chunks)), 1024 * 1024)
        self.assertEqual(b"".join(chunks), self.video.read_bytes())
        connection.close.assert_called_once()

    def test_upload_destination_must_be_exact_official_versioned_container_path(self):
        for uri in ["http://rupload.facebook.com/ig-api-upload/v27.0/123456",
                    "https://rupload.facebook.com.attacker.example/ig-api-upload/v27.0/123456",
                    "https://private:token@rupload.facebook.com/ig-api-upload/v27.0/123456",
                    "https://rupload.facebook.com:444/ig-api-upload/v27.0/123456",
                    "https://rupload.facebook.com/else/123456",
                    "https://rupload.facebook.com/ig-api-upload/../wrong",
                    "https://rupload.facebook.com/ig-api-upload/v27.0/123456?secret=private",
                    "https://rupload.facebook.com/ig-api-upload/v27.0/123456#private"]:
            with self.subTest(uri=uri), patch("clip_pipeline.instagram_client.http.client.HTTPSConnection") as factory:
                with self.assertRaises(InstagramAPIError):
                    InstagramClient().upload_file(uri, "private", self.video)
                factory.assert_not_called()

    def test_upload_failure_closes_connection_and_redacts_body(self):
        connection = self.connection(Response({"error": "provider-private-secret"}, status=503))
        with patch("clip_pipeline.instagram_client.http.client.HTTPSConnection", return_value=connection):
            with self.assertRaises(InstagramAPIError) as raised:
                InstagramClient().upload_file(self.uri, "token-private", self.video)
        self.assertNotIn("private", str(raised.exception))
        self.assertEqual(str(raised.exception), "Meta video upload failed (HTTP 503)")
        self.assertEqual(raised.exception.http_status, 503)
        self.assertTrue(raised.exception.transient)
        connection.close.assert_called_once()

    def test_upload_http_rejection_preserves_safe_status_and_numeric_code(self):
        for provider_code, expected in [(2207009, 2207009), ("provider-private-secret", None)]:
            response = Response({"error": {"code": provider_code, "message": "provider-private-secret"}}, status=400)
            connection = self.connection(response)
            with self.subTest(code=expected), patch("clip_pipeline.instagram_client.http.client.HTTPSConnection", return_value=connection):
                with self.assertRaises(InstagramAPIError) as raised:
                    InstagramClient().upload_file(self.uri, "token-private", self.video)
            expected_message = "Meta video upload failed (HTTP 400" + (", code %s" % expected if expected is not None else "") + ")"
            self.assertEqual(str(raised.exception), expected_message)
            self.assertEqual(raised.exception.http_status, 400)
            self.assertEqual(raised.exception.code, expected)
            self.assertFalse(raised.exception.transient)
            self.assertFalse(raised.exception.uncertain)
            self.assertNotIn("private", str(raised.exception))
            connection.close.assert_called_once()

    def test_upload_non_success_confirmation_preserves_controlled_failure(self):
        connection = self.connection(Response({"success": False, "message": "provider-private-secret"}))
        with patch("clip_pipeline.instagram_client.http.client.HTTPSConnection", return_value=connection):
            with self.assertRaises(InstagramAPIError) as raised:
                InstagramClient().upload_file(self.uri, "token-private", self.video)
        self.assertEqual(str(raised.exception), "Meta did not confirm the video upload")
        self.assertFalse(raised.exception.transient)
        self.assertFalse(raised.exception.uncertain)
        self.assertNotIn("private", str(raised.exception))
        connection.close.assert_called_once()

    def test_upload_diagnostics_count_only_completed_sends_and_redact_exception_text(self):
        connection = self.connection()
        connection.send.side_effect = [None, ConnectionResetError(54, "provider-private-secret")]
        with patch("clip_pipeline.instagram_client.http.client.HTTPSConnection", return_value=connection), \
             patch("clip_pipeline.instagram_client.time.monotonic", side_effect=[10.0, 12.3456]):
            with self.assertRaises(InstagramAPIError) as raised:
                InstagramClient().upload_file(self.uri, "token-private", self.video)
        self.assertEqual(raised.exception.diagnostics, {
            "stage": "sending_body", "exception_type": "ConnectionResetError", "errno": 54,
            "body_bytes_sent": 1024 * 1024, "file_size": self.video.stat().st_size,
            "elapsed_seconds": 2.346})
        self.assertNotIn("private", str(raised.exception) + json.dumps(raised.exception.diagnostics))
        connection.getresponse.assert_not_called()
        connection.close.assert_called_once()

    def test_upload_diagnostics_keep_only_safe_provider_fields(self):
        response = Response({"error": {"code": 2207009, "error_subcode": 99, "message": "provider-private-secret"},
            "debug_info": {"type": "ProcessingFailedError", "retriable": False, "message": "provider-private-secret"},
            "access_token": "provider-private-secret"}, status=400)
        connection = self.connection(response)
        with patch("clip_pipeline.instagram_client.http.client.HTTPSConnection", return_value=connection):
            with self.assertRaises(InstagramAPIError) as raised:
                InstagramClient().upload_file(self.uri, "token-private", self.video)
        info = raised.exception.diagnostics
        self.assertEqual(info["stage"], "validating_response")
        self.assertEqual(info["http_status"], 400)
        self.assertEqual(info["error_code"], 2207009)
        self.assertEqual(info["error_subcode"], 99)
        self.assertEqual(info["debug_type"], "ProcessingFailedError")
        self.assertIs(info["retriable"], False)
        self.assertEqual(info["body_bytes_sent"], self.video.stat().st_size)
        self.assertNotIn("private", str(raised.exception) + json.dumps(info))

    def test_upload_diagnostic_sanitizer_rejects_none_nonfinite_and_secret_bearing_values(self):
        self.assertEqual(safe_upload_diagnostics(None), {})
        for elapsed in (float("nan"), float("inf"), 2**10000, -1, None, "provider-private-secret"):
            self.assertEqual(safe_upload_diagnostics({"stage": "provider-private-secret",
                "exception_type": "provider-private-secret", "debug_type": "provider-private-secret",
                "elapsed_seconds": elapsed, "body_bytes_sent": "provider-private-secret", "file_size": True,
                "errno": None, "http_status": None, "error_code": "provider-private-secret",
                "error_subcode": True, "retriable": "provider-private-secret",
                "access_token": "provider-private-secret"}), {})

    def test_upload_unreadable_or_non_object_confirmation_is_controlled(self):
        for payload in [b"not json", b"[]", b"null", b'{"success":false}',
                        b'{"success":false,"debug_info":null,"error":null}']:
            connection = self.connection(Response(payload))
            with self.subTest(payload=payload), patch("clip_pipeline.instagram_client.http.client.HTTPSConnection", return_value=connection):
                with self.assertRaises(InstagramAPIError):
                    InstagramClient().upload_file(self.uri, "token-private", self.video)
            connection.close.assert_called_once()

    def test_interrupted_upload_never_falls_through_to_automatic_publish(self):
        connection = self.connection()
        connection.send.side_effect = TimeoutError("private connection details")
        with patch("clip_pipeline.instagram_client.http.client.HTTPSConnection", return_value=connection):
            with self.assertRaisesRegex(InstagramAPIError, "requires reconciliation") as raised:
                InstagramClient().upload_file(self.uri, "private", self.video)
        self.assertTrue(raised.exception.transient)
        self.assertIsNone(raised.exception.code)
        self.assertIsNone(raised.exception.http_status)
        self.assertNotIn("private", str(raised.exception))
        connection.getresponse.assert_not_called()
        connection.close.assert_called_once()


class InstagramSecretBoundaryTests(unittest.TestCase):
    def test_separate_catalogues_use_separate_opaque_keychain_service_names(self):
        first, again, other = MacKeychain("/tmp/first.sqlite3"), MacKeychain("/tmp/first.sqlite3"), MacKeychain("/tmp/other.sqlite3")
        self.assertEqual(first.service, again.service)
        self.assertNotEqual(first.service, other.service)
        self.assertNotIn("/tmp/first", first.service)
        self.assertFalse(first._loaded)

    def test_invalid_credentials_are_rejected_before_any_keychain_operation(self):
        keychain = MacKeychain("/tmp/temporary.sqlite3")
        for value in [None, "", 12, "private\x00value", "x" * 65537]:
            with self.subTest(value_type=type(value).__name__), patch.object(keychain, "_load") as load:
                with self.assertRaises(LibraryError):
                    keychain.set("access-token", value)
                load.assert_not_called()

    def test_non_mac_platform_fails_instead_of_creating_plaintext_fallback(self):
        keychain = MacKeychain("/tmp/temporary.sqlite3")
        with patch("clip_pipeline.instagram_secrets.sys.platform", "linux"), patch("clip_pipeline.instagram_secrets.ctypes.CDLL") as library:
            with self.assertRaisesRegex(LibraryError, "requires macOS Keychain"):
                keychain.get("access-token")
            library.assert_not_called()

    def test_access_denied_is_actionable_without_exposing_credentials(self):
        with self.assertRaisesRegex(LibraryError, "unlock the login keychain"):
            MacKeychain._check(-25293)


if __name__ == "__main__":
    unittest.main()
