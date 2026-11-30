package com.threecats.driverservice.grpc;

import com.threecats.common.exception.BaseException;
import com.threecats.common.grpc.DriverMutationSignature;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.util.Base64;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class DriverMutationKeysTest {
    private static final String MATCHING = "matching-service";
    private static final String TRIP = "trip-service";
    private static final String RELEASE = "ReleaseReservation";
    private static KeyPair matching;
    private static KeyPair trip;

    @BeforeAll
    static void generateKeys() throws Exception {
        var generator = KeyPairGenerator.getInstance("RSA");
        generator.initialize(2048);
        matching = generator.generateKeyPair();
        trip = generator.generateKeyPair();
    }

    @Test
    void reSigningOrUpgradingARequestPreservesItsDatabaseLookupKey() throws Exception {
        var id = UUID.randomUUID().toString();
        String first = DriverMutationSignature.sign(matching.getPrivate(), MATCHING, RELEASE, id, "reservation", "trip", "reason");
        String retry = DriverMutationSignature.sign(matching.getPrivate(), MATCHING, RELEASE, id, "reservation", "trip", "reason");
        var strict = verifier(true);
        assertNotEquals(first, retry);
        assertEquals(id, strict.operationId(MATCHING, RELEASE, first, "reservation", "trip", "reason"));
        assertEquals(id, strict.operationId(MATCHING, RELEASE, retry, "reservation", "trip", "reason"));
        assertEquals(id, verifier(false).operationId(MATCHING, RELEASE, id));
        assertThrows(BaseException.class, () -> strict.operationId(MATCHING, RELEASE, id));
    }

    @Test
    void signatureIsBoundToCallerOperationAndRequestFields() throws Exception {
        var id = UUID.randomUUID().toString();
        var wireKey = DriverMutationSignature.sign(trip.getPrivate(), TRIP, RELEASE, id, "reservation", "trip", "Lý do\n1");
        var verifier = verifier(true);
        assertEquals(id, verifier.operationId(TRIP, RELEASE, wireKey, "reservation", "trip", "Lý do\n1"));
        assertThrows(BaseException.class, () -> verifier.operationId(MATCHING, RELEASE, wireKey, "reservation", "trip", "Lý do\n1"));
        assertThrows(BaseException.class, () -> verifier.operationId(TRIP, "ConfirmReservation", wireKey, "reservation", "trip", "Lý do\n1"));
        assertThrows(BaseException.class, () -> verifier.operationId(TRIP, RELEASE, wireKey, "reservation", "trip", "different"));
        assertThrows(BaseException.class, () -> verifier(false).operationId(TRIP, RELEASE, "rsa-v1." + id + ".%"));
    }

    private static DriverMutationKeys verifier(boolean required) throws Exception {
        var base64 = Base64.getEncoder();
        return new DriverMutationKeys(required, base64.encodeToString(matching.getPublic().getEncoded()),
                base64.encodeToString(trip.getPublic().getEncoded()));
    }
}
