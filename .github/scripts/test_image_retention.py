import base64
import gzip
import json
import os
from contextlib import nullcontext
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import image_retention


NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
IMAGE = "ghcr.io/org/app"


def version(identifier, tags, age=45):
    return {
        "id": identifier,
        "name": f"sha256:{identifier:064x}",
        "updated_at": (NOW - timedelta(days=age)).isoformat(),
        "metadata": {"container": {"tags": tags}},
    }


def tag(branch, identifier):
    return f"{branch}-{identifier:040x}"


class ImageRetentionTest(unittest.TestCase):
    def test_keeps_live_recent_untagged_and_mutable_versions(self):
        versions = [
            version(1, [tag("main", 1)], age=60),
            version(2, [tag("main", 2)], age=50),
            version(3, [tag("main", 3)], age=40),
            version(4, [tag("main", 4)], age=35),
            version(5, [tag("feature", 5)]),
            version(6, [tag("feature", 6)]),
            version(7, [tag("feature", 7)], age=30),
            version(8, []),
            version(9, [tag("feature", 9), "main"]),
            version(10, [tag("feature", 10)]),
        ]
        candidates = image_retention.candidates(versions, {tag("feature", 5)}, {versions[5]["name"]}, NOW)
        self.assertEqual([candidate.id for candidate in candidates], [1, 10])

    def test_protects_live_digests_and_tags_in_helm_manifests_and_hooks(self):
        roll_digest = f"sha256:{2:064x}"
        live_digest = f"sha256:{1:064x}"
        release = {
            "manifest": f'        image: "{IMAGE}:main-one@{roll_digest}"',
            "hooks": [{"manifest": f'        image: {IMAGE}:rollback-hook'}],
        }
        payload = base64.b64encode(base64.b64encode(gzip.compress(json.dumps(release).encode()))).decode()
        with patch.object(image_retention, "json_command", side_effect=[
            {"items": [{"image": f"{IMAGE}:live", "imageID": f"containerd://{live_digest}"}]},
            {"items": [{"data": {"release": payload}}]},
        ]):
            workloads, manifests = image_retention.inventory("config", ["-n", "app"])
        tags, digests = image_retention.protected_refs(workloads, manifests, IMAGE)
        self.assertEqual(tags, {"latest", "live", "main-one", "rollback-hook"})
        self.assertEqual(digests, {live_digest, roll_digest})

    def test_malformed_inventory_stops_candidate_selection(self):
        malformed = version(1, [tag("feature", 1)])
        malformed["name"] = "unexpected"
        with self.assertRaises(ValueError):
            image_retention.candidates([malformed], set(), set(), NOW)

    def test_incomplete_inventory_never_reaches_package_deletion(self):
        env = {"GITHUB_REPOSITORY": "org/app", "RETENTION_DRY_RUN": "false"}
        env.update({f"RETENTION_{scope.upper()}_KUBECONFIG": scope for scope in image_retention.SCOPES})
        with patch.dict(os.environ, env), \
             patch.object(image_retention, "package_api", return_value="/versions"), \
             patch.object(image_retention, "deployment_lock", side_effect=lambda *_: nullcontext()), \
             patch.object(image_retention, "inventory", side_effect=[
                 ("", []), ("", []), RuntimeError("preview cluster unavailable"),
             ]), patch.object(image_retention, "json_command") as command:
            with self.assertRaisesRegex(RuntimeError, "preview cluster unavailable"):
                image_retention.main()
        command.assert_not_called()

    def test_dry_run_reports_both_packages_without_deleting(self):
        env = {"GITHUB_REPOSITORY": "org/app", "RETENTION_DRY_RUN": "true"}
        env.update({f"RETENTION_{scope.upper()}_KUBECONFIG": scope for scope in image_retention.SCOPES})
        versions = [[version(1, [tag("feature", 1)])]]
        with patch.dict(os.environ, env), \
             patch.object(image_retention, "package_api", side_effect=lambda _, package: f"/{package}"), \
             patch.object(image_retention, "deployment_lock", side_effect=lambda *_: nullcontext()), \
             patch.object(image_retention, "inventory", return_value=("{}", [])), \
             patch.object(image_retention, "json_command", return_value=versions) as command, \
             patch.object(image_retention.subprocess, "run") as delete, \
             patch("builtins.print") as report:
            image_retention.main()

        self.assertEqual([call.args[-1] for call in command.call_args_list],
                         ["/app?per_page=100", "/app-preview?per_page=100"])
        self.assertEqual(report.call_count, 2)
        delete.assert_not_called()

    def test_package_api_uses_owner_specific_scope(self):
        for owner_type, scope in (("Organization", "orgs"), ("User", "users")):
            with self.subTest(owner_type=owner_type), patch.object(
                image_retention, "json_command", return_value={"type": owner_type},
            ):
                self.assertEqual(image_retention.package_api("Owner", "App"),
                                 f"/{scope}/Owner/packages/container/app/versions")
