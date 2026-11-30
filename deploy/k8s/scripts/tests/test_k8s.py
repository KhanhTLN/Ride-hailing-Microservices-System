import base64
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import k8s


class SecretCommandTest(unittest.TestCase):
    def test_existing_secret_keeps_its_key(self):
        with patch.object(k8s, "run", return_value=SimpleNamespace(stdout="secret/rhds-auth\n")) as run:
            k8s.new_secrets(SimpleNamespace(namespace="rhds"))
        self.assertEqual(run.call_count, 1)
        self.assertIn("get", run.call_args.args[0])

    def test_lookup_failure_does_not_attempt_creation(self):
        with patch.object(k8s, "run", side_effect=subprocess.CalledProcessError(1, ["kubectl"])) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                k8s.new_secrets(SimpleNamespace(namespace="rhds"))
        self.assertEqual(run.call_count, 1)

    def test_new_key_is_only_sent_through_stdin(self):
        with patch.object(k8s, "run", return_value=SimpleNamespace(stdout="")) as run:
            k8s.new_secrets(SimpleNamespace(namespace="course-test"))
        command, = run.call_args.args
        self.assertEqual(command, ["kubectl", "create", "-f", "-"])
        body = json.loads(run.call_args.kwargs["input"])
        self.assertEqual(body["metadata"]["namespace"], "course-test")
        encoded_key = body["data"]["JWT_SECRET"]
        self.assertEqual(len(base64.b64decode(base64.b64decode(encoded_key))), 64)


if __name__ == "__main__":
    unittest.main()
