package com.examguard.web;

import com.examguard.dto.CommonDtos.LivenessView;
import com.examguard.dto.CommonDtos.ReadinessView;
import com.examguard.judge.CodeRunnerClient;
import com.examguard.service.AnalysisClient;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import javax.sql.DataSource;
import java.sql.Connection;

@RestController
public class HealthController {

    private final DataSource dataSource;
    private final AnalysisClient analysisClient;
    private final CodeRunnerClient codeRunnerClient;

    public HealthController(DataSource dataSource, AnalysisClient analysisClient,
                            CodeRunnerClient codeRunnerClient) {
        this.dataSource = dataSource;
        this.analysisClient = analysisClient;
        this.codeRunnerClient = codeRunnerClient;
    }

    @GetMapping("/api/health")
    public LivenessView health() {
        return new LivenessView("UP");
    }

    @GetMapping("/api/ready")
    public ResponseEntity<ReadinessView> ready() {
        String database = "DOWN";
        try (Connection connection = dataSource.getConnection()) {
            if (connection.isValid(2)) {
                database = "UP";
            }
        } catch (Exception ignored) {
            // reported below
        }

        String analysis = analysisClient.isHealthy() ? "UP" : "DOWN";
        String runner = codeRunnerClient.isHealthy() ? "UP" : "DOWN";
        boolean ready = "UP".equals(database) && "UP".equals(analysis) && "UP".equals(runner);
        ReadinessView view = new ReadinessView(ready ? "UP" : "DEGRADED", database, analysis, runner);
        return ResponseEntity.status(ready ? HttpStatus.OK : HttpStatus.SERVICE_UNAVAILABLE).body(view);
    }
}
