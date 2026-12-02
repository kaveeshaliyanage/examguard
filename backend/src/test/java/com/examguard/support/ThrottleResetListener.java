package com.examguard.support;

import org.springframework.context.ApplicationContext;
import org.springframework.core.Ordered;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.TestContext;
import org.springframework.test.context.TestExecutionListener;

import javax.sql.DataSource;

/**
 * Tests share one Spring context and every MockMvc call arrives from 127.0.0.1, so the database-backed
 * auth throttle would otherwise carry failure counts from one test into the next. Each test starts with
 * an empty throttle; tests that exercise throttling still trip it within their own method.
 */
public class ThrottleResetListener implements TestExecutionListener, Ordered {

    @Override
    public void beforeTestMethod(TestContext testContext) {
        if (!testContext.hasApplicationContext()) {
            return;
        }
        ApplicationContext context = testContext.getApplicationContext();
        if (context.getBeanNamesForType(DataSource.class).length == 0) {
            return;
        }
        new JdbcTemplate(context.getBean(DataSource.class)).update("DELETE FROM auth_throttle");
    }

    @Override
    public int getOrder() {
        return 5000;
    }
}
