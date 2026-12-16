from pathlib import Path
import subprocess
import sys

import pytest


def _register(client, email: str, full_name: str, firm_name: str | None = None, password: str = "StrongPass123!"):
    payload = {"email": email, "password": password, "full_name": full_name}
    if firm_name:
        payload["firm_name"] = firm_name
    resp = client.post("/api/auth/register", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_health_endpoint(client, monkeypatch):
    from app.extraction import ocr_engine

    def fail_if_initialized():
        pytest.fail("Health endpoint must not initialize OCR")

    monkeypatch.setattr(ocr_engine, "get_ocr_engine", fail_if_initialized)
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["database"] == "connected"


def test_ready_endpoint(client, monkeypatch):
    from app.extraction import ocr_engine

    def fail_if_initialized():
        pytest.fail("Readiness endpoint must not initialize OCR")

    monkeypatch.setattr(ocr_engine, "get_ocr_engine", fail_if_initialized)
    resp = client.get("/ready")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ready"


def test_importing_app_does_not_load_heavy_ocr_or_ml_runtimes():
    backend_dir = Path(__file__).resolve().parents[1]
    script = """
import sys
import app.main
from app.extraction import ocr_engine
assert ocr_engine._ocr_engine is None
for module in ("rapidocr_onnxruntime", "onnxruntime", "torch", "sentence_transformers", "transformers"):
    assert module not in sys.modules, module
"""
    subprocess.run(
        [sys.executable, "-c", script],
        cwd=backend_dir,
        check=True,
        capture_output=True,
        text=True,
    )


def test_demo_initialization_is_idempotent_and_tenant_scoped(client):
    first = client.post("/api/auth/demo/initialize")
    assert first.status_code == 200
    second = client.post("/api/auth/demo/initialize")
    assert second.status_code == 200

    owner = client.post(
        "/api/auth/login",
        json={"email": "owner.a@practicedesk.example", "password": "DemoPass123!"},
    )
    assert owner.status_code == 200
    owner_data = owner.json()
    firm_id = owner_data["firms"][0]["id"]
    clients = client.get(
        f"/api/firms/{firm_id}/clients",
        headers=_auth_header(owner_data["access_token"]),
    )
    assert clients.status_code == 200
    names = {item["name"] for item in clients.json()}
    assert {"Juniper Transit", "Meridian Venue Works", "Cedar Fulfilment"} <= names


def test_signup_does_not_leak_other_firms(client):
    firm_a = _register(client, "owner_a@example.com", "Owner A", "Alpha Accounting LLP")
    firm_b = _register(client, "owner_b@example.com", "Owner B", "Beta Tax Partners")

    firm_a_id = firm_a["firms"][0]["id"]
    firm_b_id = firm_b["firms"][0]["id"]

    # Owner B cannot list Firm A's members or clients
    resp = client.get(f"/api/firms/{firm_a_id}/members", headers=_auth_header(firm_b["access_token"]))
    assert resp.status_code == 403

    resp = client.get(f"/api/firms/{firm_a_id}/clients", headers=_auth_header(firm_b["access_token"]))
    assert resp.status_code == 403

    # Owner A only sees Firm A
    firms_resp = client.get("/api/firms", headers=_auth_header(firm_a["access_token"]))
    assert firms_resp.status_code == 200
    assert [f["id"] for f in firms_resp.json()] == [firm_a_id]
    assert firm_b_id not in [f["id"] for f in firms_resp.json()]


def test_accountant_and_client_user_assignment_isolation(client):
    owner = _register(client, "owner@firm.com", "Firm Owner", "Harbor Audit LLP")
    firm_id = owner["firms"][0]["id"]
    owner_hdr = _auth_header(owner["access_token"])

    # Create two client workspaces
    c1 = client.post(f"/api/firms/{firm_id}/clients", json={"name": "Juniper Transit"}, headers=owner_hdr).json()
    c2 = client.post(f"/api/firms/{firm_id}/clients", json={"name": "Meridian Venue Works"}, headers=owner_hdr).json()

    # Add accountant and client_user
    acct = client.post(
        f"/api/firms/{firm_id}/members",
        json={"email": "acct@firm.com", "full_name": "Jane Accountant", "password": "Password123!", "role": "ACCOUNTANT"},
        headers=owner_hdr,
    )
    assert acct.status_code == 201
    acct_id = acct.json()["user_id"]

    cuser = client.post(
        f"/api/firms/{firm_id}/members",
        json={"email": "client@juniper.com", "full_name": "Juniper Staff", "password": "Password123!", "role": "CLIENT_USER"},
        headers=owner_hdr,
    )
    assert cuser.status_code == 201
    cuser_id = cuser.json()["user_id"]

    # Assign accountant & client_user ONLY to Juniper (c1)
    assert client.post(f"/api/firms/{firm_id}/clients/{c1['id']}/assignments", json={"user_id": acct_id}, headers=owner_hdr).status_code == 201
    assert client.post(f"/api/firms/{firm_id}/clients/{c1['id']}/assignments", json={"user_id": cuser_id}, headers=owner_hdr).status_code == 201

    acct_token = client.post("/api/auth/login", json={"email": "acct@firm.com", "password": "Password123!"}).json()["access_token"]
    cuser_token = client.post("/api/auth/login", json={"email": "client@juniper.com", "password": "Password123!"}).json()["access_token"]

    # Accountant sees only Juniper
    acct_clients = client.get(f"/api/firms/{firm_id}/clients", headers=_auth_header(acct_token)).json()
    assert [c["id"] for c in acct_clients] == [c1["id"]]

    # Client user sees only Juniper, cannot list firm members, cannot create clients
    cuser_clients = client.get(f"/api/firms/{firm_id}/clients", headers=_auth_header(cuser_token)).json()
    assert [c["id"] for c in cuser_clients] == [c1["id"]]
    assert client.get(f"/api/firms/{firm_id}/members", headers=_auth_header(cuser_token)).status_code == 403
    assert client.post(f"/api/firms/{firm_id}/clients", json={"name": "Rogue Client"}, headers=_auth_header(cuser_token)).status_code == 403

    # Accountant cannot create clients or assign members
    assert client.post(f"/api/firms/{firm_id}/clients", json={"name": "Rogue Client"}, headers=_auth_header(acct_token)).status_code == 403
