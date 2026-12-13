import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { IntegrityWarningDialog } from './IntegrityWarningDialog';

describe('IntegrityWarningDialog', () => {
  it('warns about automatic termination when the limit is enforced', () => {
    render(<IntegrityWarningDialog open strikeCount={1} maxStrikes={3} onResume={() => undefined} />);
    expect(screen.getByText(/Strike 1 of 3/)).toBeInTheDocument();
    expect(screen.getByText(/terminated automatically/)).toBeInTheDocument();
  });

  it('never mentions termination on a record-only exam', () => {
    render(
      <IntegrityWarningDialog
        open
        strikeCount={5}
        maxStrikes={3}
        terminateOnStrikes={false}
        onResume={() => undefined}
      />,
    );
    expect(screen.getByText(/Focus loss 5 was recorded/)).toBeInTheDocument();
    expect(screen.getByText(/does not end attempts on focus loss/)).toBeInTheDocument();
    expect(screen.queryByText(/terminated/)).not.toBeInTheDocument();
  });
});
