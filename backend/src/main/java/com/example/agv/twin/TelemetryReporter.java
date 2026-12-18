package com.example.agv.twin;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.web.client.RestTemplateBuilder;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestTemplate;
import java.net.URI;
import java.time.Duration;

/** Optional outbound adapter. The receiving service supplies its URL and token. */
@Component
@EnableScheduling
@ConditionalOnProperty(name="yuetu.report.url")
public class TelemetryReporter {
    private static final Logger log = LoggerFactory.getLogger(TelemetryReporter.class);
    private final RestTemplate http;
    private final TunnelState tunnel;
    private final URI endpoint;
    private final HttpHeaders headers = new HttpHeaders();
    private boolean sentActive;

    public TelemetryReporter(TunnelState tunnel, RestTemplateBuilder builder,
                             @Value("${yuetu.report.url}") URI endpoint,
                             @Value("${yuetu.report.token:}") String token) {
        if (!"https".equals(endpoint.getScheme()) && !("http".equals(endpoint.getScheme())
                && "127.0.0.1".equals(endpoint.getHost()))) {
            throw new IllegalArgumentException("Use HTTPS or a local test receiver");
        }
        this.tunnel = tunnel;
        this.endpoint = endpoint;
        if (!token.isBlank()) headers.setBearerAuth(token);
        http = builder.setConnectTimeout(Duration.ofSeconds(2)).setReadTimeout(Duration.ofSeconds(3)).build();
    }

    @Scheduled(fixedDelayString="${yuetu.report.interval:3000}")
    public void publish() {
        try {
            var snapshot = tunnel.read();
            if (!snapshot.active() && !sentActive) return;
            http.postForEntity(endpoint, new HttpEntity<>(snapshot, headers), Void.class);
            sentActive = snapshot.active();
        } catch (RuntimeException ex) {
            log.warn("遥测上报失败，等待下次采样 ({})", ex.getClass().getSimpleName());
        }
    }
}
