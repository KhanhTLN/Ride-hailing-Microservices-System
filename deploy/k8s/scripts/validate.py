"""Validate rendered resources against upstream OpenAPI schemas, without a cluster.

Usage: python deploy/k8s/scripts/validate.py --download-schemas
Requires deploy/k8s/requirements-validation.txt. Schemas stay in ignored .rendered/.
CEL/admission checks still require kubectl --dry-run=server on the target cluster.
"""
import argparse
import json
from pathlib import Path
import urllib.request

import jsonschema
import yaml

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".rendered" / "schemas"
SOURCES = {
    "kubernetes.json": "https://raw.githubusercontent.com/kubernetes/kubernetes/v1.34.0/api/openapi-spec/swagger.json",
    "cnpg.yaml": "https://raw.githubusercontent.com/cloudnative-pg/cloudnative-pg/v1.30.2/config/crd/bases/postgresql.cnpg.io_clusters.yaml",
    "gateway.yaml": "https://raw.githubusercontent.com/kubernetes-sigs/gateway-api/v1.4.0/config/crd/standard/gateway.networking.k8s.io_gateways.yaml",
    "httproute.yaml": "https://raw.githubusercontent.com/kubernetes-sigs/gateway-api/v1.4.0/config/crd/standard/gateway.networking.k8s.io_httproutes.yaml",
    **{f"{kind}.yaml": f"https://raw.githubusercontent.com/strimzi/strimzi-kafka-operator/1.3.1/install/cluster-operator/{number}-Crd-{kind}.yaml"
       for kind, number in (("kafka", "040"), ("kafkatopic", "043"), ("kafkauser", "044"), ("kafkanodepool", "045"))},
}


def strict(schema):
    """Reject misspelled fields; retain declared dictionaries and arbitrary JSON."""
    if isinstance(schema, dict):
        if schema.get("format") == "int-or-string":
            schema["type"] = ["integer", "string"]
        if schema.get("x-kubernetes-int-or-string"):
            schema.pop("type", None)
        if schema.get("properties") and "additionalProperties" not in schema and not schema.get("x-kubernetes-preserve-unknown-fields"):
            schema["additionalProperties"] = False
        for value in schema.values():
            strict(value)
    elif isinstance(schema, list):
        for value in schema:
            strict(value)


def schemas(download):
    CACHE.mkdir(parents=True, exist_ok=True)
    for name, url in SOURCES.items():
        target = CACHE / name
        if not target.exists():
            if not download:
                raise SystemExit(f"Missing schema {name}; use --download-schemas")
            with urllib.request.urlopen(url, timeout=60) as response:
                target.write_bytes(response.read())
            print(f"Downloaded {name}", flush=True)
    swagger = json.loads((CACHE / "kubernetes.json").read_text(encoding="utf-8"))
    definitions = swagger["definitions"]
    strict(definitions)
    validators = {}
    for name, definition in definitions.items():
        for gvk in definition.get("x-kubernetes-group-version-kind", []):
            api = f"{gvk['group']}/{gvk['version']}".lstrip("/")
            validators[api, gvk["kind"]] = jsonschema.Draft4Validator({
                "$ref": f"#/definitions/{name}", "definitions": definitions,
            })
    for name in SOURCES:
        if name.endswith(".json"):
            continue
        for crd in yaml.safe_load_all((CACHE / name).read_text(encoding="utf-8")):
            if not crd or crd.get("kind") != "CustomResourceDefinition":
                continue
            spec = crd["spec"]
            for version in spec["versions"]:
                schema = version.get("schema", {}).get("openAPIV3Schema")
                if schema:
                    strict(schema)
                    validators[spec["group"] + "/" + version["name"], spec["names"]["kind"]] = jsonschema.Draft4Validator(schema)
    return validators


def validate_directory(directory, validators):
    resources = []
    for stage in ("infra", "migrations", "apps", "edge"):
        path = directory / (stage + ".yaml")
        for resource in yaml.safe_load_all(path.read_text(encoding="utf-8")):
            if not resource:
                continue
            identity = resource["apiVersion"], resource["kind"]
            if identity not in validators:
                raise SystemExit(f"No schema for {identity}")
            errors = sorted(validators[identity].iter_errors(resource), key=lambda error: str(error.path))
            if errors:
                raise SystemExit(f"{path.name} {resource['kind']}/{resource['metadata']['name']}: {errors[0].message}")
            resources.append(resource)
    names = [(r["apiVersion"], r["kind"], r["metadata"]["name"]) for r in resources]
    assert len(names) == len(set(names)), "Duplicate resource names across deployment stages"
    for resource in resources:
        if resource["kind"] == "RoleBinding":
            for subject in resource.get("subjects", []):
                if subject["kind"] == "ServiceAccount":
                    assert subject["namespace"] == resource["metadata"]["namespace"], "RBAC subject namespace mismatch"
    topics = [r for r in resources if r["kind"] == "KafkaTopic"]
    assert len(topics) == 9
    assert len([r for r in resources if r["kind"] == "Cluster"]) == 5
    matching = next(r for r in resources if r["kind"] == "Deployment" and r["metadata"]["name"] == "matching-service")
    assert matching["spec"]["replicas"] == 1 and matching["spec"]["strategy"]["type"] == "Recreate"
    for service in ("matching-service", "trip-service"):
        app = next(r for r in resources if r["kind"] == "Deployment" and r["metadata"]["name"] == service)
        values = {v["name"]: v.get("value") for v in app["spec"]["template"]["spec"]["containers"][0]["env"]}
        assert values["KAFKA_SECURITY_PROTOCOL"] == "SASL_SSL"
    print(f"PASS {directory.name}: {len(resources)} resources; upstream schemas, topics and deployment constraints")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download-schemas", action="store_true")
    parser.add_argument("--profile", choices=("dev", "ha", "all"), default="all")
    options = parser.parse_args()
    validators = schemas(options.download_schemas)
    for profile in (("dev", "ha") if options.profile == "all" else (options.profile,)):
        validate_directory(ROOT / ".rendered" / profile, validators)


if __name__ == "__main__":
    main()
