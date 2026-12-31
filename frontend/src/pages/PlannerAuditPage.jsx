import { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Grid,
  Paper,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  Typography,
} from '@mui/material';
import CheckCircleIcon from '@mui/icons-material/CheckCircle';
import CancelIcon from '@mui/icons-material/Cancel';
import UndoIcon from '@mui/icons-material/Undo';
import PlayArrowIcon from '@mui/icons-material/PlayArrow';
import RefreshIcon from '@mui/icons-material/Refresh';
import VerifiedUserIcon from '@mui/icons-material/VerifiedUser';
import { commitPlan, fetchAuditHistory, fetchPlannerProposals, rollbackPlan } from '../services/api';

const PlannerAuditPage = () => {
  const [proposals, setProposals] = useState([]);
  const [audit, setAudit] = useState(null);
  const [feedback, setFeedback] = useState(null);
  const [confirmCommit, setConfirmCommit] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [pRes, aRes] = await Promise.all([
        fetchPlannerProposals(null, 15),
        fetchAuditHistory(30),
      ]);
      setProposals(pRes || []);
      setAudit(aRes);
    } catch (err) {
      setFeedback({ severity: 'error', text: err?.response?.data?.detail || err.message });
    }
  }, []);

  useEffect(() => {
    const id = setTimeout(() => { load(); }, 0);
    return () => clearTimeout(id);
  }, [load]);

  const executeCommit = async (proposal, dryRun) => {
    setBusy(true);
    setFeedback(null);
    try {
      const res = await commitPlan({
        proposal_id: proposal.proposal_id,
        ap_id: proposal.ap_id,
        action: proposal.action,
        recommended_value: proposal.recommended_value,
        operator: 'dashboard-operator',
        dry_run: dryRun,
      });
      setFeedback({
        severity: res.status.includes('blocked') ? 'warning' : 'success',
        text: `[${res.status}] ${res.message} (token: ${res.rollback_token})`,
      });
      setConfirmCommit(null);
      await load();
    } catch (err) {
      setFeedback({ severity: 'error', text: err?.response?.data?.detail || err.message });
    } finally {
      setBusy(false);
    }
  };

  const handleRollback = async (token) => {
    setBusy(true);
    setFeedback(null);
    try {
      const res = await rollbackPlan({ rollback_token: token, operator: 'dashboard-operator' });
      setFeedback({ severity: 'info', text: `${res.message} (new token: ${res.rollback_token})` });
      await load();
    } catch (err) {
      setFeedback({ severity: 'error', text: err?.response?.data?.detail || err.message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Box>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 3, flexWrap: 'wrap' }}>
        <Typography variant="h5" sx={{ fontWeight: 700 }}>
          Safe-Change Planner & Tamper-Evident Audit Log
        </Typography>
        <Box sx={{ flexGrow: 1 }} />
        <Button startIcon={<RefreshIcon />} variant="outlined" onClick={load}>
          Refresh
        </Button>
      </Box>

      {feedback && (
        <Alert severity={feedback.severity} onClose={() => setFeedback(null)} sx={{ mb: 2 }}>
          {feedback.text}
        </Alert>
      )}

      {/* Hash-chain integrity banner */}
      {audit && (
        <Alert
          icon={<VerifiedUserIcon />}
          severity={audit.chain_valid ? 'success' : 'error'}
          sx={{ mb: 3, fontWeight: 600 }}
        >
          SHA-256 Audit Chain: {audit.chain_valid ? 'VALID' : `BROKEN at entry #${audit.broken_entry_id}`} — {audit.detail}
        </Alert>
      )}

      {/* Proposals */}
      <Typography variant="h6" sx={{ fontWeight: 700, mb: 1.5 }}>
        Ranked Change Proposals
      </Typography>
      <Grid container spacing={2} sx={{ mb: 4 }}>
        {proposals.length === 0 ? (
          <Grid item xs={12}>
            <Paper sx={{ p: 3, textAlign: 'center' }}>
              <Typography color="text.secondary">No proposals available yet. Wait for a simulator tick.</Typography>
            </Paper>
          </Grid>
        ) : (
          proposals.slice(0, 6).map((p) => (
            <Grid item xs={12} md={6} key={p.proposal_id}>
              <Card sx={{ height: '100%' }}>
                <CardContent>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                    <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>{p.ap_id}</Typography>
                    <Chip size="small" label={p.action} color="primary" />
                    <Chip
                      size="small"
                      label={p.status}
                      color={p.status === 'ready' ? 'success' : 'warning'}
                      sx={{ ml: 'auto' }}
                    />
                  </Box>
                  <Typography variant="body2" sx={{ fontFamily: 'monospace', mb: 1 }}>
                    {p.current_value} → <strong>{p.recommended_value}</strong> (conf {(p.confidence * 100).toFixed(0)}%)
                  </Typography>
                  <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 1.5 }}>
                    {p.reason}
                  </Typography>

                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.75, mb: 2 }}>
                    {(p.guardrails || []).map((g) => (
                      <Chip
                        key={g.name}
                        size="small"
                        icon={g.passed ? <CheckCircleIcon /> : <CancelIcon />}
                        label={g.name}
                        color={g.passed ? 'success' : 'error'}
                        variant="outlined"
                        title={g.detail}
                      />
                    ))}
                  </Box>

                  <Stack direction="row" spacing={1}>
                    <Button size="small" variant="outlined" disabled={busy} onClick={() => executeCommit(p, true)}>
                      Dry Run
                    </Button>
                    <Button
                      size="small"
                      variant="contained"
                      startIcon={<PlayArrowIcon />}
                      disabled={busy || p.action === 'NONE'}
                      onClick={() => setConfirmCommit(p)}
                    >
                      Commit (Twin)
                    </Button>
                  </Stack>
                </CardContent>
              </Card>
            </Grid>
          ))
        )}
      </Grid>

      {/* Audit table */}
      <Card>
        <CardContent>
          <Typography variant="h6" sx={{ fontWeight: 700, mb: 2 }}>
            Chained Audit History
          </Typography>
          <Box sx={{ overflowX: 'auto' }}>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell sx={{ fontWeight: 700 }}>ID</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>AP</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Action</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Delta</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Status</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Operator</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Hash (prefix)</TableCell>
                  <TableCell align="right" sx={{ fontWeight: 700 }}>Action</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {(audit?.entries || []).map((row) => (
                  <TableRow key={row.id}>
                    <TableCell sx={{ fontFamily: 'monospace' }}>#{row.id}</TableCell>
                    <TableCell>{row.ap_id}</TableCell>
                    <TableCell>{row.action}</TableCell>
                    <TableCell sx={{ fontFamily: 'monospace' }}>
                      {row.current_value} → {row.recommended_value}
                    </TableCell>
                    <TableCell>
                      <Chip
                        size="small"
                        label={row.status}
                        color={
                          row.status === 'committed'
                            ? 'success'
                            : row.status === 'rolled_back'
                              ? 'info'
                              : row.status.includes('blocked')
                                ? 'error'
                                : 'default'
                        }
                      />
                    </TableCell>
                    <TableCell>{row.operator}</TableCell>
                    <TableCell sx={{ fontFamily: 'monospace', fontSize: '0.72rem' }}>
                      {row.entry_hash ? row.entry_hash.slice(0, 12) : 'legacy'}
                    </TableCell>
                    <TableCell align="right">
                      {row.status === 'committed' && !row.rolled_back_by_token ? (
                        <Button
                          size="small"
                          color="warning"
                          startIcon={<UndoIcon />}
                          disabled={busy}
                          onClick={() => handleRollback(row.rollback_token)}
                        >
                          Rollback
                        </Button>
                      ) : row.rolled_back_by_token ? (
                        <Chip size="small" label="Reverted" variant="outlined" />
                      ) : (
                        '—'
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Box>
        </CardContent>
      </Card>

      <Dialog open={Boolean(confirmCommit)} onClose={() => setConfirmCommit(null)}>
        <DialogTitle>Confirm Closed-Loop AP Mutation</DialogTitle>
        <DialogContent>
          <Typography variant="body2">
            Apply <strong>{confirmCommit?.action}</strong> ({confirmCommit?.current_value} →{' '}
            <strong>{confirmCommit?.recommended_value}</strong>) on <strong>{confirmCommit?.ap_id}</strong>?
            This mutates the running digital twin AP state, records a SHA-256 chained audit row, and is
            monitored by the automatic rollback watchdog.
          </Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfirmCommit(null)}>Cancel</Button>
          <Button variant="contained" onClick={() => executeCommit(confirmCommit, false)} disabled={busy}>
            Confirm Commit
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
};

export default PlannerAuditPage;
