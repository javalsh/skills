#!/usr/bin/env python3
"""Apollo Portal positional CLI, using only Python 3.9 standard-library APIs."""

import datetime
import http.client
import json
import os
from pathlib import Path
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request


sys.path.insert(0, str(Path.home() / ".zhaopin"))
from team_config import cfg

REQUEST_TIMEOUT = 20
USAGE = """Usage: apollo.sh COMMAND APP ENV CLUSTER [arguments]
  get-namespaces APP ENV CLUSTER [--json]
  get-namespace  APP ENV CLUSTER NS [--json]
  get-item       APP ENV CLUSTER NS KEY
  get-release    APP ENV CLUSTER NS
  create-item    APP ENV CLUSTER NS KEY VALUE [COMMENT]
  update-item    APP ENV CLUSTER NS KEY VALUE [COMMENT]
  set-item       APP ENV CLUSTER NS KEY VALUE [COMMENT]
  delete-item    APP ENV CLUSTER NS KEY
  publish        APP ENV CLUSTER NS [TITLE] [COMMENT]"""


class ApolloError(Exception):
    """A safe diagnostic that never includes credentials or raw HTTP bodies."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Reject redirects rather than forwarding the authorization header."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def base_url_from_environment():
    value = os.environ.get("APOLLO_BASE_URL") or cfg("urls.apollo_portal")
    try:
        parts = urllib.parse.urlsplit(value)
        valid = (parts.scheme in ("http", "https") and parts.hostname
                 and parts.username is None and parts.password is None
                 and not parts.query and not parts.fragment
                 and "?" not in value and "#" not in value
                 and not any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value)
                 and "\\" not in value)
        parts.port  # Validate the port without exposing the supplied URL on failure.
    except ValueError:
        valid = False
    if not valid:
        raise ApolloError("Invalid APOLLO_BASE_URL; use an http/https URL without credentials, query or fragment")
    return value.rstrip("/")


def read_api_key():
    path = Path(cfg("credential_files.apollo_apikey")).expanduser()
    try:
        key = path.read_text(encoding="utf-8").strip() if path.is_file() else os.environ.get("APOLLO_APIKEY", "").strip()
    except (OSError, UnicodeError):
        raise ApolloError("Cannot read Apollo API key file; configure it locally") from None
    if not key:
        raise ApolloError("Apollo API key missing; configure the credential file (credential_files.apollo_apikey) or APOLLO_APIKEY locally; never paste it in chat")
    if any(ord(char) < 33 or ord(char) > 126 for char in key):
        raise ApolloError("Invalid Apollo API key; use a single line without whitespace")
    return key


def reject_json_constant(value):
    raise ValueError("Non-standard JSON constant")


def decode_json(raw, context):
    try:
        return json.loads(raw, parse_constant=reject_json_constant)
    except (ValueError, UnicodeError, TypeError):
        raise ApolloError("Invalid JSON in " + context) from None


def check_api_error(data):
    if not isinstance(data, dict):
        return
    for field in ("status", "code"):
        if field in data:
            try:
                code = int(data[field])
            except (TypeError, ValueError, OverflowError):
                raise ApolloError("Apollo API error: invalid " + field) from None
            if code not in (0, 200, 201):
                raise ApolloError("Apollo API error: " + field + "=" + str(code))
    if data.get("error") or data.get("success") is False:
        raise ApolloError("Apollo API error response")


class ApolloClient:
    """Own transport, path encoding, and error interpretation, not item semantics."""

    def __init__(self, base_url, api_key):
        self.base_url = base_url
        self.api_key = api_key
        self.opener = urllib.request.build_opener(
            NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    def request(self, method, segments, body=None, query=None, allowed_statuses=(200,), allow_empty=False):
        path = "/".join(urllib.parse.quote(str(segment), safe="") for segment in segments)
        url = self.base_url + "/" + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        data = None if body is None else json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        request = urllib.request.Request(url, data=data, method=method, headers={
            "authorization": self.api_key, "Content-Type": "application/json",
            "Accept": "application/json",
        })
        try:
            with self.opener.open(request, timeout=REQUEST_TIMEOUT) as response:
                if response.getcode() not in allowed_statuses:
                    raise ApolloError("Unexpected HTTP " + str(response.getcode()))
                raw = response.read()
                result = None if allow_empty and raw == b"" else decode_json(raw.decode("utf-8"), "Apollo response")
        except urllib.error.HTTPError as error:
            error.close()
            raise ApolloError("Apollo returned HTTP " + str(error.code)) from None
        except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError, UnicodeError):
            raise ApolloError("Apollo request failed (network, timeout or TLS); check connectivity and certificate trust") from None
        check_api_error(result)
        return result


class NamespaceSnapshot:
    """Preserve the raw draft DTO while enforcing safe item lookup and mutation."""

    def __init__(self, raw):
        if (not isinstance(raw, dict) or not isinstance(raw.get("baseInfo"), dict)
                or not isinstance(raw["baseInfo"].get("namespaceName"), str)
                or not isinstance(raw.get("format"), str) or not isinstance(raw.get("items"), list)):
            raise ApolloError("Invalid namespace response")
        for wrapper in raw["items"]:
            if (not isinstance(wrapper, dict) or not isinstance(wrapper.get("item"), dict)
                    or type(wrapper.get("isDeleted")) is not bool
                    or type(wrapper.get("isModified")) is not bool):
                raise ApolloError("Invalid namespace item wrapper")
            item = wrapper["item"]
            if not isinstance(item.get("key"), str) or not isinstance(item.get("value"), str):
                raise ApolloError("Invalid namespace item key/value")
        self.raw = raw

    def find_item(self, key, required=True, writable=False):
        matches = [wrapper for wrapper in self.raw["items"] if wrapper["item"]["key"] == key]
        if len(matches) > 1:
            raise ApolloError("Ambiguous namespace item key")
        if not matches:
            if required:
                raise ApolloError("Key not found")
            return None
        wrapper = matches[0]
        if writable and (wrapper["isDeleted"] or wrapper["item"].get("isDeleted") is True):
            raise ApolloError("Item is already deleted; no write performed")
        return wrapper["item"]

    def update_body(self, key, value, comment):
        item = dict(self.find_item(key, writable=True))
        require_id(item, "namespace item")
        item["value"] = value
        if comment is not None:
            item["comment"] = comment
        return item

    def print_table(self):
        raw = self.raw
        print("Namespace: {}  format={}  modified={}".format(
            raw["baseInfo"]["namespaceName"], raw["format"], raw.get("itemModifiedCnt", 0)))
        if raw["format"] != "properties":
            for wrapper in raw["items"]:
                if wrapper["item"]["key"] == "content":
                    print(wrapper["item"]["value"])
            return
        if not raw["items"]:
            print("(no items)")
            return
        print("Key\tValue\tStatus\tComment")
        for wrapper in raw["items"]:
            item = wrapper["item"]
            status = "DELETED" if wrapper["isDeleted"] else "MODIFIED" if wrapper["isModified"] else "released"
            value = item["value"].replace("\n", "\\n").replace("\r", "\\r")
            value = value if len(value) <= 60 else value[:57] + "..."
            print("{}\t{}\t{}\t{}".format(item["key"], value, status, item.get("comment", "")))


def require_id(item, context):
    if not isinstance(item, dict) or type(item.get("id")) is not int or item["id"] <= 0:
        raise ApolloError("Invalid " + context + " id")


def active_release(raw):
    if not isinstance(raw, list):
        raise ApolloError("Invalid active release array")
    if not raw:
        return None
    release = raw[0]
    require_id(release, "release")
    if release.get("isAbandoned") is not False or not isinstance(release.get("configurations"), str):
        raise ApolloError("Invalid active release DTO")
    if not isinstance(decode_json(release["configurations"], "release configurations"), dict):
        raise ApolloError("Invalid release configurations object")
    return release


def parse_arguments(argv):
    counts = {"get-namespaces": (3, 4), "get-namespace": (4, 5), "get-item": (5, 5),
              "get-release": (4, 4), "create-item": (6, 7), "update-item": (6, 7),
              "set-item": (6, 7), "delete-item": (5, 5), "publish": (4, 6)}
    if not argv or argv[0] not in counts:
        raise ApolloError(USAGE)
    command, args = argv[0], argv[1:]
    minimum, maximum = counts[command]
    if not minimum <= len(args) <= maximum:
        raise ApolloError(USAGE)
    if command in ("get-namespaces", "get-namespace") and len(args) > minimum and args[-1] != "--json":
        raise ApolloError(USAGE)
    required = minimum if command.startswith("get-") or command == "delete-item" else 5 if command != "publish" else 4
    if any(not value.strip() for value in args[:required]):
        raise ApolloError(USAGE)
    return command, args


def print_json(data):
    print(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False))


def create_item(client, path, key, value, comment, upsert=False):
    body = {"tableViewOperType": "create", "type": "0", "key": key,
            "value": value, "comment": comment if comment is not None else ""}
    result = client.request("POST", path + ["item"], body, allowed_statuses=(200, 201))
    require_id(result, "created item")
    if result.get("key") != key or result.get("value") != value:
        raise ApolloError("Invalid created item response")
    label = "Created new item" if upsert else "Created item"
    print("{}: id={} key={} value={}".format(label, result["id"], key, value))


def write_item(client, path, command, args):
    key, value = args[4:6]
    comment = args[6] if len(args) == 7 else None
    if command == "create-item":
        create_item(client, path, key, value, comment)
        return
    snapshot = NamespaceSnapshot(client.request("GET", path))
    if command == "set-item" and snapshot.find_item(key, required=False, writable=True) is None:
        create_item(client, path, key, value, comment, upsert=True)
        return
    body = snapshot.update_body(key, value, comment)
    client.request("PUT", path + ["item"], body, allow_empty=True)
    label = "Updated existing item" if command == "set-item" else "Updated item"
    print("{}: key={} value={}".format(label, key, value))


def execute(client, command, args):
    app, env, cluster = args[:3]
    path = ["apps", app, "envs", env, "clusters", cluster, "namespaces"]
    if command == "get-namespaces":
        raw = client.request("GET", path)
        if not isinstance(raw, list):
            raise ApolloError("Invalid namespace list response")
        snapshots = [NamespaceSnapshot(namespace) for namespace in raw]
        if len(args) == 4:
            print_json(raw)
        else:
            for snapshot in snapshots:
                ns = snapshot.raw
                print("  {}  [{}]  {} items  (modified: {})".format(
                    ns["baseInfo"]["namespaceName"], ns["format"], len(ns["items"]), ns.get("itemModifiedCnt", 0)))
        return
    path.append(args[3])
    if command in ("get-namespace", "get-item"):
        snapshot = NamespaceSnapshot(client.request("GET", path))
        if command == "get-item":
            print_json(snapshot.find_item(args[4]))
        elif len(args) == 5:
            print_json(snapshot.raw)
        else:
            snapshot.print_table()
    elif command == "get-release":
        print_json(active_release(client.request("GET", path + ["releases", "active"],
                                                query={"page": 0, "size": 1})))
    elif command in ("create-item", "update-item", "set-item"):
        write_item(client, path, command, args)
    elif command == "delete-item":
        snapshot = NamespaceSnapshot(client.request("GET", path))
        item = snapshot.find_item(args[4], writable=True)
        require_id(item, "namespace item")
        client.request("DELETE", path + ["items", item["id"]], allow_empty=True)
        print("Deleted item: key={} (id={})".format(args[4], item["id"]))
    elif command == "publish":
        publish(client, path, args)


def publish(client, path, args):
    title = args[4] if len(args) >= 5 and args[4] else datetime.datetime.now().strftime("%Y%m%d%H%M%S") + "-release"
    comment = args[5] if len(args) == 6 else ""
    result = client.request("POST", path + ["releases"], {
        "releaseTitle": title, "releaseComment": comment, "isEmergencyPublish": False,
    })
    require_id(result, "published release")
    if not isinstance(result.get("name"), str) or not isinstance(result.get("clusterName"), str):
        raise ApolloError("Invalid published release response")
    print("Published: release={} id={} env={}".format(result["name"], result["id"], result["clusterName"]))


def main(argv=None):
    try:
        command, args = parse_arguments(sys.argv[1:] if argv is None else argv)
        client = ApolloClient(base_url_from_environment(), read_api_key())
        execute(client, command, args)
        return 0
    except ApolloError as error:
        print("ERROR: " + str(error), file=sys.stderr)
        return 1
    except (OSError, UnicodeError, ValueError):
        print("ERROR: Apollo operation failed; inspect state before retrying writes", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
