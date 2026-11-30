package com.threecats.driverservice.grpc;

import com.threecats.common.exception.BaseException;
import com.threecats.common.grpc.DriverMutationSignature;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.security.GeneralSecurityException;
import java.security.PublicKey;

@Component
class DriverMutationKeys {
    private final boolean requireSignature;
    private final PublicKey matchingKey;
    private final PublicKey tripKey;

    DriverMutationKeys(@Value("${driver.grpc.require-signed-idempotency:false}") boolean requireSignature,
                       @Value("${driver.grpc.matching-idempotency-public-key:}") String matchingKey,
                       @Value("${driver.grpc.trip-idempotency-public-key:}") String tripKey)
            throws GeneralSecurityException {
        this.requireSignature = requireSignature;
        this.matchingKey = matchingKey.isBlank() ? null : DriverMutationSignature.publicKey(matchingKey);
        this.tripKey = tripKey.isBlank() ? null : DriverMutationSignature.publicKey(tripKey);
        if (requireSignature && (this.matchingKey == null || this.tripKey == null)) {
            throw new IllegalStateException("Driver requires the Matching and Trip public signing keys");
        }
    }

    String operationId(String caller, String operation, String wireKey, String... fields) {
        if (!wireKey.startsWith(DriverMutationSignature.PREFIX)) {
            if (requireSignature) {
                throw forbidden();
            }
            return wireKey;
        }
        String[] parts = wireKey.length() <= 1024 ? wireKey.split("\\.", -1) : new String[0];
        if (parts.length != 3 || !DriverGrpcSecurity.validUuid(parts[1])) {
            throw forbidden();
        }
        PublicKey key = "matching-service".equals(caller) ? matchingKey
                : "trip-service".equals(caller) ? tripKey : null;
        try {
            if (key != null && DriverMutationSignature.verify(key, caller, operation, parts[1], parts[2], fields)) {
                return parts[1];
            }
        } catch (GeneralSecurityException | IllegalArgumentException ignored) {
            // Map malformed signatures and verification failures to the same status.
        }
        throw forbidden();
    }

    private static BaseException forbidden() {
        return new BaseException(403, "FORBIDDEN", "Invalid Driver mutation signature") {};
    }
}
