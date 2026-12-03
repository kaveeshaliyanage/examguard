package com.examguard;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;

import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * Runs the Flyway schema and Hibernate validation against a real PostgreSQL instance.
 * Disabled unless TEST_PG_URL is set, so the default H2 test run stays dependency-free.
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.NONE)
@ActiveProfiles("postgres")
@EnabledIfEnvironmentVariable(named = "TEST_PG_URL", matches = ".+")
class PostgresSchemaTests {

    @Autowired
    private JdbcTemplate jdbc;

    @Test
    void flywayMigrationsMatchEntityMappings() {
        // Context startup runs Flyway and then ddl-auto: validate.
    }

    @Test
    void everyTableHasRowLevelSecurityEnabled() {
        List<String> tables = jdbc.queryForList("""
                SELECT c.relname FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = current_schema() AND c.relkind = 'r'
                """, String.class);
        List<String> withoutRls = jdbc.queryForList("""
                SELECT c.relname FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = current_schema() AND c.relkind = 'r' AND NOT c.relrowsecurity
                  AND c.relname <> 'flyway_schema_history'
                ORDER BY c.relname
                """, String.class);

        assertThat(tables).contains("app_user", "attempt", "identity_photo", "auth_session");
        assertThat(withoutRls)
                .as("Tables missing ENABLE ROW LEVEL SECURITY; add it in the migration that creates them")
                .isEmpty();
    }
}
