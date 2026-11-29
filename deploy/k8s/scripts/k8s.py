"""Portable build/render/Secret commands. Uses only the Python standard library."""
import argparse
import base64
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
IMAGES = (
    ("user-service", "src/BE", "src/BE/user-service/Dockerfile"),
    ("driver-service", "src/BE", "src/BE/driver-service/Dockerfile"),
    ("pricing-service", "src/BE", "src/BE/pricing-service/Dockerfile"),
    ("trip-service", "src/BE", "src/BE/trip-service/Dockerfile"),
    ("matching-service", ".", "src/BE/matching-service/Dockerfile"),
    ("frontend", "src/FE", "src/FE/Dockerfile"),
    ("service-auth", "deploy/local-auth", "deploy/local-auth/Dockerfile"),
)


def run(arguments, **options):
    return subprocess.run(arguments, check=True, text=True, encoding="utf-8", **options)


def registry(value):
    value = value.rstrip("/")
    if not value or "://" in value or any(c.isspace() for c in value):
        raise argparse.ArgumentTypeError("Use an image prefix such as ghcr.io/my-team/rhds, without https://")
    return value


def build(options):
    if "," in options.platform and not options.push:
        raise ValueError("Multi-platform builds require --push; --load supports a single platform")
    for name, context, dockerfile in IMAGES:
        run([
            "docker", "buildx", "build", "--platform", options.platform,
            "--tag", f"{options.registry}/{name}:{options.tag}",
            "--file", str(REPO / dockerfile),
            "--push" if options.push else "--load", str(REPO / context),
        ])


def patch(kind, operations, **target):
    return {"target": {"kind": kind, **target}, "patch": json.dumps(operations)}


def replace(path, value, operation="replace"):
    return {"op": operation, "path": path, "value": value}


def configuration(options, stage, overlay):
    patches = []
    if stage == "infra":
        patches.append(patch("RoleBinding", [replace("/subjects/0/namespace", options.namespace)],
                             name="service-token-refresher"))
    if options.image_pull_secret:
        for kind in ("Deployment", "Job"):
            patches.append(patch(kind, [replace("/spec/template/spec/imagePullSecrets",
                                                [{"name": options.image_pull_secret}], "add")]))
    if options.storage_class:
        for kind, target, path in (
            ("Cluster", {"group": "postgresql.cnpg.io", "version": "v1"}, "/spec/storage/storageClass"),
            ("KafkaNodePool", {"group": "kafka.strimzi.io", "version": "v1"}, "/spec/storage/class"),
            ("PersistentVolumeClaim", {"version": "v1"}, "/spec/storageClassName"),
            ("StatefulSet", {"group": "apps", "version": "v1", "name": "redis"},
             "/spec/volumeClaimTemplates/0/spec/storageClassName"),
        ):
            patches.append(patch(kind, [replace(path, options.storage_class, "add")], **target))
    if stage == "edge":
        patches.append(patch("Gateway", [
            replace("/spec/gatewayClassName", options.gateway_class),
            replace("/spec/listeners/0/hostname", options.domain),
            replace("/spec/listeners/1/hostname", options.domain),
        ], name="rhds-web"))
        patches.append(patch("HTTPRoute", [replace("/spec/hostnames/0", options.domain)]))
    source = os.path.relpath(ROOT / "overlays" / options.profile / stage, overlay).replace(os.sep, "/")
    return {
        "apiVersion": "kustomize.config.k8s.io/v1beta1", "kind": "Kustomization",
        "namespace": options.namespace, "resources": [source],
        "images": [{"name": f"rhds/{name}", "newName": f"{options.registry}/{name}",
                    "newTag": options.tag} for name, _, _ in IMAGES],
        "patches": patches,
    }


def render(options):
    output = ROOT / ".rendered" / options.profile
    results = {}
    for stage in ("infra", "migrations", "apps", "edge"):
        overlay = output / f".overlay-{stage}"
        overlay.mkdir(parents=True, exist_ok=True)
        (overlay / "kustomization.yaml").write_text(
            json.dumps(configuration(options, stage, overlay), indent=2) + "\n", encoding="utf-8",
        )
        results[stage] = run(["kubectl", "kustomize", str(overlay),
                              "--load-restrictor", "LoadRestrictionsNone"], stdout=subprocess.PIPE).stdout
    # Only replace output manifests once all stages have rendered successfully.
    for stage, content in results.items():
        path = output / f"{stage}.yaml"
        with path.open("w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
        print(f"Rendered {path}")
    print("Rendering complete. No resources have been applied to a cluster.")


def new_secrets(options):
    existing = run(["kubectl", "-n", options.namespace, "get", "secret", "rhds-auth",
                    "--ignore-not-found", "-o", "name"], stdout=subprocess.PIPE).stdout.strip()
    if existing:
        print("rhds-auth already exists; keeping the current JWT signing secret.")
        return
    key = base64.b64encode(secrets.token_bytes(64))
    manifest = {
        "apiVersion": "v1", "kind": "Secret",
        "metadata": {"name": "rhds-auth", "namespace": options.namespace}, "type": "Opaque",
        "data": {"JWT_SECRET": base64.b64encode(key).decode("ascii")},
    }
    # The key goes through stdin, never process arguments or a generated file.
    run(["kubectl", "create", "-f", "-"], input=json.dumps(manifest))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    builder = commands.add_parser("build", help="Build seven images; optionally push to a registry")
    renderer = commands.add_parser("render", help="Render manifests without applying to a cluster")
    for command in (builder, renderer):
        command.add_argument("--registry", required=True, type=registry)
        command.add_argument("--tag", default="k8s-001")
    builder.add_argument("--platform", default="linux/amd64")
    builder.add_argument("--push", action="store_true")
    builder.set_defaults(action=build)
    renderer.add_argument("--profile", choices=("dev", "ha"), default="dev")
    renderer.add_argument("--storage-class", default="")
    renderer.add_argument("--namespace", default="rhds")
    renderer.add_argument("--domain", default="ride.example.com")
    renderer.add_argument("--gateway-class", default="envoy")
    renderer.add_argument("--image-pull-secret", default="")
    renderer.set_defaults(action=render)
    creator = commands.add_parser("new-secrets", help="Create the JWT Secret without replacing an existing key")
    creator.add_argument("--namespace", default="rhds")
    creator.set_defaults(action=new_secrets)
    options = parser.parse_args()
    try:
        options.action(options)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
