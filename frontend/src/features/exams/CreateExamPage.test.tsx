import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { writeStaffSession } from '../../auth/storage';
import { renderRoute } from '../../test/render';
import { CreateExamPage } from './CreateExamPage';

describe('CreateExamPage duration limits', () => {
  it('rejects a duration above the backend maximum of 600 minutes', async () => {
    writeStaffSession({
      token: 'staff-token',
      user: { id: 2, email: 'lee@example.edu', displayName: 'Lee Lecturer', role: 'LECTURER' },
    });
    renderRoute(<CreateExamPage />, { path: '/exams/new', initialEntry: '/exams/new' });

    const duration = screen.getByRole('spinbutton', { name: 'Duration (minutes)' });
    expect(duration).toHaveAttribute('max', '600');
    fireEvent.change(duration, { target: { value: '601' } });
    fireEvent.change(screen.getByRole('textbox', { name: /Exam code/ }), {
      target: { value: 'LONG-601' },
    });
    fireEvent.change(screen.getByRole('textbox', { name: /^Title/ }), {
      target: { value: 'Duration validation' },
    });
    fireEvent.change(screen.getByRole('textbox', { name: 'Prompt' }), {
      target: { value: 'Explain the configured time limit.' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Create exam' }));

    expect(await screen.findByText('Duration must be between 5 and 600 minutes.')).toBeInTheDocument();
  });
});
