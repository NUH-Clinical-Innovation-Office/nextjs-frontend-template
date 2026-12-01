import os
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).with_name("rollback_release.sh").resolve()


class RollbackTest(unittest.TestCase):
    def run_rollback(self, revision, image_available):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            helm = directory / "helm"
            helm.write_text("""#!/bin/sh
case "$1" in
  history)
    printf '%s\n' '[{"revision":1,"status":"deployed"},{"revision":2,"status":"failed"}]' ;;
  get)
    printf '%s\n' '  image: "ghcr.io/org/app:main-example"' ;;
  rollback)
    printf '%s\n' "$*" > "$ROLLBACK_RESULT" ;;
  *) exit 1 ;;
esac
""")
            docker = directory / "docker"
            docker.write_text('#!/bin/sh\n[ "$IMAGE_AVAILABLE" = true ]\n')
            for command in (helm, docker):
                command.chmod(0o755)

            output = directory / "rollback.log"
            result = subprocess.run(
                ["bash", str(SCRIPT)], capture_output=True, text=True, check=False,
                env={
                    **os.environ, "PATH": f"{directory}:{os.environ['PATH']}",
                    "ROLLBACK_RESULT": str(output), "GITHUB_REPOSITORY": "Org/App",
                    "REVISION": str(revision), "NAMESPACE": "app",
                    "IMAGE_AVAILABLE": "true" if image_available else "false",
                },
            )
            return result, output.read_text() if output.exists() else ""

    def test_restores_healthy_revision_after_failed_rollout(self):
        result, rollback = self.run_rollback(1, image_available=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("rollback nextjs-app 1 -n app", rollback)

    def test_rejects_failed_target_or_missing_image(self):
        for revision, image_available in ((2, True), (1, False)):
            with self.subTest(revision=revision, image_available=image_available):
                result, rollback = self.run_rollback(revision, image_available)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(rollback, "")
