#!/usr/bin/env python3
"""Offline CLI contract tests; all HTTP traffic stays on loopback."""

import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock


SCRIPTS = Path(__file__).resolve().parent
TOKEN = "test-only-apollo-token"
ITEM = {
    "id": 7, "namespaceId": 12, "key": "timeout", "value": "20001",
    "comment": "old 'comment'\nkeep", "lineNum": 2,
    "dataChangeCreatedBy": "tester", "dataChangeLastModifiedBy": "tester",
}
NAMESPACE = {
    "baseInfo": {"namespaceName": "application", "id": 12},
    "format": "properties",
    "items": [{"item": ITEM, "isModified": True, "isDeleted": False,
               "oldValue": "10000"}],
    "itemModifiedCnt": 1,
}
RELEASE = {
    "id": 19, "name": "release-19", "isAbandoned": False,
    "configurations": '{"timeout":"10000","old.key":"x"}',
    "clusterName": "default", "namespaceName": "application",
}


class ApolloCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix=".apollo-test-", dir=str(SCRIPTS))
        self.root = Path(self.tmp.name)
        self.responses = []
        self.requests = []
        test = self

        class Handler(BaseHTTPRequestHandler):
            def handle_request(self):
                length = int(self.headers.get("Content-Length", 0))
                data = self.rfile.read(length)
                test.requests.append({
                    "method": self.command, "path": self.path,
                    "authorization": self.headers.get("authorization"),
                    "body": json.loads(data) if data else None,
                })
                if test.responses:
                    status, body, headers = test.responses.pop(0)
                else:
                    status, body, headers = 500, b'{"error":"unexpected request"}', {}
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            do_GET = handle_request
            do_POST = handle_request
            do_PUT = handle_request
            do_DELETE = handle_request

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.01),
                                       daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:{}".format(self.server.server_port)
        self.env = dict(os.environ, HOME=str(self.root), APOLLO_APIKEY=TOKEN,
                        APOLLO_BASE_URL=self.base, PYTHONDONTWRITEBYTECODE="1")
        # 临时 HOME 内提供统一配置读取器与最小配置（apollo.py 不再硬编码门户地址 / 凭据路径）
        zdir = self.root / ".zhaopin"
        zdir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path.home() / ".zhaopin" / "team_config.py", zdir / "team_config.py")
        (zdir / "team-config.json").write_text(json.dumps({
            "urls": {"apollo_portal": "http://apollo-portal.test.invalid",
                     "apollo_dev": "https://apollo-dev.test.invalid"},
            "credential_files": {"apollo_apikey": str(zdir / "apolloApikey"),
                                 "apollo_portal_token": str(zdir / "apollo_portal_token")},
        }), encoding="utf-8")
        self.env["ZHAOPIN_TEAM_CONFIG"] = str(zdir / "team-config.json")
        # Intercept the copied legacy curl during RED as well: never contact Apollo.
        shim = self.root / "curl"
        shim.write_text("#!/usr/bin/env python3\nimport os\nprint(os.environ['APOLLO_TEST_NAMESPACE'])\n")
        shim.chmod(0o700)
        self.env["PATH"] = str(self.root) + os.pathsep + os.environ["PATH"]
        self.env["APOLLO_TEST_NAMESPACE"] = json.dumps(NAMESPACE)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def respond(self, body, status=200, headers=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        self.responses.append((status, data, headers or {"Content-Type": "application/json"}))

    def run_cli(self, *args):
        return subprocess.run(["bash", str(SCRIPTS / "apollo.sh"), *args],
                              env=self.env, text=True, capture_output=True, timeout=10,
                              cwd=str(self.root))

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertNotIn(TOKEN, result.stdout)

    def assert_failure(self, result, message):
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(result.stdout, "")
        self.assertIn(message, result.stderr)
        self.assertNotIn(TOKEN, result.stderr)

    def test_raw_namespace_preserves_wrappers_old_value_and_counters(self):
        self.respond(NAMESPACE)
        result = self.run_cli("get-namespace", "app", "DEV", "default", "application", "--json")
        self.assert_success(result)
        self.assertTrue(result.stdout.lstrip().startswith("{"),
                        "--json must output namespace JSON, not a human table: " + result.stdout)
        self.assertEqual(json.loads(result.stdout), NAMESPACE)
        self.assertEqual(len(self.requests), 1)

    def test_namespace_list_json_preserves_raw_array(self):
        self.respond([NAMESPACE])
        result = self.run_cli("get-namespaces", "app", "DEV", "default", "--json")
        self.assert_success(result)
        self.assertEqual(json.loads(result.stdout), [NAMESPACE])

    def test_namespace_table_remains_readable(self):
        self.respond(NAMESPACE)
        result = self.run_cli("get-namespace", "app", "DEV", "default", "application")
        self.assert_success(result)
        self.assertIn("timeout", result.stdout)
        self.assertIn("MODIFIED", result.stdout)
        self.assertIn("modified=1", result.stdout)

    def test_namespace_list_table_remains_readable(self):
        self.respond([NAMESPACE])
        result = self.run_cli("get-namespaces", "app", "DEV", "default")
        self.assert_success(result)
        self.assertIn("application", result.stdout)
        self.assertIn("modified: 1", result.stdout)

    def test_content_namespace_displays_multiline_value(self):
        ns = copy.deepcopy(NAMESPACE)
        ns["format"] = "yaml"
        ns["items"][0]["item"].update(key="content", value="key:\n  nested: '值'\n")
        self.respond(ns)
        result = self.run_cli("get-namespace", "app", "DEV", "default", "data.yaml")
        self.assert_success(result)
        self.assertIn("key:\n  nested: '值'\n", result.stdout)

    def test_get_item_with_quoted_key_outputs_full_item(self):
        ns = copy.deepcopy(NAMESPACE)
        ns["items"][0]["item"]["key"] = "quoted'key\n中文"
        self.respond(ns)
        result = self.run_cli("get-item", "app", "DEV", "default", "application", "quoted'key\n中文")
        self.assert_success(result)
        self.assertEqual(json.loads(result.stdout), ns["items"][0]["item"])

    def test_missing_item_is_not_success(self):
        self.respond(NAMESPACE)
        result = self.run_cli("get-item", "app", "DEV", "default", "application", "absent")
        self.assert_failure(result, "Key not found")

    def test_release_uses_active_paged_array_and_preserves_configurations_string(self):
        self.respond([RELEASE, dict(RELEASE, id=18)])
        result = self.run_cli("get-release", "app", "PRE", "default", "application")
        self.assert_success(result)
        self.assertEqual(json.loads(result.stdout), RELEASE)
        self.assertIsInstance(json.loads(result.stdout)["configurations"], str)
        self.assertEqual(self.requests[0]["path"],
                         "/apps/app/envs/PRE/clusters/default/namespaces/application/releases/active?page=0&size=1")

    def test_empty_active_release_is_null(self):
        self.respond([])
        result = self.run_cli("get-release", "app", "QA", "default", "application")
        self.assert_success(result)
        self.assertEqual(result.stdout.strip(), "null")

    def test_release_404_is_error_not_empty_baseline(self):
        self.respond({"status": 404, "error": "not found"}, status=404)
        result = self.run_cli("get-release", "app", "DEV", "default", "application")
        self.assert_failure(result, "HTTP 404")

    def test_release_rejects_wrong_shape_abandoned_or_invalid_configurations(self):
        for body in ({"content": [RELEASE]}, [None], [dict(RELEASE, isAbandoned=True)],
                     [dict(RELEASE, configurations={})], [dict(RELEASE, configurations="[]")],
                     [dict(RELEASE, configurations="not json")]):
            with self.subTest(body=body):
                self.respond(body)
                result = self.run_cli("get-release", "app", "DEV", "default", "application")
                self.assert_failure(result, "release")

    def test_update_preserves_old_comment_and_all_other_attributes(self):
        value = '{\n  "user": "O\'Brien",\n  "paths": ["a\\\\b", "中文"]\n}'
        self.respond(NAMESPACE)
        self.respond(ITEM)
        result = self.run_cli("update-item", "app", "DEV", "default", "application", "timeout", value)
        self.assert_success(result)
        expected = dict(ITEM, value=value)
        self.assertEqual(self.requests[1]["body"], expected)
        self.assertEqual(self.requests[1]["method"], "PUT")

    def test_explicit_empty_comment_clears_comment(self):
        self.respond(NAMESPACE)
        self.respond(ITEM)
        result = self.run_cli("update-item", "app", "DEV", "default", "application", "timeout", "2", "")
        self.assert_success(result)
        self.assertEqual(self.requests[1]["body"], dict(ITEM, value="2", comment=""))

    def test_quotes_and_injection_literals_are_data_not_executed(self):
        marker = self.root / "injection-executed"
        literal = "';__import__('pathlib').Path({!r}).touch();#".format(str(marker))
        for command in ("create-item", "update-item", "set-item"):
            with self.subTest(command=command):
                ns = copy.deepcopy(NAMESPACE)
                ns["items"][0]["item"]["key"] = literal
                if command != "create-item":
                    self.respond(ns)
                self.respond(dict(ITEM, key=literal, value=literal, comment=literal))
                result = self.run_cli(command, "app", "DEV", "default", "application", literal, literal, literal)
                self.assertFalse(marker.exists(), "Python source injection executed")
                self.assert_success(result)
                self.assertEqual(self.requests[-1]["body"]["key"], literal)
                self.assertEqual(self.requests[-1]["body"]["value"], literal)
                self.assertEqual(self.requests[-1]["body"]["comment"], literal)

    def test_create_payload_retains_original_contract(self):
        self.respond(dict(ITEM, key="new", value="multiline\n'值'", comment="why\n'quote'"))
        result = self.run_cli("create-item", "app", "DEV", "default", "application", "new",
                              "multiline\n'值'", "why\n'quote'")
        self.assert_success(result)
        self.assertEqual(self.requests[0]["body"], {
            "tableViewOperType": "create", "type": "0", "key": "new",
            "value": "multiline\n'值'", "comment": "why\n'quote'",
        })
        self.assertEqual(self.requests[0]["method"], "POST")

    def test_set_updates_existing_without_erasing_comment(self):
        self.respond(NAMESPACE)
        self.respond(ITEM)
        result = self.run_cli("set-item", "app", "DEV", "default", "application", "timeout", "3")
        self.assert_success(result)
        self.assertEqual(self.requests[1]["body"], dict(ITEM, value="3"))
        self.assertIn("Updated existing item", result.stdout)

    def test_set_creates_missing_key(self):
        self.respond(NAMESPACE)
        self.respond(dict(ITEM, key="new", value="3"))
        result = self.run_cli("set-item", "app", "DEV", "default", "application", "new", "3")
        self.assert_success(result)
        self.assertEqual(self.requests[1]["method"], "POST")
        self.assertEqual(self.requests[1]["body"]["comment"], "")
        self.assertIn("Created new item", result.stdout)

    def test_missing_update_does_not_create(self):
        self.respond(NAMESPACE)
        result = self.run_cli("update-item", "app", "DEV", "default", "application", "new", "3")
        self.assert_failure(result, "Key not found")
        self.assertEqual(len(self.requests), 1)

    def test_deleted_items_never_trigger_update_set_or_delete(self):
        ns = copy.deepcopy(NAMESPACE)
        ns["items"][0]["isDeleted"] = True
        for command in ("update-item", "set-item", "delete-item"):
            with self.subTest(command=command):
                self.respond(ns)
                args = [command, "app", "DEV", "default", "application", "timeout"]
                if command != "delete-item":
                    args.append("3")
                before = len(self.requests)
                result = self.run_cli(*args)
                self.assert_failure(result, "deleted")
                self.assertEqual(len(self.requests), before + 1)

    def test_delete_uses_item_id_not_key(self):
        self.respond(NAMESPACE)
        self.respond(None)
        result = self.run_cli("delete-item", "app", "DEV", "default", "application", "timeout")
        self.assert_success(result)
        self.assertEqual(self.requests[1]["method"], "DELETE")
        self.assertEqual(self.requests[1]["path"],
                         "/apps/app/envs/DEV/clusters/default/namespaces/application/items/7")

    def test_publish_payload_escapes_title_and_comment(self):
        self.respond(RELEASE)
        result = self.run_cli("publish", "app", "DEV", "default", "application", "r'1", "why\n'quote'")
        self.assert_success(result)
        self.assertEqual(self.requests[0]["body"], {
            "releaseTitle": "r'1", "releaseComment": "why\n'quote'", "isEmergencyPublish": False,
        })
        self.assertIn("release-19", result.stdout)

    def test_empty_publish_title_gets_timestamp_default(self):
        self.respond(RELEASE)
        result = self.run_cli("publish", "app", "DEV", "default", "application", "", "reason")
        self.assert_success(result)
        self.assertRegex(self.requests[0]["body"]["releaseTitle"], r"^\d{14}-release$")

    def test_path_segments_are_percent_encoded(self):
        self.respond(NAMESPACE)
        result = self.run_cli("get-namespace", "a/b ?#%", "D E V", "c/中文", "ns?#/", "--json")
        self.assert_success(result)
        self.assertEqual(len(self.requests), 1, "Request must use the configured local base URL")
        self.assertEqual(self.requests[0]["path"],
                         "/apps/a%2Fb%20%3F%23%25/envs/D%20E%20V/clusters/c%2F%E4%B8%AD%E6%96%87/namespaces/ns%3F%23%2F")
        self.assertEqual(self.requests[0]["authorization"], TOKEN)

    def test_base_url_path_prefix_is_preserved(self):
        self.env["APOLLO_BASE_URL"] = self.base + "/portal/"
        self.respond([])
        result = self.run_cli("get-namespaces", "app", "DEV", "default", "--json")
        self.assert_success(result)
        self.assertEqual(self.requests[0]["path"], "/portal/apps/app/envs/DEV/clusters/default/namespaces")

    def test_invalid_arguments_fail_before_http(self):
        for args in ((), ("unknown",), ("get-namespace", "app", "DEV", "default"),
                     ("get-namespace", "app", "DEV", "default", "ns", "--other"),
                     ("get-item", "app", "DEV", "default", "ns", "key", "extra"),
                     ("get-release", "app", "DEV", "default", "ns", "--json"),
                     ("update-item", "app", "DEV", "default", "ns", "key"),
                     ("get-namespaces", "", "DEV", "default", "--json")):
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assert_failure(result, "Usage")
                self.assertEqual(self.requests, [])

    def test_unsafe_base_urls_fail_before_http_without_echoing_secrets(self):
        for url in ("file:///tmp/data", "ftp://host", "http://", "https://u:" + TOKEN + "@host",
                    self.base + "?key=" + TOKEN, self.base + "#fragment", self.base + "\n"):
            with self.subTest(url=url):
                self.env["APOLLO_BASE_URL"] = url
                result = self.run_cli("get-namespaces", "app", "DEV", "default", "--json")
                self.assert_failure(result, "APOLLO_BASE_URL")
                self.assertEqual(self.requests, [])

    def test_redirects_never_forward_authorization(self):
        for status in (301, 302, 303, 307, 308):
            with self.subTest(status=status):
                self.respond(b"redirect " + TOKEN.encode(), status=status,
                             headers={"Location": self.base + "/credential-sink"})
                before = len(self.requests)
                result = self.run_cli("get-namespace", "app", "DEV", "default", "application", "--json")
                self.assert_failure(result, "HTTP " + str(status))
                self.assertEqual(len(self.requests), before + 1)

    def test_http_401_does_not_expose_token_or_return_json(self):
        self.respond({"status": 401, "message": TOKEN}, status=401)
        result = self.run_cli("get-namespace", "app", "DEV", "default", "application", "--json")
        self.assert_failure(result, "HTTP 401")

    def test_unknown_http_and_non_json_do_not_succeed(self):
        for status, body in ((202, NAMESPACE), (206, NAMESPACE), (500, NAMESPACE),
                             (200, b"<html>" + TOKEN.encode()), (200, b""),
                             (200, b'{"bad":'), (200, b"NaN")):
            with self.subTest(status=status, body=body):
                self.respond(body, status=status)
                result = self.run_cli("get-namespace", "app", "DEV", "default", "application", "--json")
                self.assert_failure(result, "ERROR")

    def test_error_dto_under_http_200_does_not_succeed(self):
        for body in ({"status": 401, "message": TOKEN}, {"code": "500", "message": TOKEN},
                     {"error": TOKEN, "message": "failure"}):
            with self.subTest(body=body):
                self.respond(body)
                result = self.run_cli("get-namespace", "app", "DEV", "default", "application", "--json")
                self.assert_failure(result, "API error")

    def test_void_update_and_delete_accept_empty_http_200(self):
        for command in ("update-item", "set-item", "delete-item"):
            with self.subTest(command=command):
                self.respond(NAMESPACE)
                self.respond(b"")
                args = [command, "app", "DEV", "default", "application", "timeout"]
                if command != "delete-item":
                    args.append("2")
                result = self.run_cli(*args)
                self.assert_success(result)
                self.assertIn("Deleted" if command == "delete-item" else "Updated", result.stdout)

    def test_create_and_publish_still_require_nonempty_json(self):
        for command in ("create-item", "publish"):
            with self.subTest(command=command):
                self.respond(b"")
                args = [command, "app", "DEV", "default", "application"]
                if command == "create-item":
                    args += ["new", "2"]
                self.assert_failure(self.run_cli(*args), "JSON")

    def test_write_http_and_json_errors_never_print_success(self):
        for command in ("update-item", "create-item", "delete-item", "publish"):
            for status, body in ((401, {"message": TOKEN}), (302, b"redirect"),
                                 (200, {"status": 500, "message": TOKEN}),
                                 (200, {"code": 500, "message": TOKEN}),
                                 (200, b"not json"), (202, ITEM)):
                with self.subTest(command=command, status=status, body=body):
                    if command in ("update-item", "delete-item"):
                        self.respond(NAMESPACE)
                    self.respond(body, status=status)
                    args = [command, "app", "DEV", "default", "application"]
                    if command != "publish":
                        args.append("timeout")
                    if command in ("update-item", "create-item"):
                        args.append("2")
                    result = self.run_cli(*args)
                    self.assert_failure(result, "ERROR")

    def test_malformed_namespace_cannot_be_used_to_create_or_update(self):
        for body in ({}, {"baseInfo": {}, "items": []},
                     dict(NAMESPACE, items=[{"item": ITEM}]), dict(NAMESPACE, items=None)):
            with self.subTest(body=body):
                self.respond(body)
                before = len(self.requests)
                result = self.run_cli("set-item", "app", "DEV", "default", "application", "new", "2")
                self.assert_failure(result, "namespace")
                self.assertEqual(len(self.requests), before + 1)

    def test_missing_credentials_fail_without_http(self):
        del self.env["APOLLO_APIKEY"]
        result = self.run_cli("get-namespaces", "app", "DEV", "default", "--json")
        self.assert_failure(result, "API key")
        self.assertEqual(self.requests, [])

    def test_local_key_file_precedes_environment_key_without_exposure(self):
        folder = self.root / ".zhaopin"
        folder.mkdir(exist_ok=True)
        (folder / "apolloApikey").write_text("local-test-token\n")
        self.respond([])
        result = self.run_cli("get-namespaces", "app", "DEV", "default", "--json")
        self.assert_success(result)
        self.assertEqual(self.requests[0]["authorization"], "local-test-token")
        self.assertNotIn("local-test-token", result.stdout + result.stderr)

    def test_invalid_credentials_fail_before_http(self):
        self.env["APOLLO_APIKEY"] = TOKEN + "\nInjected: bad"
        result = self.run_cli("get-namespaces", "app", "DEV", "default", "--json")
        self.assert_failure(result, "API key")
        self.assertEqual(self.requests, [])

    def test_transport_error_is_safe(self):
        self.server.shutdown()
        self.server.server_close()
        result = self.run_cli("get-namespaces", "app", "DEV", "default", "--json")
        self.assert_failure(result, "request failed")

    def test_flag_like_namespace_name_without_extra_flag_remains_table_mode(self):
        self.respond(NAMESPACE)
        result = self.run_cli("get-namespace", "app", "DEV", "default", "--json")
        self.assert_success(result)
        self.assertIn("Namespace:", result.stdout)
        self.assertEqual(self.requests[0]["path"], "/apps/app/envs/DEV/clusters/default/namespaces/--json")

    def test_invalid_mutation_id_prevents_write(self):
        for item_id in (None, "7", 0, True):
            with self.subTest(item_id=item_id):
                ns = copy.deepcopy(NAMESPACE)
                ns["items"][0]["item"]["id"] = item_id
                self.respond(ns)
                before = len(self.requests)
                result = self.run_cli("update-item", "app", "DEV", "default", "application", "timeout", "2")
                self.assert_failure(result, "id")
                self.assertEqual(len(self.requests), before + 1)

    def test_ambiguous_key_prevents_write(self):
        ns = copy.deepcopy(NAMESPACE)
        ns["items"].append(copy.deepcopy(ns["items"][0]))
        self.respond(ns)
        result = self.run_cli("update-item", "app", "DEV", "default", "application", "timeout", "2")
        self.assert_failure(result, "Ambiguous")
        self.assertEqual(len(self.requests), 1)

    def test_create_http_201_is_accepted_but_malformed_dto_is_not(self):
        self.respond(dict(ITEM, key="new", value="2"), status=201)
        result = self.run_cli("create-item", "app", "DEV", "default", "application", "new", "2")
        self.assert_success(result)
        for body in ({}, dict(ITEM, key="wrong", value="2"), dict(ITEM, key="new", value="wrong")):
            with self.subTest(body=body):
                self.respond(body)
                result = self.run_cli("create-item", "app", "DEV", "default", "application", "new", "2")
                self.assert_failure(result, "Invalid")


class TransportBoundaryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("apollo_helper", SCRIPTS / "apollo.py")
        cls.apollo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.apollo)

    def test_https_context_requires_certificate_and_hostname_verification(self):
        client = self.apollo.ApolloClient("https://apollo.invalid", TOKEN)
        handler = next(handler for handler in client.opener.handlers
                       if isinstance(handler, urllib.request.HTTPSHandler))
        self.assertEqual(handler._context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(handler._context.check_hostname)

    def test_transport_timeout_is_finite_and_failure_diagnostic_hides_token(self):
        client = self.apollo.ApolloClient("https://apollo.invalid", TOKEN)
        with mock.patch.object(client.opener, "open", side_effect=TimeoutError(TOKEN)) as opening:
            with self.assertRaises(self.apollo.ApolloError) as raised:
                client.request("GET", ["apps", "app"])
        self.assertEqual(opening.call_args.kwargs["timeout"], 20)
        self.assertIn("request failed", str(raised.exception))
        self.assertNotIn(TOKEN, str(raised.exception))


if __name__ == "__main__":
    unittest.main()
