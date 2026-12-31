import { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  Grid,
  LinearProgress,
  Paper,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  Typography,
} from '@mui/material';
import RefreshIcon from '@mui/icons-material/Refresh';
import AutoAwesomeIcon from '@mui/icons-material/AutoAwesome';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { fetchClassifierMetrics, fetchSensingSchedule, retrainClassifier } from '../services/api';

const SensingClassifierPage = () => {
  const [schedule, setSchedule] = useState(null);
  const [metrics, setMetrics] = useState(null);
  const [loading, setLoading] = useState(true);
  const [retraining, setRetraining] = useState(false);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [schedRes, clfRes] = await Promise.all([
        fetchSensingSchedule(),
        fetchClassifierMetrics(),
      ]);
      setSchedule(schedRes);
      setMetrics(clfRes);
    } catch (err) {
      setError(err?.response?.data?.detail || err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const id = setTimeout(() => { load(); }, 0);
    return () => clearTimeout(id);
  }, [load]);

  const handleRetrain = async () => {
    setRetraining(true);
    setError(null);
    try {
      const updated = await retrainClassifier();
      setMetrics(updated);
    } catch (err) {
      setError(err?.response?.data?.detail || err.message);
    } finally {
      setRetraining(false);
    }
  };

  if (loading) return <Skeleton variant="rectangular" height={360} sx={{ borderRadius: 2 }} />;

  const airtimePct = schedule?.sensing_airtime_budget_percent ?? 0;
  const maxCell = metrics?.confusion_matrix
    ? Math.max(1, ...metrics.confusion_matrix.flat())
    : 1;
  const stressRows = metrics?.stress_test_summary || [];
  const stressPassed = stressRows.filter((s) => s.passed).length;

  return (
    <Box>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 3, flexWrap: 'wrap' }}>
        <Typography variant="h5" sx={{ fontWeight: 700 }}>
          Additional-Radio Sensing & Multi-Label Classifier (v{metrics?.model_version || '3.0.0'})
        </Typography>
        <Chip size="small" label={metrics?.multi_label_mode ? 'Multi-Label BCE + OOD Gate' : 'Single-Label'} color="secondary" variant="outlined" />
        <Box sx={{ flexGrow: 1 }} />
        <Button startIcon={<RefreshIcon />} variant="outlined" onClick={load}>
          Refresh
        </Button>
        <Button
          startIcon={<AutoAwesomeIcon />}
          variant="contained"
          onClick={handleRetrain}
          disabled={retraining}
        >
          {retraining ? 'Retraining...' : 'Retrain MLP'}
        </Button>
      </Box>

      {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}

      {/* Top KPI row */}
      <Grid container spacing={2.5} sx={{ mb: 3 }}>
        <Grid item xs={12} sm={6} md={2.4}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Typography variant="caption" color="text.secondary" fontWeight={700}>NEXT D-UCB1 CHANNEL</Typography>
              <Typography variant="h4" sx={{ fontWeight: 800, mt: 0.5 }}>Ch {schedule?.selected_channel ?? '—'}</Typography>
              <Typography variant="caption" color="text.secondary" display="block">
                Dwell: {schedule?.dwell_ms ?? 0} ms
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        <Grid item xs={12} sm={6} md={2.4}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Typography variant="caption" color="text.secondary" fontWeight={700}>MEASURED AIRTIME</Typography>
              <Typography variant="h4" sx={{ fontWeight: 800, mt: 0.5, color: airtimePct < 2 ? 'success.main' : 'error.main' }}>
                {airtimePct.toFixed(3)}%
              </Typography>
              <LinearProgress
                variant="determinate"
                value={Math.min(100, (airtimePct / 2.0) * 100)}
                color={airtimePct < 2 ? 'success' : 'error'}
                sx={{ mt: 1, height: 6, borderRadius: 3 }}
              />
              <Typography variant="caption" color="text.secondary">SLA &lt; 2.0%</Typography>
            </CardContent>
          </Card>
        </Grid>
        <Grid item xs={12} sm={6} md={2.4}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Typography variant="caption" color="text.secondary" fontWeight={700}>MACRO-F1 / SUBSET ACC</Typography>
              <Typography variant="h4" sx={{ fontWeight: 800, mt: 0.5, color: 'success.main' }}>
                {metrics ? `${(metrics.macro_f1 * 100).toFixed(1)}%` : '—'}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                Subset: {metrics ? `${((metrics.subset_accuracy ?? metrics.accuracy) * 100).toFixed(1)}%` : '—'} · Micro: {metrics ? `${((metrics.micro_f1 ?? 0) * 100).toFixed(1)}%` : '—'}
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        <Grid item xs={12} sm={6} md={2.4}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Typography variant="caption" color="text.secondary" fontWeight={700}>CLEAN FPR / ECE</Typography>
              <Typography variant="h4" sx={{ fontWeight: 800, mt: 0.5, color: (metrics?.clean_fpr ?? 1) <= 0.05 ? 'success.main' : 'warning.main' }}>
                {metrics ? `${((metrics.clean_fpr ?? 0) * 100).toFixed(1)}%` : '—'}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                Class-Wise ECE: {metrics?.ece?.toFixed(4) ?? '—'}
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        <Grid item xs={12} sm={6} md={2.4}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Typography variant="caption" color="text.secondary" fontWeight={700}>FOOTPRINT / LATENCY</Typography>
              <Typography variant="h4" sx={{ fontWeight: 800, mt: 0.5 }}>
                {((metrics?.memory_bytes ?? 0) / 1024).toFixed(1)} KB
              </Typography>
              <Typography variant="caption" color="text.secondary">
                {metrics?.cpu_budget_ms?.toFixed(4)} ms/sample · {metrics?.feature_dim}-D
              </Typography>
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {/* D-UCB1 Bar Chart */}
      <Card sx={{ mb: 3 }}>
        <CardContent>
          <Typography variant="h6" sx={{ fontWeight: 700, mb: 2 }}>
            Discounted-UCB1 Channel Pulls & Mean Interference Reward
          </Typography>
          <ResponsiveContainer width="100%" height={240}>
            <BarChart data={schedule?.arm_stats || []}>
              <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
              <XAxis dataKey="channel" tickFormatter={(v) => `Ch ${v}`} />
              <YAxis yAxisId="left" orientation="left" />
              <YAxis yAxisId="right" orientation="right" domain={[0, 1]} />
              <Tooltip />
              <Bar yAxisId="left" dataKey="pulls" fill="#3b82f6" name="Scan Pulls" radius={[4, 4, 0, 0]} />
              <Bar yAxisId="right" dataKey="mean_reward" fill="#f59e0b" name="Discounted Reward" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </CardContent>
      </Card>

      {/* Confusion matrix + Per-class metrics */}
      <Grid container spacing={2.5} sx={{ mb: 3 }}>
        <Grid item xs={12} md={6}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Typography variant="h6" sx={{ fontWeight: 700, mb: 1 }}>
                Confusion Matrix (Single-Label Subset)
              </Typography>
              <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 2 }}>
                Split: {JSON.stringify(metrics?.split_counts || {})} · OOD Threshold (Mahalanobis): {metrics?.ood_threshold?.toFixed(2)}
              </Typography>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell sx={{ fontWeight: 700 }}>True \ Pred</TableCell>
                    {(metrics?.labels || []).map((l) => (
                      <TableCell key={l} align="center" sx={{ fontWeight: 700, textTransform: 'capitalize' }}>{l}</TableCell>
                    ))}
                  </TableRow>
                </TableHead>
                <TableBody>
                  {(metrics?.confusion_matrix || []).map((row, ri) => (
                    <TableRow key={ri}>
                      <TableCell sx={{ fontWeight: 700, textTransform: 'capitalize' }}>{metrics.labels[ri]}</TableCell>
                      {row.map((val, ci) => {
                        const alpha = val > 0 ? 0.18 + 0.72 * (val / maxCell) : 0.03;
                        const bg = ri === ci ? `rgba(34, 197, 94, ${alpha})` : `rgba(239, 68, 68, ${alpha})`;
                        return (
                          <TableCell key={ci} align="center" sx={{ bgcolor: bg, fontWeight: val > 0 ? 700 : 400, fontFamily: 'monospace' }}>
                            {val}
                          </TableCell>
                        );
                      })}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </Grid>

        <Grid item xs={12} md={6}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Typography variant="h6" sx={{ fontWeight: 700, mb: 2 }}>
                Per-Class Precision, Recall, F1 & Calibrated Threshold
              </Typography>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell sx={{ fontWeight: 700 }}>Class</TableCell>
                    <TableCell align="right" sx={{ fontWeight: 700 }}>Prec</TableCell>
                    <TableCell align="right" sx={{ fontWeight: 700 }}>Rec</TableCell>
                    <TableCell align="right" sx={{ fontWeight: 700 }}>F1</TableCell>
                    <TableCell align="right" sx={{ fontWeight: 700 }}>Thr</TableCell>
                    <TableCell align="right" sx={{ fontWeight: 700 }}>T</TableCell>
                    <TableCell align="right" sx={{ fontWeight: 700 }}>Sup</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {Object.entries(metrics?.per_class || {}).map(([label, stats], idx) => (
                    <TableRow key={label}>
                      <TableCell sx={{ fontWeight: 600, textTransform: 'capitalize' }}>{label}</TableCell>
                      <TableCell align="right" sx={{ fontFamily: 'monospace' }}>{(stats.precision * 100).toFixed(1)}%</TableCell>
                      <TableCell align="right" sx={{ fontFamily: 'monospace' }}>{(stats.recall * 100).toFixed(1)}%</TableCell>
                      <TableCell align="right" sx={{ fontFamily: 'monospace', fontWeight: 700 }}>{(stats.f1 * 100).toFixed(1)}%</TableCell>
                      <TableCell align="right" sx={{ fontFamily: 'monospace' }}>{stats.threshold?.toFixed(2) ?? '0.50'}</TableCell>
                      <TableCell align="right" sx={{ fontFamily: 'monospace' }}>{metrics?.temperature?.[idx]?.toFixed(2) ?? '1.00'}</TableCell>
                      <TableCell align="right" sx={{ fontFamily: 'monospace' }}>{stats.support}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              <Paper variant="outlined" sx={{ p: 1.5, mt: 2 }}>
                <Typography variant="caption" color="text.secondary">
                  Vector temperature scaling (`T`) is fit strictly on validation BCE. Metrics are measured on a synthetic held-out multi-label set across 20/40/80 MHz sweeps; field IQ captures are still required before live AP deployment.
                </Typography>
              </Paper>
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {/* OOD & Multi-Emitter Stress-Test Scorecard */}
      {stressRows.length > 0 && (
        <Card>
          <CardContent>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 2 }}>
              <Typography variant="h6" sx={{ fontWeight: 700 }}>
                Multi-Emitter, Cross-Bandwidth & OOD Stress-Test Scorecard
              </Typography>
              <Chip
                size="small"
                label={`${stressPassed}/${stressRows.length} passed (>=80%)`}
                color={stressPassed === stressRows.length ? 'success' : 'warning'}
              />
            </Box>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell sx={{ fontWeight: 700 }}>Stress Scenario</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Expected</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Top Prediction</TableCell>
                  <TableCell align="right" sx={{ fontWeight: 700 }}>Pass Rate</TableCell>
                  <TableCell align="right" sx={{ fontWeight: 700 }}>Mean Conf</TableCell>
                  <TableCell align="center" sx={{ fontWeight: 700 }}>Status</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {stressRows.map((row) => (
                  <TableRow key={row.scenario}>
                    <TableCell sx={{ fontWeight: 600 }}>{row.scenario}</TableCell>
                    <TableCell sx={{ fontFamily: 'monospace', fontSize: '0.78rem' }}>{row.expected}</TableCell>
                    <TableCell sx={{ fontFamily: 'monospace', fontSize: '0.78rem' }}>{row.top_prediction}</TableCell>
                    <TableCell align="right" sx={{ fontFamily: 'monospace' }}>{(row.pass_rate * 100).toFixed(1)}%</TableCell>
                    <TableCell align="right" sx={{ fontFamily: 'monospace' }}>{row.mean_confidence.toFixed(2)}</TableCell>
                    <TableCell align="center">
                      <Chip size="small" label={row.passed ? 'PASS' : 'FAIL'} color={row.passed ? 'success' : 'error'} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}
    </Box>
  );
};

export default SensingClassifierPage;
