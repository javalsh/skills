import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


SCRIPTS = Path(__file__).resolve().parents[1]


def database(db_id, name):
    return {
        "id": db_id, "dbname": name, "alias_name": "测试库",
        "domainname": "db.test.invalid", "dbtype": "PostgreSQL",
        "dbversion": "PostgreSQL 12.17", "vip": "127.0.0.1",
    }


class DbserveTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        # 临时 HOME 内提供统一配置读取器与最小配置（脚本不再硬编码 URL / 凭据路径）
        zdir = self.root / ".zhaopin"
        zdir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path.home() / ".zhaopin" / "team_config.py", zdir / "team_config.py")
        (zdir / "team-config.json").write_text(json.dumps({
            "urls": {"dbserve": "https://dbserve.test.invalid"},
            "credential_files": {"db_api_key": str(zdir / "api_key"),
                                 "db_api_key_alt": str(zdir / "dbApiKey")},
            "db_zhaopin": {"session_name": "zhaopin"},
        }), encoding="utf-8")
        self.requests = []
        self.responses = {
            "/api/v1/sql/databases": [database(10, "ihr"), database(11, "asset01")],
            "/api/v1/it/sql/databases": [database(90, "ihr")],
            "/api/v1/sql/groups": [dict(database(11, "asset01"), source_dbname="asset01-16")],
            "/api/v1/it/sql/tables": [{
                "table_name": "public.businesslog", "schema": "public", "dbname": "ihr",
                "columns": [], "indexes": [], "row_count": 2, "table_size": "8 KB",
            }],
            "/api/v1/it/sql/table/columns": [{
                "table_name": "public.businesslog", "schema": "public", "columns": [{
                    "column_name": "id", "data_type": "bigint", "column_default": None,
                    "is_nullable": "NO", "char_max_length": None, "numeric_precision": 64,
                    "numeric_scale": 0, "column_comment": "编号", "ordinal_position": 1,
                }],
            }],
        }
        for site in ("sql", "it/sql"):
            self.responses[f"/api/v1/{site}/execute"] = [{
                "columns": ["value"], "rows": [{"value": 1}], "row_count": 1,
                "execution_time": "1ms", "dbname": "ihr", "alias_name": "测试库",
            }]
        self.errors = {}
        self.valid_keys = None
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.respond()

            def do_POST(self):
                self.respond()

            def respond(self):
                url = urlsplit(self.path)
                size = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(size)) if size else None
                owner.requests.append({
                    "method": self.command, "path": url.path,
                    "query": parse_qs(url.query), "payload": payload,
                    "key": self.headers.get("X-API-Key"),
                    "bearer": self.headers.get("Authorization"),
                })
                if url.path in owner.errors:
                    status, body, content_type = owner.errors[url.path]
                elif (owner.valid_keys is not None
                      and self.headers.get("X-API-Key") not in owner.valid_keys):
                    status, body, content_type = (
                        200, {"code": 1, "msg": "API Key 认证失败"}, "application/json",
                    )
                elif url.path in owner.responses:
                    status, body, content_type = (
                        200, {"code": 0, "data": owner.responses[url.path], "msg": "success"},
                        "application/json",
                    )
                else:
                    status, body, content_type = 404, {"code": 1}, "application/json"
                encoded = (body if isinstance(body, str) else json.dumps(body)).encode()
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                if 300 <= status < 400:
                    self.send_header("Location", "/redirect-target")
                self.end_headers()
                self.wfile.write(encoded)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.01))
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.env = {
            "PATH": os.pathsep.join([str(Path(sys.executable).parent), "/usr/bin", "/bin"]),
            "HOME": str(self.root), "NO_PROXY": "*", "PYTHONDONTWRITEBYTECODE": "1",
            "DBSERVE_BASE_URL": f"http://127.0.0.1:{self.server.server_port}",
            "ZHAOPIN_DB_APIKEY": "ak_test_only", "ZHAOPIN_DB_AUTH": "apikey",
            "ZHAOPIN_DB_CACHE_DIR": str(self.root / "cache"),
            "ZHAOPIN_TEAM_CONFIG": str(zdir / "team-config.json"),
        }

    def stop_server(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def cli(self, *args, env=None, script=None):
        return subprocess.run(
            ["/bin/bash", str(script or SCRIPTS / "dbserve.sh"), *args],
            env={**self.env, **(env or {})}, text=True, capture_output=True, timeout=10,
        )

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("ak_test_only", result.stdout + result.stderr)

    def test_list_filters_databases_in_both_sites(self):
        result = self.cli("list", "ihr", "--json")
        self.assert_success(result)
        self.assertEqual([(r["site"], r["dbname"]) for r in json.loads(result.stdout)],
                         [("ops", "ihr"), ("it", "ihr")])
        self.assertTrue(all(r["key"] == "ak_test_only" for r in self.requests))
        self.assertTrue(all(r["bearer"] is None for r in self.requests))

    def test_summary_does_not_dump_database_names(self):
        result = self.cli("list", "--json")
        self.assert_success(result)
        self.assertEqual(json.loads(result.stdout), {
            "ops": {"count": 2, "dbtype": {"PostgreSQL": 2}},
            "it": {"count": 1, "dbtype": {"PostgreSQL": 1}},
        })

    def test_unknown_database_returns_candidates_without_executing(self):
        result = self.cli("query", "select 1", "--db", "asset02")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("asset01", result.stderr)
        self.assertFalse(any(r["method"] == "POST" for r in self.requests))

    def test_ambiguous_database_requires_site(self):
        result = self.cli("query", "select 1", "--db", "ihr")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("--site", result.stderr)
        self.assertFalse(any(r["method"] == "POST" for r in self.requests))

    def test_query_routes_it_database_id_and_renders_json(self):
        result = self.cli("query", "select 1", "--db", "ihr", "--site", "it", "--json")
        self.assert_success(result)
        self.assertEqual(json.loads(result.stdout)[0]["rows"], [{"value": 1}])
        request = self.requests[-1]
        self.assertEqual(request["path"], "/api/v1/it/sql/execute")
        self.assertEqual(request["payload"], {"sql": "select 1", "mode": "single", "db_id": 90})

    def test_tables_and_columns_pass_exact_identifiers(self):
        result = self.cli("tables", "ihr", "--site", "it")
        self.assert_success(result)
        self.assertIn("public.businesslog", result.stdout)
        self.assertEqual(self.requests[-1]["query"], {"db_id": ["90"]})
        result = self.cli("columns", "ihr", "public.businesslog", "--site", "it")
        self.assert_success(result)
        self.assertIn("编号", result.stdout)
        self.assertIn("bigint", result.stdout)
        self.assertEqual(self.requests[-1]["query"], {
            "db_id": ["90"], "table_name": ["public.businesslog"],
        })

    def test_groups_discovery_and_query(self):
        result = self.cli("groups", "asset")
        self.assert_success(result)
        self.assertIn("asset01-16", result.stdout)
        result = self.cli("query", "select 1", "--group", "asset01-16")
        self.assert_success(result)
        self.assertEqual(self.requests[-1]["payload"], {
            "sql": "select 1", "mode": "group", "group": "asset01-16", "db_ids": [11],
        })

    def test_group_query_rejects_it_site_before_request(self):
        result = self.cli("query", "select 1", "--group", "asset01-16", "--site", "it")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.requests, [])

    def test_disallowed_sql_never_reaches_server(self):
        for sql in ("", "delete from t", "select 1; select 2", "select * into t from source",
                    "with x as (delete from t returning *) select * from x",
                    "select 1 /*! INTO OUTFILE '/tmp/test-only' */"):
            with self.subTest(sql=sql):
                result = self.cli("query", sql, "--db", "ihr", "--site", "it")
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(self.requests, [])

    def test_string_literal_content_is_not_treated_as_sql_syntax(self):
        for sql in ("select 1 from public.dict where name = 'INTO'",
                    "select 1 from public.dict where note = 'delete from t'",
                    "select 1 from public.dict where note = 'a;b'"):
            with self.subTest(sql=sql):
                self.requests.clear()
                result = self.cli("query", sql, "--db", "ihr", "--site", "it")
                self.assert_success(result)
                self.assertEqual([r["payload"]["sql"] for r in self.requests
                                  if r["method"] == "POST"], [sql])

    def test_sso_login_failure_surfaces_login_diagnostics(self):
        stub = self.root / "ensure-login.sh"
        stub.write_text('#!/bin/bash\necho "stuck at https://zpsso.zhaopin.com/login" >&2\nexit 1\n')
        stub.chmod(0o755)
        browser = self.root / "bin" / "agent-browser"
        browser.parent.mkdir(exist_ok=True)
        browser.write_text('#!/bin/bash\ncase "$1" in open) exit 0 ;; eval) cat >/dev/null; printf \'""\' ;; esac\n')
        browser.chmod(0o755)
        result = self.cli("list", "ihr", "--site", "it", env={
            "PATH": str(browser.parent) + os.pathsep + self.env["PATH"],
            "ZHAOPIN_DB_APIKEY": "", "ZHAOPIN_DB_AUTH": "sso",
            "ZPSSO_ENSURE_LOGIN": str(stub),
        })
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("zpsso.zhaopin.com/login", result.stderr)

    def test_metadata_cache_prevents_duplicate_requests(self):
        for _ in range(2):
            self.assert_success(self.cli("list", "ihr", "--site", "it"))
        self.assertEqual(len(self.requests), 1)
        self.assert_success(self.cli("list", "ihr", "--site", "it",
                                     env={"ZHAOPIN_DB_CACHE_TTL": "0"}))
        self.assertEqual(len(self.requests), 2)

    def test_metadata_cache_isolated_by_key(self):
        self.assert_success(self.cli("list", "ihr", "--site", "it"))
        self.responses["/api/v1/it/sql/databases"] = [database(91, "restricted")]
        result = self.cli("list", "ihr", "--site", "it", env={"ZHAOPIN_DB_APIKEY": "ak_other"})
        self.assert_success(result)
        self.assertIn("未命中", result.stdout)
        self.assertEqual(len(self.requests), 2)
        self.assertTrue(all("ak_test_only" not in p.read_text() for p in (self.root / "cache").iterdir()))

    def write_key(self, name, value):
        directory = self.root / ".zhaopin"
        directory.mkdir(exist_ok=True)
        (directory / name).write_text(value + "\n")

    def only_file_keys(self, **extra):
        return {"ZHAOPIN_DB_APIKEY": "", "ZHAOPIN_DB_AUTH": "auto",
                "ZHAOPIN_DB_CACHE_TTL": "0", **extra}

    def assert_keys_used(self, result, expected):
        self.assert_success(result)
        self.assertEqual([r["key"] for r in self.requests if r["key"]], expected)
        for key in expected:
            self.assertNotIn(key, result.stdout + result.stderr)

    def test_api_key_file_and_env_precedence(self):
        self.write_key("dbApiKey", "ak_file_only")
        result = self.cli("list", "ihr", "--site", "it", env=self.only_file_keys())
        self.assert_keys_used(result, ["ak_file_only"])
        self.assert_success(self.cli("list", "ihr", "--site", "it"))
        self.assertEqual(self.requests[-1]["key"], "ak_test_only")

    def test_standard_key_file_is_preferred_over_dbserve_file(self):
        self.write_key("api_key", "ak_standard")
        self.write_key("dbApiKey", "ak_legacy")
        self.assert_keys_used(self.cli("list", "ihr", "--site", "it", env=self.only_file_keys()),
                              ["ak_standard"])

    def test_standard_key_rejection_falls_back_to_dbserve_file(self):
        self.write_key("api_key", "ak_standard")
        self.write_key("dbApiKey", "ak_legacy")
        self.valid_keys = {"ak_legacy"}
        self.assert_keys_used(self.cli("list", "ihr", "--site", "it", env=self.only_file_keys()),
                              ["ak_standard", "ak_legacy"])

    def test_fallback_credential_is_reused_for_following_requests(self):
        self.write_key("api_key", "ak_standard")
        self.write_key("dbApiKey", "ak_legacy")
        self.valid_keys = {"ak_legacy"}
        result = self.cli("query", "select 1", "--db", "ihr", "--site", "it",
                          "--json", env=self.only_file_keys())
        self.assert_keys_used(result, ["ak_standard", "ak_legacy", "ak_legacy"])

    def test_no_fallback_attempt_on_permission_or_rate_limit(self):
        self.write_key("api_key", "ak_standard")
        self.write_key("dbApiKey", "ak_legacy")
        self.valid_keys = {"ak_standard", "ak_legacy"}
        for status, code in ((403, 3), (429, 4)):
            with self.subTest(status=status):
                self.requests.clear()
                self.errors["/api/v1/it/sql/databases"] = (status, {"code": 1}, "application/json")
                result = self.cli("list", "ihr", "--site", "it", env=self.only_file_keys())
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual([r["key"] for r in self.requests], ["ak_standard"])

    def test_env_key_skips_files_and_reports_when_rejected(self):
        self.write_key("api_key", "ak_standard")
        self.write_key("dbApiKey", "ak_legacy")
        self.valid_keys = {"ak_standard", "ak_legacy"}
        result = self.cli("list", "ihr", "--site", "it",
                          env=self.only_file_keys(ZHAOPIN_DB_APIKEY="ak_bad"))
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual([r["key"] for r in self.requests], ["ak_bad"])
        self.assertNotIn("ak_bad", result.stdout + result.stderr)

    def test_both_credentials_rejected_reports_auth_failure(self):
        self.write_key("api_key", "ak_standard")
        self.write_key("dbApiKey", "ak_legacy")
        self.valid_keys = set()
        result = self.cli("list", "ihr", "--site", "it", env=self.only_file_keys())
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual([r["key"] for r in self.requests], ["ak_standard", "ak_legacy"])

    def test_auth_error_does_not_print_credentials_or_retry(self):
        self.errors["/api/v1/it/sql/databases"] = (401, {"code": 1}, "application/json")
        result = self.cli("list", "ihr", "--site", "it")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("ak_test_only", result.stdout + result.stderr)
        self.assertEqual(len(self.requests), 1)

    def test_permission_and_rate_limit_exit_codes(self):
        for status, code in ((403, 3), (429, 4)):
            with self.subTest(status=status):
                self.errors["/api/v1/it/sql/databases"] = (status, {"code": 1}, "application/json")
                result = self.cli("list", "ihr", "--site", "it")
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(len(self.requests), 2)

    def test_html_redirect_and_business_errors_are_not_auth_failures(self):
        for status, body, content_type in (
            (200, "<!doctype html><title>App</title>", "text/html"),
            (302, "moved", "text/html"),
            (200, {"code": 1, "msg": "query failed"}, "application/json"),
            (200, "not-json", "application/json"),
        ):
            with self.subTest(status=status, body=body):
                self.errors["/api/v1/it/sql/databases"] = (status, body, content_type)
                result = self.cli("list", "ihr", "--site", "it")
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(len(self.requests), 4)

    def test_partial_site_failure_summary_is_valid_json(self):
        self.errors["/api/v1/it/sql/databases"] = (403, {"code": 1}, "application/json")
        result = self.cli("list", "--json")
        self.assert_success(result)
        data = json.loads(result.stdout)
        self.assertEqual(data["ops"]["count"], 2)
        self.assertIn("403", data["it"]["error"])

    def test_unavailable_site_cannot_silently_choose_other_site(self):
        self.errors["/api/v1/it/sql/databases"] = (403, {"code": 1}, "application/json")
        result = self.cli("query", "select 1", "--db", "ihr")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("--site", result.stderr)
        self.assertFalse(any(r["method"] == "POST" for r in self.requests))

    def test_help_never_requires_credentials(self):
        for command in ((), ("list",), ("tables",), ("columns",), ("groups",), ("query",)):
            with self.subTest(command=command):
                result = self.cli(*command, "--help", env={"ZHAOPIN_DB_APIKEY": ""})
                self.assert_success(result)
                self.assertIn("usage:", result.stdout)
        self.assertEqual(self.requests, [])

    def test_sso_uses_sibling_skill_after_navigating_target(self):
        for runtime in (".cursor", ".qoder"):
            with self.subTest(runtime=runtime):
                scripts = self.root / runtime / "skills" / "db-zhaopin" / "scripts"
                shutil.copytree(SCRIPTS, scripts)
                login = scripts.parents[1] / "zpsso-login" / "scripts" / "ensure-login.sh"
                login.parent.mkdir(parents=True)
                login.write_text('#!/bin/bash\nprintf "%s" "$1" > "$HOME/login-url"\ntouch "$HOME/logged-in"\n')
                login.chmod(0o755)
                binaries = self.root / "bin"
                binaries.mkdir(exist_ok=True)
                browser = binaries / "agent-browser"
                browser.write_text('''#!/bin/bash
case "$1" in
  open) touch "$HOME/navigated" ;;
  eval)
    cat > "$HOME/browser-script"
    if [[ ! -f "$HOME/navigated" ]]; then
      printf '"wrong-origin-token"'
    elif [[ -f "$HOME/logged-in" ]]; then
      printf '"sso-test-token"'
    else
      printf '""'
    fi ;;
esac
''')
                browser.chmod(0o755)
                result = self.cli("list", "ihr", "--site", "it", script=scripts / "dbserve.sh", env={
                    "PATH": str(binaries) + os.pathsep + self.env["PATH"],
                    "ZHAOPIN_DB_AUTH": "sso", "ZHAOPIN_DB_CACHE_TTL": "0",
                })
                self.assert_success(result)
                self.assertEqual(self.requests[-1]["bearer"], "Bearer sso-test-token")
                self.assertIsNone(self.requests[-1]["key"])
                self.assertEqual((self.root / "login-url").read_text(), self.env["DBSERVE_BASE_URL"] + "/")
                self.assertNotIn("sso-test-token", result.stdout + result.stderr)
                (self.root / "logged-in").unlink()
                (self.root / "navigated").unlink()


if __name__ == "__main__":
    unittest.main()
