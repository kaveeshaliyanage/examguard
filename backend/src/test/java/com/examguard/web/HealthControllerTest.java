package com.examguard.web;

import com.examguard.dto.CommonDtos.LivenessView;
import com.examguard.dto.CommonDtos.ReadinessView;
import com.examguard.judge.CodeRunnerClient;
import com.examguard.service.AnalysisClient;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;

import javax.sql.DataSource;
import java.sql.Connection;
import java.sql.SQLException;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class HealthControllerTest {

    @Mock
    private DataSource dataSource;
    @Mock
    private Connection connection;
    @Mock
    private AnalysisClient analysisClient;
    @Mock
    private CodeRunnerClient codeRunnerClient;
    @InjectMocks
    private HealthController controller;

    private void dependenciesUp() throws SQLException {
        when(dataSource.getConnection()).thenReturn(connection);
        when(connection.isValid(2)).thenReturn(true);
        when(analysisClient.isHealthy()).thenReturn(true);
        when(codeRunnerClient.isHealthy()).thenReturn(true);
    }

    @Test
    void livenessDoesNotTouchDependencies() {
        LivenessView health = controller.health();

        assertThat(health.status()).isEqualTo("UP");
        verifyNoInteractions(dataSource, connection, analysisClient, codeRunnerClient);
    }

    @Test
    void readinessSucceedsWhenEveryRequiredDependencyIsUp() throws SQLException {
        dependenciesUp();

        ResponseEntity<ReadinessView> response = controller.ready();

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(response.getBody()).isEqualTo(new ReadinessView("UP", "UP", "UP", "UP"));
    }

    @Test
    void readinessFailsWhenTheDatabaseIsUnavailable() throws SQLException {
        when(dataSource.getConnection()).thenThrow(new SQLException("unavailable"));
        when(analysisClient.isHealthy()).thenReturn(true);
        when(codeRunnerClient.isHealthy()).thenReturn(true);

        ResponseEntity<ReadinessView> response = controller.ready();

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.SERVICE_UNAVAILABLE);
        assertThat(response.getBody()).isEqualTo(new ReadinessView("DEGRADED", "DOWN", "UP", "UP"));
    }

    @Test
    void readinessFailsWhenAnalysisIsUnavailable() throws SQLException {
        dependenciesUp();
        when(analysisClient.isHealthy()).thenReturn(false);

        ResponseEntity<ReadinessView> response = controller.ready();

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.SERVICE_UNAVAILABLE);
        assertThat(response.getBody()).isEqualTo(new ReadinessView("DEGRADED", "UP", "DOWN", "UP"));
    }

    @Test
    void readinessFailsWhenTheRunnerIsUnavailable() throws SQLException {
        dependenciesUp();
        when(codeRunnerClient.isHealthy()).thenReturn(false);

        ResponseEntity<ReadinessView> response = controller.ready();

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.SERVICE_UNAVAILABLE);
        assertThat(response.getBody()).isEqualTo(new ReadinessView("DEGRADED", "UP", "UP", "DOWN"));
    }
}
