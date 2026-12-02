import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogContentText from '@mui/material/DialogContentText';
import DialogTitle from '@mui/material/DialogTitle';
import Paper from '@mui/material/Paper';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError } from '../../api/client';
import { useEraseExam } from '../../api/staffQueries';
import type { ExamDetail } from '../../api/types';
import { useToast } from '../../components/ToastProvider';

/** Owner-only, irreversible erasure of an exam and every record collected for it. */
export function EraseExamCard({ exam }: { exam: ExamDetail }) {
  const erase = useEraseExam(exam.id);
  const navigate = useNavigate();
  const { showToast } = useToast();
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState('');
  const [error, setError] = useState<string | null>(null);
  const isOpen = exam.status === 'OPEN';

  const close = () => {
    setOpen(false);
    setTyped('');
    setError(null);
  };

  const confirm = () => {
    setError(null);
    erase.mutate(typed.trim(), {
      onSuccess: (result) => {
        showToast(`Exam ${result.examCode} and all of its data were erased.`, { severity: 'success', duration: 8000 });
        navigate('/exams', { replace: true });
      },
      onError: (caught) => setError(caught instanceof ApiError ? caught.message : 'The exam could not be erased.'),
    });
  };

  return (
    <Paper variant="outlined" sx={{ p: 3, borderColor: 'error.main' }}>
      <Typography variant="h6" gutterBottom color="error">
        Danger zone
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Erasing removes the exam with its questions, candidates, attempts, answers, grades, activity,
        identity photos, findings, review decisions and audit trail. Only a single record that the exam was
        erased is kept. This cannot be undone; export any reports you need first.
      </Typography>
      {isOpen ? (
        <Alert severity="info" sx={{ mb: 2 }}>
          Close the exam before erasing it.
        </Alert>
      ) : null}
      <Button color="error" variant="outlined" disabled={isOpen} onClick={() => setOpen(true)}>
        Erase exam and all data
      </Button>
      <Dialog open={open} onClose={close} aria-labelledby="erase-exam-title" maxWidth="xs" fullWidth>
        <DialogTitle id="erase-exam-title">Erase {exam.code} permanently?</DialogTitle>
        <DialogContent>
          <DialogContentText sx={{ mb: 2 }}>
            Every record for “{exam.title}” will be deleted. Type the exam code <strong>{exam.code}</strong> to
            confirm.
          </DialogContentText>
          {error ? (
            <Alert severity="error" sx={{ mb: 2 }}>
              {error}
            </Alert>
          ) : null}
          <TextField
            label="Exam code"
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            autoComplete="off"
            fullWidth
            autoFocus
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={close}>Cancel</Button>
          <Button
            color="error"
            variant="contained"
            onClick={confirm}
            disabled={typed.trim() !== exam.code || erase.isPending}
          >
            {erase.isPending ? 'Erasing…' : 'Erase permanently'}
          </Button>
        </DialogActions>
      </Dialog>
    </Paper>
  );
}
