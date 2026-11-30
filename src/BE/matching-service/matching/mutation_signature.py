"""RSA-PSS wire format shared with DriverMutationSignature in Java."""
import base64
import subprocess


def base64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def sign(key_file, operation, operation_id, *fields):
    message = "\n".join([
        "rhds:driver-idempotency:rsa-v1", "matching-service", operation, operation_id,
        *(base64url(field.encode("utf-8")) for field in fields),
    ]).encode("utf-8")
    result = subprocess.run([
        "openssl", "dgst", "-sha256", "-sign", key_file,
        "-sigopt", "rsa_padding_mode:pss", "-sigopt", "rsa_pss_saltlen:32",
        "-sigopt", "rsa_mgf1_md:sha256",
    ], input=message, capture_output=True, check=True, timeout=3)
    return f"rsa-v1.{operation_id}.{base64url(result.stdout)}"
