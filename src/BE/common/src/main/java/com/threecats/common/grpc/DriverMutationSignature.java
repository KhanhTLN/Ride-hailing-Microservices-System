package com.threecats.common.grpc;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyFactory;
import java.security.PrivateKey;
import java.security.PublicKey;
import java.security.Signature;
import java.security.spec.MGF1ParameterSpec;
import java.security.spec.PKCS8EncodedKeySpec;
import java.security.spec.PSSParameterSpec;
import java.security.spec.X509EncodedKeySpec;
import java.util.Base64;
import java.util.StringJoiner;

/** Signs stable operation IDs and request fields for Driver reservation RPCs. */
public final class DriverMutationSignature {
    public static final String PREFIX = "rsa-v1.";
    private static final Base64.Encoder WIRE = Base64.getUrlEncoder().withoutPadding();

    private DriverMutationSignature() {}

    public static String sign(PrivateKey key, String caller, String operation, String id, String... fields)
            throws GeneralSecurityException {
        Signature signature = signature();
        signature.initSign(key);
        signature.update(message(caller, operation, id, fields));
        return PREFIX + id + "." + WIRE.encodeToString(signature.sign());
    }

    public static boolean verify(PublicKey key, String caller, String operation, String id,
                                 String proof, String... fields) throws GeneralSecurityException {
        Signature signature = signature();
        signature.initVerify(key);
        signature.update(message(caller, operation, id, fields));
        return signature.verify(Base64.getUrlDecoder().decode(proof));
    }

    public static PublicKey publicKey(String base64Der) throws GeneralSecurityException {
        return KeyFactory.getInstance("RSA").generatePublic(new X509EncodedKeySpec(
                Base64.getDecoder().decode(base64Der.strip())));
    }

    public static PrivateKey privateKey(String pem) throws GeneralSecurityException {
        String base64Der = pem.replace("-----BEGIN PRIVATE KEY-----", "")
                .replace("-----END PRIVATE KEY-----", "").replaceAll("\\s", "");
        return KeyFactory.getInstance("RSA").generatePrivate(new PKCS8EncodedKeySpec(
                Base64.getDecoder().decode(base64Der)));
    }

    private static Signature signature() throws GeneralSecurityException {
        Signature signature = Signature.getInstance("RSASSA-PSS");
        signature.setParameter(new PSSParameterSpec("SHA-256", "MGF1", MGF1ParameterSpec.SHA256, 32, 1));
        return signature;
    }

    private static byte[] message(String caller, String operation, String id, String... fields) {
        StringJoiner parts = new StringJoiner("\n");
        parts.add("rhds:driver-idempotency:rsa-v1").add(caller).add(operation).add(id);
        for (String field : fields) {
            parts.add(WIRE.encodeToString(field.getBytes(StandardCharsets.UTF_8)));
        }
        return parts.toString().getBytes(StandardCharsets.UTF_8);
    }
}
