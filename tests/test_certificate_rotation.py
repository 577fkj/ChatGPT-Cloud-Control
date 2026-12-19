from datetime import datetime, timezone
import socket
import ssl
import threading
import time

import pytest
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from fastapi.testclient import TestClient

from server.app import create_app
from server.certificates import tls_context_factory
from test_service import service


def download_ca(client):
    response = client.get("/ca.crt", headers={"authorization": ""})
    response.raise_for_status()
    return response.content


def public_key_bytes(key):
    return key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


@pytest.mark.parametrize("confirmation", [{}, {"confirmed": False}, {"confirmed": "true"}, {"confirmed": 1}])
def test_regenerate_requires_explicit_confirmation_and_preserves_certificates(service, confirmation):
    app, client, _ = service
    ca_before = download_ca(client)
    leaf_before = app.state.certificates["cert"].read_bytes()
    metadata_before = {
        key: app.state.certificates[key] for key in ("expires", "caExpires")
    }
    response = client.post("/api/certificates/regenerate", json=confirmation)
    assert response.status_code == 400
    assert download_ca(client) == ca_before
    assert app.state.certificates["cert"].read_bytes() == leaf_before
    assert {key: app.state.certificates[key] for key in metadata_before} == metadata_before


def test_regenerate_changes_ca_and_domain_certificate_and_returns_expirations(service):
    app, client, _ = service
    ca_before_bytes = download_ca(client)
    ca_before = x509.load_pem_x509_certificate(ca_before_bytes)
    leaf_before_bytes = app.state.certificates["cert"].read_bytes()
    leaf_before = x509.load_pem_x509_certificate(leaf_before_bytes)

    response = client.post("/api/certificates/regenerate", json={"confirmed": True})
    response.raise_for_status()
    result = response.json()
    assert set(result) == {"certificate"}
    assert set(result["certificate"]) == {"expires", "caExpires"}
    ca_after_bytes = download_ca(client)
    ca_after = x509.load_pem_x509_certificate(ca_after_bytes)
    leaf_after_bytes = app.state.certificates["cert"].read_bytes()
    chain = x509.load_pem_x509_certificates(leaf_after_bytes)
    leaf_after = chain[0]

    assert ca_after_bytes != ca_before_bytes
    assert ca_after.serial_number != ca_before.serial_number
    assert public_key_bytes(ca_after.public_key()) != public_key_bytes(ca_before.public_key())
    assert app.state.certificates["ca"].read_bytes() == ca_after_bytes
    assert ca_after.issuer == ca_after.subject
    assert ca_after.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is True
    assert leaf_after_bytes != leaf_before_bytes
    assert leaf_after.serial_number != leaf_before.serial_number
    assert public_key_bytes(leaf_after.public_key()) != public_key_bytes(leaf_before.public_key())
    assert leaf_after.issuer == ca_after.subject
    assert leaf_after.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is False
    assert "ab.chatgpt.com" in leaf_after.extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    ).value.get_values_for_type(x509.DNSName)
    assert len(chain) == 2
    assert chain[1].serial_number == ca_after.serial_number
    assert public_key_bytes(chain[1].public_key()) == public_key_bytes(ca_after.public_key())
    assert chain[1].public_bytes(serialization.Encoding.DER) == ca_after.public_bytes(serialization.Encoding.DER)
    leaf_key = serialization.load_pem_private_key(app.state.certificates["key"].read_bytes(), password=None)
    assert public_key_bytes(leaf_key.public_key()) == public_key_bytes(leaf_after.public_key())
    now = datetime.now(timezone.utc)
    assert ca_after.not_valid_before_utc <= now < ca_after.not_valid_after_utc
    assert leaf_after.not_valid_before_utc <= now < leaf_after.not_valid_after_utc
    assert leaf_after.not_valid_after_utc <= ca_after.not_valid_after_utc
    assert datetime.fromisoformat(result["certificate"]["expires"]) == leaf_after.not_valid_after_utc
    assert datetime.fromisoformat(result["certificate"]["caExpires"]) == ca_after.not_valid_after_utc
    assert result["certificate"] == {
        key: app.state.certificates[key] for key in ("expires", "caExpires")
    }
    status = client.get("/api/status")
    status.raise_for_status()
    assert status.json()["certificate"] == result["certificate"]


def test_regenerate_keeps_private_keys_out_of_public_responses(service):
    _, client, _ = service
    response = client.post("/api/certificates/regenerate", json={"confirmed": True})
    response.raise_for_status()
    assert set(response.json()) == {"certificate"}
    assert set(response.json()["certificate"]) == {"expires", "caExpires"}
    assert b"PRIVATE KEY" not in response.content
    assert b"PRIVATE KEY" not in download_ca(client)
    status = client.get("/api/status")
    status.raise_for_status()
    assert b"PRIVATE KEY" not in status.content
    for path in (
        "/ca.key",
        "/certificates/ca.key",
        "/ab.chatgpt.com.key",
        "/certificates/ab.chatgpt.com.key",
    ):
        for authorization in (client.headers["authorization"], ""):
            private_response = client.get(path, headers={"authorization": authorization})
            assert private_response.status_code == 404
            assert b"PRIVATE KEY" not in private_response.content


def test_regenerated_ca_and_domain_certificate_survive_app_recreation(service, tmp_path):
    app, client, _ = service
    ca_before = download_ca(client)
    response = client.post("/api/certificates/regenerate", json={"confirmed": True})
    response.raise_for_status()
    ca_after = download_ca(client)
    leaf_after = app.state.certificates["cert"].read_bytes()
    assert ca_after != ca_before
    ca_serial = x509.load_pem_x509_certificate(ca_after).serial_number
    leaf_serial = x509.load_pem_x509_certificate(leaf_after).serial_number
    metadata = response.json()["certificate"]

    second = create_app(tmp_path)
    with TestClient(second) as restarted:
        assert download_ca(restarted) == ca_after
        assert second.state.certificates["ca"].read_bytes() == ca_after
        assert second.state.certificates["cert"].read_bytes() == leaf_after
        assert x509.load_pem_x509_certificate(download_ca(restarted)).serial_number == ca_serial
        assert x509.load_pem_x509_certificate(second.state.certificates["cert"].read_bytes()).serial_number == leaf_serial
        assert {key: second.state.certificates[key] for key in ("expires", "caExpires")} == metadata
        login = restarted.post(
            "/login", json={"username": "admin", "password": second.state.store.get("admin_password")}
        )
        login.raise_for_status()
        restarted.headers["authorization"] = "Bearer " + login.json()["data"]["accessToken"]
        status = restarted.get("/api/status")
        status.raise_for_status()
        assert status.json()["certificate"] == metadata


def test_regenerate_updates_running_tls_server_without_restart(service):
    app, client, _ = service
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.listen()
        server = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=port, lifespan="off", access_log=False,
            ssl_certfile=str(app.state.certificates["cert"]),
            ssl_keyfile=str(app.state.certificates["key"]),
            ssl_context_factory=tls_context_factory(app),
        ))
        thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert server.started
            old_context = ssl.create_default_context(cadata=download_ca(client).decode())
            active_context = app.state.tls_context

            def connect(context):
                with socket.create_connection(("127.0.0.1", port), timeout=3) as transport:
                    with context.wrap_socket(transport, server_hostname="ab.chatgpt.com") as secured:
                        secured.sendall(b"GET /health HTTP/1.1\r\nHost: ab.chatgpt.com\r\nConnection: close\r\n\r\n")
                        return secured.recv(4096)

            assert b"200 OK" in connect(old_context)
            client.post("/api/certificates/regenerate", json={"confirmed": True}).raise_for_status()
            assert app.state.tls_context is active_context
            assert thread.is_alive()
            new_context = ssl.create_default_context(cadata=download_ca(client).decode())
            assert b"200 OK" in connect(new_context)
            with pytest.raises(ssl.SSLCertVerificationError):
                connect(old_context)
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            assert not thread.is_alive()
