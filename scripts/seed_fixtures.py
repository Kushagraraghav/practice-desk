"""
Seed a Practice Desk instance (or local DB) with the 4 demo client workspaces from UBI_SDE_Dense_Demo_Fixtures
using the real HTTP upload & processing APIs (no hardcoded extractions or answers).

Usage:
    python scripts/seed_fixtures.py --base-url http://localhost:8000 --email demo@firm.com --password DemoPass123!
"""
import argparse
from pathlib import Path
import time

import httpx

FIXTURES_ROOT = Path(__file__).resolve().parents[1] / "UBI_SDE_Dense_Demo_Fixtures"

CLIENT_FOLDERS = [
    ("Juniper Transit", "JT-01", "01_Juniper_Transit"),
    ("Meridian Venue Works", "MVW-02", "02_Meridian_Venue_Works"),
    ("Cedar Fulfilment", "CF-03", "03_Cedar_Fulfilment"),
    ("OCR & Recovery Sandbox", "OCR-04", "04_OCR_And_Recovery"),
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload demo fixtures via Practice Desk REST API.")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--email", default="owner.a@practicedesk.example")
    parser.add_argument("--password", default="DemoPass123!")
    parser.add_argument("--firm-name", default="Apex Ledger LLP")
    args = parser.parse_args()

    with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=60.0) as client:
        demo = client.post("/api/auth/demo/initialize")
        if demo.status_code not in (200, 404):
            demo.raise_for_status()

        # Register or login
        reg = client.post(
            "/api/auth/register",
            json={
                "email": args.email,
                "password": args.password,
                "full_name": "Demo Practice Owner",
                "firm_name": args.firm_name,
            },
        )
        if reg.status_code == 201:
            auth = reg.json()
        else:
            login = client.post("/api/auth/login", json={"email": args.email, "password": args.password})
            login.raise_for_status()
            auth = login.json()

        hdr = {"Authorization": f"Bearer {auth['access_token']}"}
        firm_id = auth["firms"][0]["id"]
        existing_clients = {c["name"]: c["id"] for c in client.get(f"/api/firms/{firm_id}/clients", headers=hdr).json()}

        for client_name, code, folder in CLIENT_FOLDERS:
            if client_name in existing_clients:
                ws_id = existing_clients[client_name]
            else:
                ws = client.post(
                    f"/api/firms/{firm_id}/clients",
                    json={"name": client_name, "code": code},
                    headers=hdr,
                )
                ws.raise_for_status()
                ws_id = ws.json()["id"]

            folder_path = FIXTURES_ROOT / folder
            files_to_upload = sorted(p for p in folder_path.iterdir() if p.is_file())
            print(f"[{client_name}] Uploading {len(files_to_upload)} fixtures...")
            for p in files_to_upload:
                mime = (
                    "application/pdf"
                    if p.suffix.lower() == ".pdf"
                    else "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
                )
                up = client.post(
                    f"/api/firms/{firm_id}/clients/{ws_id}/documents/upload",
                    files=[("files", (p.name, p.read_bytes(), mime))],
                    headers=hdr,
                )
                up.raise_for_status()
                doc_id = up.json()["items"][0]["document_id"]
                # Wait briefly so sequential load is clear
                for _ in range(120):
                    st = client.get(f"/api/firms/{firm_id}/clients/{ws_id}/documents/{doc_id}", headers=hdr).json()
                    if st["status"] in ("READY", "FAILED"):
                        print(f"  - {p.name}: {st['status']} (pages={st['page_count']})")
                        break
                    time.sleep(0.5)


if __name__ == "__main__":
    main()
