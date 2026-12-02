"""Provision the two synthetic SharePoint sites and the read-only indexer app.

    python -m agents.asset_management.08_rfp_copilot.sharepoint.setup            # groups + app + upload
    python -m agents.asset_management.08_rfp_copilot.sharepoint.setup --skip-upload

1. Two Microsoft 365 groups (each provisions a SharePoint team site):
   "Woodgrove RFP Content Library" and "Woodgrove Marketing Compliance".
2. An Entra app ``woodgrove-demo-sharepoint-indexer`` with *read-only* Graph
   application permissions (Sites.Read.All, Files.Read.All), used by the
   Foundry IQ indexed SharePoint knowledge sources. Its client secret is stored
   in the git-ignored .env only.
3. Uploads the rendered .docx files with a *delegated* device-code sign-in as
   the current user, so no application ever holds write access to SharePoint.

Steps 1-2 use the Azure CLI's Graph token. All content is fictional.
"""

from __future__ import annotations

import argparse
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import requests

from ..config import AZ, az_json, env, persist
from .build_docs import SITES, build

GRAPH = "https://graph.microsoft.com/v1.0"
GRAPH_APP_ID = "00000003-0000-0000-c000-000000000000"
READ_ROLES = {
    "Sites.Read.All": "332a536c-c7ef-4017-ab91-336970924f0d",
    "Files.Read.All": "01d4889c-1287-42c6-ac1f-5d1e02578ef6",
}
INDEXER_APP_NAME = "woodgrove-demo-sharepoint-indexer"
# Microsoft Graph Command Line Tools: first-party public client for delegated device-code sign-in.
DELEGATED_CLIENT_ID = "14d82eec-204b-4c2f-b7e8-296a70dab67e"


class Graph:
    def __init__(self, token: str):
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {token}", "Content-Type": "application/json"})

    def call(self, method: str, path: str, **kwargs) -> dict:
        response = self.session.request(method, path if path.startswith("http") else f"{GRAPH}{path}", timeout=120, **kwargs)
        if response.status_code >= 400:
            raise RuntimeError(f"Graph {method} {path} -> {response.status_code}: {response.text[:600]}")
        return response.json() if response.content else {}


def cli_graph() -> Graph:
    token = az_json("account", "get-access-token", "--resource-type", "ms-graph", "--query", "{t:accessToken}")["t"]
    return Graph(token)


def tenant_info(graph: Graph) -> tuple[str, str]:
    org = graph.call("GET", "/organization?$select=id,verifiedDomains")["value"][0]
    initial = next(d["name"] for d in org["verifiedDomains"] if d.get("isInitial"))
    return org["id"], initial.split(".")[0].lower() + ".sharepoint.com"


def ensure_groups(graph: Graph, me: str) -> None:
    for site, meta in SITES.items():
        nickname = meta["mail_nickname"]
        found = graph.call("GET", f"/groups?$filter=mailNickname eq '{nickname}'&$select=id,displayName")["value"]
        if found:
            print(f"==> group exists: {meta['display_name']}")
            continue
        graph.call(
            "POST",
            "/groups",
            json={
                "displayName": meta["display_name"],
                "description": meta["description"],
                "mailNickname": nickname,
                "mailEnabled": True,
                "securityEnabled": False,
                "groupTypes": ["Unified"],
                "visibility": "Private",
                "owners@odata.bind": [f"{GRAPH}/users/{me}"],
                "members@odata.bind": [f"{GRAPH}/users/{me}"],
            },
        )
        print(f"==> created group (site provisioning starts): {meta['display_name']}")


def ensure_indexer_app(graph: Graph, tenant_id: str) -> None:
    apps = graph.call("GET", f"/applications?$filter=displayName eq '{INDEXER_APP_NAME}'&$select=id,appId")["value"]
    if apps:
        app = apps[0]
    else:
        app = graph.call(
            "POST",
            "/applications",
            json={
                "displayName": INDEXER_APP_NAME,
                "signInAudience": "AzureADMyOrg",
                "notes": "Read-only SharePoint ingestion for the Woodgrove demo Foundry IQ knowledge sources (synthetic data).",
                "requiredResourceAccess": [
                    {"resourceAppId": GRAPH_APP_ID, "resourceAccess": [{"id": rid, "type": "Role"} for rid in READ_ROLES.values()]}
                ],
            },
        )
        print(f"==> created app registration {INDEXER_APP_NAME}")
    sps = graph.call("GET", f"/servicePrincipals?$filter=appId eq '{app['appId']}'&$select=id")["value"]
    sp = sps[0] if sps else graph.call("POST", "/servicePrincipals", json={"appId": app["appId"]})
    graph_sp = graph.call("GET", f"/servicePrincipals?$filter=appId eq '{GRAPH_APP_ID}'&$select=id")["value"][0]
    granted = {a["appRoleId"] for a in graph.call("GET", f"/servicePrincipals/{sp['id']}/appRoleAssignments")["value"]}
    for name, role_id in READ_ROLES.items():
        if role_id not in granted:
            graph.call(
                "POST",
                f"/servicePrincipals/{graph_sp['id']}/appRoleAssignedTo",
                json={"principalId": sp["id"], "resourceId": graph_sp["id"], "appRoleId": role_id},
            )
            print(f"==> admin consent granted: {name} (application, read-only)")
    persist("WOODGROVE_SP_INDEXER_CLIENT_ID", app["appId"])
    persist("WOODGROVE_SP_TENANT_ID", tenant_id)
    if not env("WOODGROVE_SP_INDEXER_CLIENT_SECRET"):
        expiry = (datetime.now(timezone.utc) + timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
        secret = graph.call(
            "POST",
            f"/applications/{app['id']}/addPassword",
            json={"passwordCredential": {"displayName": "foundry-iq-indexer", "endDateTime": expiry}},
        )["secretText"]
        persist("WOODGROVE_SP_INDEXER_CLIENT_SECRET", secret)
        print("==> client secret created (90 days) and stored in .env")


def delegated_graph(tenant_id: str) -> Graph:
    import msal

    app = msal.PublicClientApplication(DELEGATED_CLIENT_ID, authority=f"https://login.microsoftonline.com/{tenant_id}")
    flow = app.initiate_device_flow(scopes=["Sites.ReadWrite.All"])
    if "user_code" not in flow:
        raise RuntimeError(f"Device flow failed: {flow.get('error_description', flow)}")
    print("==> DELEGATED SIGN-IN REQUIRED (uploads run as you, not as an app):")
    print(f"    {flow['message']}", flush=True)
    result = app.acquire_token_by_device_flow(flow)
    if "access_token" not in result:
        raise RuntimeError(f"Sign-in failed: {result.get('error_description', result)}")
    return Graph(result["access_token"])


def site_id(graph: Graph, host: str, nickname: str, wait_seconds: int = 900) -> tuple[str, str]:
    deadline = time.time() + wait_seconds
    while True:
        try:
            site = graph.call("GET", f"/sites/{host}:/sites/{nickname}?$select=id,webUrl")
            return site["id"], site["webUrl"]
        except RuntimeError as exc:
            if time.time() > deadline:
                raise
            print(f"    waiting for site /sites/{nickname} to be provisioned ({str(exc)[:80]}...)")
            time.sleep(30)


def upload(graph: Graph, host: str, files: dict[str, list[Path]]) -> None:
    for site, paths in files.items():
        nickname = SITES[site]["mail_nickname"]
        sid, url = site_id(graph, host, nickname)
        for path in paths:
            with path.open("rb") as handle:
                response = graph.session.put(
                    f"{GRAPH}/sites/{sid}/drive/root:/{quote(path.name)}:/content",
                    data=handle.read(),
                    headers={"Content-Type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
                    timeout=120,
                )
            if response.status_code >= 400:
                raise RuntimeError(f"Upload of {path.name} failed: {response.status_code} {response.text[:300]}")
        persist(f"WOODGROVE_SP_SITE_URL_{site.replace('-', '_').upper()}", url)
        print(f"==> uploaded {len(paths)} documents to {url}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--skip-upload", action="store_true")
    args = parser.parse_args()

    graph = cli_graph()
    tenant_id, host = tenant_info(graph)
    me = az_json("ad", "signed-in-user", "show", "--query", "{id:id}")["id"]
    persist("WOODGROVE_SP_HOST", host)
    ensure_groups(graph, me)
    ensure_indexer_app(graph, tenant_id)
    if not args.skip_upload:
        upload(delegated_graph(tenant_id), host, build())
    print("==> SharePoint ready. Next: python -m agents.asset_management.08_rfp_copilot.knowledge_setup")


if __name__ == "__main__":
    main()
