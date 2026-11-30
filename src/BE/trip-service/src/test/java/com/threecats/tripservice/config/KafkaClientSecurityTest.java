package com.threecats.tripservice.config;

import org.junit.jupiter.api.Test;
import org.springframework.mock.env.MockEnvironment;

import java.util.HashMap;

import static org.junit.jupiter.api.Assertions.*;

class KafkaClientSecurityTest {
    @Test
    void composeKeepsPlaintextDefaults() {
        var properties = new HashMap<String, Object>();
        new KafkaClientSecurity(new MockEnvironment()).apply(properties);
        assertEquals("PLAINTEXT", properties.get("security.protocol"));
        assertFalse(properties.containsKey("sasl.jaas.config"));
    }

    @Test
    void strimziUsesPemTrustAndEscapesSecretInJaas() {
        var environment = new MockEnvironment()
                .withProperty("KAFKA_SECURITY_PROTOCOL", "SASL_SSL")
                .withProperty("KAFKA_CA_FILE", "/run/kafka-ca/ca.crt")
                .withProperty("KAFKA_SASL_USERNAME", "trip-kafka")
                .withProperty("KAFKA_SASL_PASSWORD", "quote\"and\\slash");
        var properties = new HashMap<String, Object>();
        new KafkaClientSecurity(environment).apply(properties);
        assertEquals("SASL_SSL", properties.get("security.protocol"));
        assertEquals("PEM", properties.get("ssl.truststore.type"));
        assertEquals("/run/kafka-ca/ca.crt", properties.get("ssl.truststore.location"));
        assertEquals("SCRAM-SHA-512", properties.get("sasl.mechanism"));
        assertEquals("org.apache.kafka.common.security.scram.ScramLoginModule required "
                + "username=\"trip-kafka\" password=\"quote\\\"and\\\\slash\";", properties.get("sasl.jaas.config"));
    }

    @Test
    void missingCredentialsFailAtStartup() {
        var environment = new MockEnvironment().withProperty("KAFKA_SECURITY_PROTOCOL", "SASL_SSL");
        assertThrows(IllegalStateException.class, () -> new KafkaClientSecurity(environment).apply(new HashMap<>()));
    }
}
