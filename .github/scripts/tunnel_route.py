"""Update one route under a cluster-wide lock, preserving other tunnel settings."""

import copy
import hashlib
import json
import os
import signal
import urllib.error
import urllib.parse
import urllib.request
from configmap_lock import configmap_lock


def update_config(config, hostname, service=None):
    updated = copy.deepcopy(config)
    ingress = [rule for rule in updated.get("ingress", []) if rule.get("hostname") != hostname]
    catchall = next(
        (index for index, rule in enumerate(ingress) if not rule.get("hostname") and not rule.get("path")),
        len(ingress),
    )
    if catchall == len(ingress):
        ingress.append({"service": "http_status:404"})
    if service is not None:
        ingress.insert(catchall, {"hostname": hostname, "service": service})
    updated["ingress"] = ingress
    return updated


def tunnel_lock(account, tunnel, timeout=180):
    digest = hashlib.sha256(f"{account}/{tunnel}".encode()).hexdigest()[:24]
    namespace = os.environ.get("TUNNEL_LOCK_NAMESPACE", "default")
    # An uncertain remote PUT must stop other writers until recovery.
    return configmap_lock(
        f"cloudflare-tunnel-lock-{digest}", namespace, timeout, retain_on_error=True,
    )


def cloudflare_request(url, token, payload=None):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="PUT" if payload is not None else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"Cloudflare request failed with HTTP {error.code}") from None
    except urllib.error.URLError:
        raise RuntimeError("Cloudflare request failed. Check connectivity.") from None
    if result.get("success") is not True:
        raise RuntimeError("Cloudflare rejected the tunnel configuration request.")
    return result["result"]


def update_route(account, tunnel, token, hostname, service=None):
    url = (
        "https://api.cloudflare.com/client/v4/accounts/"
        f"{urllib.parse.quote(account, safe='')}/cfd_tunnel/"
        f"{urllib.parse.quote(tunnel, safe='')}/configurations"
    )
    with tunnel_lock(account, tunnel):
        current = cloudflare_request(url, token)["config"]
        updated = update_config(current, hostname, service)
        cloudflare_request(url, token, {"config": updated})
        if service is None:
            active = cloudflare_request(url, token)["config"]
            if any(rule.get("hostname") == hostname for rule in active["ingress"]):
                raise RuntimeError("Cloudflare still reports the old hostname in the tunnel route table.")


if __name__ == "__main__":
    def terminate(_signal, _frame):
        raise SystemExit("Tunnel update interrupted")

    signal.signal(signal.SIGTERM, terminate)
    update_route(
        os.environ["CLOUDFLARE_ACCOUNT_ID"],
        os.environ["CLOUDFLARE_TUNNEL_ID"],
        os.environ["CLOUDFLARE_API_TOKEN"],
        os.environ["TUNNEL_HOSTNAME"],
        os.environ.get("TUNNEL_SERVICE"),
    )
