package com.examguard.judge;

import com.examguard.judge.CodeRunnerDtos.RunnerRequest;
import com.examguard.judge.CodeRunnerDtos.RunnerResponse;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Service;
import org.springframework.web.client.RestClient;

import java.time.Duration;

/** HTTP client for the sandboxed code runner. It holds no exam data beyond one submission. */
@Service
public class CodeRunnerClient {

    private final RestClient client;
    private final RestClient healthClient;
    private final String token;

    public CodeRunnerClient(
            @Value("${app.code-runner.base-url:http://localhost:8001}") String baseUrl,
            @Value("${app.code-runner.token:}") String token,
            @Value("${app.code-runner.connect-timeout-ms:3000}") long connectTimeoutMs,
            @Value("${app.code-runner.read-timeout-ms:90000}") long readTimeoutMs,
            @Value("${app.code-runner.health-timeout-ms:1000}") long healthTimeoutMs) {
        SimpleClientHttpRequestFactory factory = new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout(Duration.ofMillis(connectTimeoutMs));
        factory.setReadTimeout(Duration.ofMillis(readTimeoutMs));
        this.client = RestClient.builder()
                .baseUrl(baseUrl)
                .requestFactory(factory)
                .build();
        SimpleClientHttpRequestFactory healthFactory = new SimpleClientHttpRequestFactory();
        healthFactory.setConnectTimeout(Duration.ofMillis(healthTimeoutMs));
        healthFactory.setReadTimeout(Duration.ofMillis(healthTimeoutMs));
        this.healthClient = RestClient.builder()
                .baseUrl(baseUrl)
                .requestFactory(healthFactory)
                .build();
        this.token = token;
    }

    public boolean isHealthy() {
        try {
            HealthResponse health = healthClient.get()
                    .uri("/health")
                    .retrieve()
                    .body(HealthResponse.class);
            return health != null && "UP".equalsIgnoreCase(health.status());
        } catch (Exception ex) {
            return false;
        }
    }

    public RunnerResponse run(RunnerRequest request) {
        RestClient.RequestBodySpec spec = client.post()
                .uri("/run")
                .contentType(MediaType.APPLICATION_JSON);
        if (token != null && !token.isBlank()) {
            spec = spec.header("X-Runner-Token", token);
        }
        return spec.body(request)
                .retrieve()
                .body(RunnerResponse.class);
    }

    public record HealthResponse(String status) {
    }
}
