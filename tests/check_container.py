"""Run HTTP, TLS and persistence checks against a disposable Docker container."""
import argparse
import http.client
import json
import re
import socket
import ssl
import subprocess
import time
import urllib.error
import urllib.request
import uuid


def docker(*arguments):
    return subprocess.run(["docker", *arguments], check=True, capture_output=True, text=True).stdout.strip()


def address(name, port):
    return "http://" + docker("port", name, f"{port}/tcp").splitlines()[0]


def request(base, path, data=None, token=None, method=None):
    headers = {"authorization": "Bearer " + token} if token else {}
    if data is not None:
        headers["content-type"] = "application/json"
        data = json.dumps(data).encode()
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=10) as response:
        return response.read()


def wait_ready(base):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        try:
            request(base, "/health")
            return
        except (urllib.error.URLError, OSError):
            time.sleep(0.3)
    raise AssertionError("Container did not become ready")


def stored_password(name):
    return docker("exec", name, "python", "-c",
        "import json,sqlite3; print(json.loads(sqlite3.connect('/data/state.sqlite3').execute(\"SELECT value FROM settings WHERE key='admin_password'\").fetchone()[0]))")


def login(base, name, password=None):
    password = password or stored_password(name)
    return json.loads(request(base, "/login", {"username": "admin", "password": password}))["data"]["accessToken"]


def check_direct_https(name):
    networks = json.loads(docker("inspect", "--format", "{{json .NetworkSettings.Networks}}", name))
    container_ip = next(network["IPAddress"] for network in networks.values() if network["IPAddress"])
    docker("exec", name, "python", "-c", r"""
import http.client
import socket
import ssl
import sys

context = ssl.create_default_context(cafile='/data/certificates/ca.crt')
with socket.create_connection((sys.argv[1], 443), timeout=10) as connection:
    with context.wrap_socket(connection, server_hostname='ab.chatgpt.com') as tls:
        tls.sendall(b'GET /health HTTP/1.1\r\nHost: ab.chatgpt.com\r\nConnection: close\r\n\r\n')
        response = http.client.HTTPResponse(tls)
        response.begin()
        assert response.status == 200
        response.read()
""", container_ip)


def run(image):
    name = "ab-check-" + uuid.uuid4().hex[:12]
    volume = name + "-data"
    docker("volume", "create", volume)

    def start(explicit_low_ports=False):
        sysctls = ["--sysctl", "net.ipv4.ip_unprivileged_port_start=443"] if explicit_low_ports else []
        docker("run", "--detach", "--name", name, "--read-only", "--tmpfs", "/tmp",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
               "--publish", "127.0.0.1::8080", "--publish", "127.0.0.1::443", *sysctls,
               "--volume", volume + ":/data", image)
        base = address(name, 8080)
        wait_ready(base)
        return base

    try:
        base = start()
        assert docker("exec", name, "id", "-u") == "10001"
        page = request(base, "/").decode()
        assert "<html" in page.lower()
        script = re.search(r'src="([^"]+\.js)"', page)
        assert script and request(base, script.group(1))
        try:
            request(base, "/api/status")
        except urllib.error.HTTPError as error:
            assert error.code == 401
        else:
            raise AssertionError("Admin endpoint allowed an unauthenticated request")

        ca = request(base, "/ca.crt")
        context = ssl.create_default_context(cadata=ca.decode())
        host, port = docker("port", name, "443/tcp").splitlines()[0].rsplit(":", 1)
        with socket.create_connection((host, int(port)), timeout=10) as connection:
            with context.wrap_socket(connection, server_hostname="ab.chatgpt.com") as tls:
                tls.sendall(b"GET /health HTTP/1.1\r\nHost: ab.chatgpt.com\r\nConnection: close\r\n\r\n")
                response = http.client.HTTPResponse(tls)
                response.begin()
                assert response.status == 200
                response.read()
        check_direct_https(name)

        token = login(base, name)
        request(base, "/api/settings", {"fetchMissingVersionFromUpstream": False}, token, method="PUT")
        try:
            request(base, "/api/certificates/regenerate", {}, token)
        except urllib.error.HTTPError as error:
            assert error.code == 400
        else:
            raise AssertionError("CA regeneration allowed without confirmation")
        assert request(base, "/ca.crt") == ca
        request(base, "/api/certificates/regenerate", {"confirmed": True}, token)
        ca = request(base, "/ca.crt")
        check_direct_https(name)
        try:
            with socket.create_connection((host, int(port)), timeout=10) as connection:
                with context.wrap_socket(connection, server_hostname="ab.chatgpt.com"):
                    raise AssertionError("Old CA verified the regenerated certificate")
        except ssl.SSLCertVerificationError:
            pass
        defaults = json.loads(request(base, "/api/config", token=token))
        assert len(defaults["feature_gates"]) > 1000
        assert defaults["layer_configs"]["3902942138"]["value"]["memories"] is True
        assert json.loads(request(base, "/api/requests", token=token)) == []
        configuration = {"feature_gates": {"101": {"name": "101", "value": False, "rule_id": "default"}},
                         "dynamic_configs": {}, "layer_configs": {}, "has_updates": True, "time": 12345}
        capture = {"log": {"entries": [{"request": {
            "url": "https://ab.chatgpt.com/v1/initialize?k=test", "headers": [],
            "postData": {"text": json.dumps({"user": {"appVersion": "26.9"}})}},
            "response": {"status": 200, "content": {"text": json.dumps(configuration)}}}]}}
        request(base, "/api/har", capture, token)
        current = json.loads(request(base, "/api/version-configs", token=token))
        initial_profile_count = len(current["items"])
        current_id = current["currentProfileId"]
        current_json = json.loads(request(base, f"/api/config/json?profileId={current_id}", token=token))
        request(base, "/api/config/json", {"profileId": current_id, "revision": current_json["revision"],
                                         "document": configuration}, token, method="PUT")
        request(base, "/api/version-configs", {"name": "Container previous version", "version": "26.9",
                                              "config": configuration}, token)
        selected = json.loads(json.dumps(configuration))
        selected["feature_gates"]["101"]["value"] = True
        profile = json.loads(request(base, "/api/version-configs", {
            "name": "Container version", "version": "26.10", "config": selected}, token))
        backup = json.loads(request(base, f"/api/version-configs/export?profileId={profile['id']}", token=token))
        assert backup["schemaVersion"] == 1 and backup["kind"] == "version-configs"
        assert len(backup["profiles"]) == 1
        assert backup["profiles"][0]["config"] == selected
        assert len(json.loads(request(base, "/api/version-configs/export", token=token))["profiles"]) == initial_profile_count + 2
        backup["profiles"][0].update(name="Imported container version", version="26.30")
        imported = json.loads(request(base, "/api/version-configs/import", {"document": backup, "mode": "add"}, token))
        assert imported["imported"] == 1
        imported_id = imported["items"][0]["id"]
        replaced = json.loads(request(base, "/api/version-configs/import", {"document": backup, "mode": "replace"}, token))
        assert replaced["items"][0]["id"] == imported_id
        assert replaced["items"][0]["revision"] == 2
        request(base, f"/api/version-configs/{imported_id}", {"revision": 2}, token, method="DELETE")
        for index in range(12):
            for version in ("26.9", "26.10"):
                result = json.loads(request(base, "/v1/initialize", {"user": {"appVersion": version, "custom": {"index": index}}}))
                assert result["feature_gates"]["101"]["value"] is (version == "26.10")
        records = json.loads(request(base, "/api/requests", token=token))
        assert len(records) == 20
        assert records[0]["clientVersion"] == "26.10"
        assert records[-1]["clientVersion"] == "26.9"
        detail = json.loads(request(base, f"/api/requests/{records[0]['id']}", token=token))
        assert detail["decoded"]["user"]["custom"]["index"] == 11
        assert detail["response"]["feature_gates"]["101"]["value"] is True
        archive = json.loads(request(base, "/api/requests/export-har?version=26.10", token=token))
        assert len(archive["log"]["entries"]) == 10
        assert json.loads(archive["log"]["entries"][0]["response"]["content"]["text"])["feature_gates"]["101"]["value"] is True
        nearest = json.loads(request(base, "/v1/initialize", {"user": {"appVersion": "26.11"}}))
        assert nearest["feature_gates"]["101"]["value"] is True
        request(base, "/api/request-retention", {"perVersion": 3}, token, method="PUT")
        groups = json.loads(request(base, "/api/request-versions", token=token))["items"]
        assert [(row["version"], row["count"]) for row in groups] == [("26.11", 1), ("26.10", 3), ("26.9", 3)]
        old_password = stored_password(name)
        new_password = "container-persistent-password"
        request(base, "/api/password", {"currentPassword": old_password, "newPassword": new_password}, token)
        for path, data, auth in [("/api/status", None, token), ("/login", {"username": "admin", "password": old_password}, None)]:
            try:
                request(base, path, data, auth)
            except urllib.error.HTTPError as error:
                assert error.code == 401
            else:
                raise AssertionError("Old password or session remained valid")
        token = login(base, name, new_password)

        docker("rm", "--force", name)
        base = start(explicit_low_ports=True)
        check_direct_https(name)
        assert request(base, "/ca.crt") == ca
        token = login(base, name)
        assert stored_password(name) == new_password
        assert len(json.loads(request(base, "/api/requests", token=token))) == 7
        assert len(json.loads(request(base, "/api/requests?version=26.10", token=token))) == 3
        assert json.loads(request(base, "/api/request-retention", token=token))["perVersion"] == 3
        assert json.loads(request(base, f"/api/version-configs/{profile['id']}", token=token))["config"] == selected
        assert json.loads(request(base, f"/api/requests/{detail['id']}", token=token))["response"] == detail["response"]
        assert json.loads(request(base, "/api/config", token=token))["feature_gates"]["101"]["value"] is False
        docker("exec", name, "python", "-c", "from pathlib import Path; assert not Path('/app/admin/node_modules').exists(); assert not list(Path('/app').rglob('*.har')); assert not list(Path('/app').rglob('*.key'))")
        print("Container checks passed: UI, immediate password change, authentication, HTTPS, defaults, HAR import, version routing, per-version retention and volume persistence")
    finally:
        subprocess.run(["docker", "rm", "--force", name], capture_output=True)
        docker("volume", "rm", volume)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", required=True)
    run(parser.parse_args().image)
