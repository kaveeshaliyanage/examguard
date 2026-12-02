import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogContentText from '@mui/material/DialogContentText';
import DialogTitle from '@mui/material/DialogTitle';
import Paper from '@mui/material/Paper';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { ApiError } from '../../api/client';
import { useDeleteExamPhotos } from '../../api/staffQueries';
import { useToast } from '../../components/ToastProvider';

/** Explains how identity photos are kept and lets the exam owner delete them all early. */
export function IdentityPhotoPrivacyCard({ examId, canManage }: { examId: number; canManage: boolean }) {
  const deleteAll = useDeleteExamPhotos(examId);
  const { showToast } = useToast();
  const [confirming, setConfirming] = useState(false);

  const confirm = () =>
    deleteAll.mutate(undefined, {
      onSuccess: ({ deleted }) => {
        setConfirming(false);
        showToast(
          deleted === 0 ? 'No identity photos were stored for this exam.' : `Deleted ${deleted} identity photo(s).`,
          { severity: 'success' },
        );
      },
      onError: (caught) =>
        showToast(caught instanceof ApiError ? caught.message : 'The photos could not be deleted.', {
          severity: 'error',
        }),
    });

  return (
    <Paper variant="outlined" sx={{ p: 3 }}>
      <Typography variant="h6" gutterBottom>
        Identity photos
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: canManage ? 2 : 0 }}>
        Photos from the pre-exam checks are stored encrypted and deleted automatically after the
        retention period (90 days by default). Check results and grades are not affected by deleting them.
      </Typography>
      {canManage ? (
        <Button color="warning" variant="outlined" onClick={() => setConfirming(true)}>
          Delete all identity photos now
        </Button>
      ) : null}
      <Dialog open={confirming} onClose={() => setConfirming(false)} aria-labelledby="delete-photos-title">
        <DialogTitle id="delete-photos-title">Delete every identity photo for this exam?</DialogTitle>
        <DialogContent>
          <DialogContentText>
            This permanently removes the photo for every attempt. It cannot be undone. The deletion is
            recorded in the audit trail.
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfirming(false)}>Cancel</Button>
          <Button color="warning" variant="contained" onClick={confirm} disabled={deleteAll.isPending}>
            Delete all photos
          </Button>
        </DialogActions>
      </Dialog>
    </Paper>
  );
}
