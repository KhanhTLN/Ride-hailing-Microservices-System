package com.threecats.tripservice.config;

import org.springframework.core.env.Environment;
import org.springframework.stereotype.Component;

import java.util.Map;

/** Shared by the explicit producer/consumer factories; Boot cannot configure them for us. */
@Component
public class KafkaClientSecurity {
    private final Environment environment;

    public KafkaClientSecurity(Environment environment) {
        this.environment = environment;
    }

    public void apply(Map<String, Object> properties) {
        String protocol = environment.getProperty("KAFKA_SECURITY_PROTOCOL", "PLAINTEXT");
        properties.put("security.protocol", protocol);
        String caFile = environment.getProperty("KAFKA_CA_FILE", "");
        if (!caFile.isBlank()) {
            properties.put("ssl.truststore.type", "PEM");
            properties.put("ssl.truststore.location", caFile);
        }
        if (protocol.startsWith("SASL_")) {
            String mechanism = environment.getProperty("KAFKA_SASL_MECHANISM", "SCRAM-SHA-512");
            if (!mechanism.equals("SCRAM-SHA-512") && !mechanism.equals("SCRAM-SHA-256")
                    && !mechanism.equals("PLAIN")) {
                throw new IllegalArgumentException("Unsupported KAFKA_SASL_MECHANISM");
            }
            String loginModule = mechanism.startsWith("SCRAM-")
                    ? "org.apache.kafka.common.security.scram.ScramLoginModule"
                    : "org.apache.kafka.common.security.plain.PlainLoginModule";
            properties.put("sasl.mechanism", mechanism);
            properties.put("sasl.jaas.config", loginModule + " required username=\""
                    + escape(environment.getRequiredProperty("KAFKA_SASL_USERNAME"))
                    + "\" password=\"" + escape(environment.getRequiredProperty("KAFKA_SASL_PASSWORD")) + "\";");
        }
    }

    private static String escape(String value) {
        return value.replace("\\", "\\\\").replace("\"", "\\\"");
    }
}
