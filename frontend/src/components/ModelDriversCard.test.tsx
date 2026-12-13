import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ModelDriversCard } from './ModelDriversCard';

describe('ModelDriversCard', () => {
  it('renders nothing for rule-scored findings', () => {
    const { container } = render(<ModelDriversCard explanation={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('says when a learned score has no exact breakdown', () => {
    render(
      <ModelDriversCard explanation={{ method: 'UNAVAILABLE', reason: 'Retrain the model.' }} />,
    );
    expect(screen.getByTestId('model-drivers-unavailable')).toHaveTextContent('Retrain the model.');
    expect(screen.queryByTestId('model-drivers')).not.toBeInTheDocument();
  });

  it('orders signed drivers by magnitude and reports the cap separately', () => {
    render(
      <ModelDriversCard
        explanation={{
          method: 'EXACT_LOG_ODDS',
          baselineLogOdds: -1.2,
          logOdds: 1.1,
          modelProbability: 0.75,
          drivers: [
            { feature: 'timing', logOdds: 0.02, direction: 'neutral' },
            { feature: 'coverageWarning', logOdds: -0.9, direction: 'lowers' },
            { feature: 'lexical', logOdds: 2.4, direction: 'raises' },
          ],
          omittedFeatures: 2,
          policyCap: { applied: true, cap: 35 },
        }}
      />,
    );
    const rows = screen.getAllByTestId('model-driver');
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringContaining('+2.40'),
      expect.stringContaining('-0.90'),
      expect.stringContaining('0.02'),
    ]);
    expect(within(rows[0]!).getByText('Raises priority')).toBeInTheDocument();
    expect(within(rows[1]!).getByText('Lowers priority')).toBeInTheDocument();
    expect(screen.getByTestId('model-drivers-cap')).toHaveTextContent('35');
    expect(screen.getByText('2 smaller contribution(s) not shown.')).toBeInTheDocument();
  });
});
