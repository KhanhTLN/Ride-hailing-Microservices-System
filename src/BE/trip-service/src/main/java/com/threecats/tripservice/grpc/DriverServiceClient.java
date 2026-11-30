package com.threecats.tripservice.grpc;
import com.ds03.contracts.common.v1.MutationContext;
import com.ds03.contracts.driver.v1.*;
import com.threecats.common.grpc.DriverMutationSignature;
import io.grpc.Status;
import lombok.RequiredArgsConstructor;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.GeneralSecurityException;
import java.util.concurrent.TimeUnit;
@Component @RequiredArgsConstructor
public class DriverServiceClient {
    private final DriverServiceGrpc.DriverServiceBlockingStub driverStub;
    @Value("${TRIP_DRIVER_IDEMPOTENCY_KEY_FILE:}")
    private String signingKeyFile = "";
    private DriverServiceGrpc.DriverServiceBlockingStub stub() { return driverStub.withDeadlineAfter(3,TimeUnit.SECONDS); }
    public Driver getDriver(String id) { return stub().getDriver(GetDriverRequest.newBuilder().setDriverId(id).build()); }
    public Reservation getReservation(String id) { return stub().getReservation(GetReservationRequest.newBuilder().setReservationId(id).build()); }
    public Reservation confirmReservation(String id,String trip,String key) {
        return stub().confirmReservation(ConfirmReservationRequest.newBuilder().setReservationId(id).setTripId(trip)
            .setMutation(MutationContext.newBuilder().setIdempotencyKey(signedKey("ConfirmReservation", key, id, trip))).build());
    }
    public Reservation releaseReservation(String id,String trip,String reason,String key) {
        return stub().releaseReservation(ReleaseReservationRequest.newBuilder().setReservationId(id).setTripId(trip).setReason(reason)
            .setMutation(MutationContext.newBuilder().setIdempotencyKey(signedKey("ReleaseReservation", key, id, trip, reason))).build());
    }

    private String signedKey(String operation, String id, String... fields) {
        if (signingKeyFile.isBlank()) {
            return id;
        }
        try {
            var key = DriverMutationSignature.privateKey(Files.readString(Path.of(signingKeyFile)));
            return DriverMutationSignature.sign(key, "trip-service", operation, id, fields);
        } catch (IOException | GeneralSecurityException | IllegalArgumentException ex) {
            throw Status.UNAVAILABLE.withDescription("Trip Driver mutation signing key is unavailable").asRuntimeException();
        }
    }
}
