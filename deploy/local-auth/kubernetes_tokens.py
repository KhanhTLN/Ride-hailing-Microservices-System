"""Course-cluster token refresher. Only this Pod holds the persisted signing key.

Patches three pre-created Secrets using narrowly scoped RBAC. Driver receives
the public keys. Each caller receives its token and its own mutation signing key.
"""
import base64
import json
import os
from pathlib import Path
import signal
import ssl
import threading
import time
import urllib.request

import service_tokens

ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")


def patch_secret(name, data):
    namespace = (ACCOUNT / "namespace").read_text().strip()
    host = os.environ["KUBERNETES_SERVICE_HOST"]
    if ":" in host:
        host = f"[{host}]"
    port = os.environ.get("KUBERNETES_SERVICE_PORT_HTTPS", "443")
    url = f"https://{host}:{port}/api/v1/namespaces/{namespace}/secrets/{name}"
    payload = {"data": {key: base64.b64encode(value.encode()).decode() for key, value in data.items()}}
    request = urllib.request.Request(url, data=json.dumps(payload).encode(), method="PATCH", headers={
        "Authorization": "Bearer " + (ACCOUNT / "token").read_text().strip(),
        "Content-Type": "application/merge-patch+json",
    })
    with urllib.request.urlopen(request, context=ssl.create_default_context(cafile=str(ACCOUNT / "ca.crt")), timeout=10):
        pass


def main():
    stopping = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopping.set())
    service_tokens.initialize()
    while not stopping.is_set():
        try:
            service_tokens.refresh()
            patch_secret("driver-service-auth", {
                key: (service_tokens.AUTH / "driver" / key).read_text()
                for key in service_tokens.DRIVER_AUTH_FILES
            })
            for caller in service_tokens.CALLERS:
                patch_secret(f"{caller}-driver-token", {
                    key: (service_tokens.AUTH / caller / key).read_text()
                    for key in ("token", service_tokens.MUTATION_KEY_FILE)
                })
            Path("/tmp/tokens-refreshed").touch()
            print("Driver service tokens refreshed", flush=True)
            stopping.wait(60)
        except Exception as error:
            # Never print response bodies, request headers, keys or token values.
            print(f"Token refresh will retry: {type(error).__name__}", flush=True)
            stopping.wait(5)


if __name__ == "__main__":
    main()
