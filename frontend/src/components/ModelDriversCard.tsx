import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Card from '@mui/material/Card';
import CardContent from '@mui/material/CardContent';
import Chip from '@mui/material/Chip';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import type { ModelDriver, ModelExplanation } from '../api/types';
import { humanize } from '../lib/format';

const directionColor: Record<ModelDriver['direction'], 'error' | 'success' | 'default'> = {
  raises: 'error',
  lowers: 'success',
  neutral: 'default',
};

const directionLabel: Record<ModelDriver['direction'], string> = {
  raises: 'Raises priority',
  lowers: 'Lowers priority',
  neutral: 'Little effect',
};

/**
 * Learned-model drivers for one finding. Rule-scored findings have no explanation and render
 * nothing: their evidence weights already describe the rule policy. A learned score without an
 * exact breakdown says so instead of borrowing rule weights as if they were model reasons.
 */
export function ModelDriversCard({ explanation }: { explanation?: ModelExplanation | null }) {
  if (!explanation) {
    return null;
  }
  if (explanation.method !== 'EXACT_LOG_ODDS') {
    return (
      <Alert severity="info" variant="outlined" data-testid="model-drivers-unavailable">
        A learned model set this priority, but its score cannot be broken down exactly into
        feature contributions. {explanation.reason}
      </Alert>
    );
  }
  const drivers = [...explanation.drivers].sort(
    (left, right) => Math.abs(right.logOdds) - Math.abs(left.logOdds),
  );
  const largest = Math.max(...drivers.map((driver) => Math.abs(driver.logOdds)), 1e-9);
  const cap = explanation.policyCap;

  return (
    <Card variant="outlined" data-testid="model-drivers">
      <CardContent>
        <Stack spacing={1.5}>
          <Typography variant="subtitle1">Model drivers</Typography>
          <Typography variant="body2" color="text.secondary">
            How each feature moved the learned model&apos;s score, in log-odds relative to a
            typical training value. Drivers explain the review ranking, not misconduct.
          </Typography>
          <Stack spacing={1} component="ul" sx={{ listStyle: 'none', p: 0, m: 0 }}>
            {drivers.map((driver) => (
              <Box component="li" key={driver.feature} data-testid="model-driver">
                <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
                  <Typography variant="body2" sx={{ minWidth: 160 }}>
                    {humanize(driver.feature)}
                  </Typography>
                  <Chip
                    size="small"
                    variant="outlined"
                    color={directionColor[driver.direction]}
                    label={directionLabel[driver.direction]}
                  />
                  <Typography variant="caption" color="text.secondary">
                    {driver.logOdds > 0 ? '+' : ''}
                    {driver.logOdds.toFixed(2)}
                  </Typography>
                </Stack>
                <Box
                  aria-hidden
                  sx={{
                    mt: 0.5,
                    height: 6,
                    borderRadius: 1,
                    bgcolor: driver.direction === 'lowers' ? 'success.light' : 'error.light',
                    opacity: driver.direction === 'neutral' ? 0.3 : 0.8,
                    width: `${Math.max(2, (Math.abs(driver.logOdds) / largest) * 100)}%`,
                  }}
                />
              </Box>
            ))}
          </Stack>
          {explanation.omittedFeatures ? (
            <Typography variant="caption" color="text.secondary">
              {explanation.omittedFeatures} smaller contribution(s) not shown.
            </Typography>
          ) : null}
          <Typography variant="caption" color="text.secondary">
            Model score before policy caps: {(explanation.modelProbability * 100).toFixed(1)}/100.
          </Typography>
          {cap?.applied ? (
            <Alert severity="warning" variant="outlined" data-testid="model-drivers-cap">
              A policy cap limited the review priority to {cap.cap}. The drivers explain the model
              score before the cap; the cap reflects incomplete evidence, not a feature.
            </Alert>
          ) : null}
        </Stack>
      </CardContent>
    </Card>
  );
}
