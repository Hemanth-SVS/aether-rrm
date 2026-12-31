import { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  FormControlLabel,
  Grid,
  Paper,
  Slider,
  Switch,
  Typography,
} from '@mui/material';
import PlayCircleIcon from '@mui/icons-material/PlayCircle';
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import {
  fetchExperimentsAB,
  fetchJob,
  fetchPolicies,
  fetchPolicy,
  runReplay,
  toggleExperimentsAB,
} from '../services/api';

const ExperimentsReplayPage = () => {
  const [ab, setAb] = useState(null);
  const [fraction, setFraction] = useState(0.5);
  const [replayHours, setReplayHours] = useState(6);
  const [replayResult, setReplayResult] = useState(null);
  const [jobState, setJobState] = useState(null);
  const [policies, setPolicies] = useState([]);
  const [selectedPolicy, setSelectedPolicy] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      const [abRes, polRes] = await Promise.all([fetchExperimentsAB(), fetchPolicies()]);
      setAb(abRes);
      setFraction(abRes?.treatment_fraction ?? 0.5);
      setPolicies(polRes?.policies || []);
      if (polRes?.policies?.length && !selectedPolicy) {
        const detail = await fetchPolicy(polRes.policies[0].name);
        setSelectedPolicy(detail);
      }
    } catch (err) {
      setError(err?.response?.data?.detail || err.message);
    }
  }, [selectedPolicy]);

  useEffect(() => {
    const id = setTimeout(() => { load(); }, 0);
    return () => clearTimeout(id);
  }, [load]);

  const handleToggleAB = async (enabled, newFraction = fraction) => {
    try {
      await toggleExperimentsAB(enabled, newFraction);
      const updated = await fetchExperimentsAB();
      setAb(updated);
    } catch (err) {
      setError(err?.response?.data?.detail || err.message);
    }
  };

  const handleLaunchReplay = async () => {
    setError(null);
    setReplayResult(null);
    try {
      const res = await runReplay({
        hours: replayHours,
        apply_policy: true,
        num_aps: 3,
        seed: 42,
        async_job: true,
      });
      if (res.job_id) {
        setJobState({ job_id: res.job_id, status: res.status });
        const timer = setInterval(async () => {
          try {
            const j = await fetchJob(res.job_id);
            setJobState(j);
            if (j.status === 'completed') {
              clearInterval(timer);
              setReplayResult(j.result?.summary || null);
            } else if (j.status === 'failed') {
              clearInterval(timer);
              setError(j.error || 'Replay job failed');
            }
          } catch (e) {
            clearInterval(timer);
            setError(e.message);
          }
        }, 1500);
      } else if (res.summary) {
        setReplayResult(res.summary);
      }
    } catch (err) {
      setError(err?.response?.data?.detail || err.message);
    }
  };

  const handlePickPolicy = async (name) => {
    try {
      const d = await fetchPolicy(name);
      setSelectedPolicy(d);
    } catch (err) {
      setError(err.message);
    }
  };

  const cmpData = replayResult
    ? [
        { metric: 'Avg QoE', Baseline: replayResult.baseline.avg_qoe, 'RRM-Plus': replayResult.with_policy.avg_qoe },
        { metric: 'P95 Retry %', Baseline: +(replayResult.baseline.p95_retry_rate * 100).toFixed(1), 'RRM-Plus': +(replayResult.with_policy.p95_retry_rate * 100).toFixed(1) },
        { metric: 'Steer Accept %', Baseline: +(replayResult.baseline.steering_acceptance_rate * 100).toFixed(1), 'RRM-Plus': +(replayResult.with_policy.steering_acceptance_rate * 100).toFixed(1) },
        { metric: 'Avg Mbps', Baseline: replayResult.baseline.avg_throughput_mbps, 'RRM-Plus': replayResult.with_policy.avg_throughput_mbps },
      ]
    : [];

  return (
    <Box>
      <Typography variant="h5" sx={{ fontWeight: 700, mb: 3 }}>
        A/B Experiments, Counterfactual Replay & Policy Templates
      </Typography>
      {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}

      <Grid container spacing={3} sx={{ mb: 3 }}>
        {/* A/B card */}
        <Grid item xs={12} md={6}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Typography variant="h6" sx={{ fontWeight: 700, mb: 1.5 }}>
                Pilot A/B Experiment ({ab?.experiment_id || 'pilot-floor-01'})
              </Typography>
              <FormControlLabel
                control={<Switch checked={Boolean(ab?.enabled)} onChange={(e) => handleToggleAB(e.target.checked)} />}
                label={ab?.enabled ? 'Experiment Active (Control APs Blocked from Commits)' : 'Experiment Disabled'}
              />
              <Box sx={{ mt: 1, mb: 2 }}>
                <Typography variant="caption">Treatment Fraction: {Math.round(fraction * 100)}%</Typography>
                <Slider
                  value={fraction}
                  min={0}
                  max={1}
                  step={0.1}
                  onChange={(_, v) => setFraction(v)}
                  onChangeCommitted={(_, v) => handleToggleAB(Boolean(ab?.enabled), v)}
                />
              </Box>
              {ab?.metrics_comparison && (
                <Paper variant="outlined" sx={{ p: 2 }}>
                  <Typography variant="body2" sx={{ mb: 1 }}>
                    Control: <strong>{ab.metrics_comparison.control.avg_qoe}</strong> QoE ({ab.metrics_comparison.control.samples} samples) ·
                    Treatment: <strong>{ab.metrics_comparison.treatment.avg_qoe}</strong> QoE ({ab.metrics_comparison.treatment.samples} samples)
                  </Typography>
                  <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                    <Chip size="small" label={`Uplift: ${ab.metrics_comparison.uplift_avg_qoe >= 0 ? '+' : ''}${ab.metrics_comparison.uplift_avg_qoe} QoE`} color="primary" />
                    <Chip
                      size="small"
                      label={
                        ab.metrics_comparison.statistics?.qoe_diff_ci95
                          ? `95% CI: [${ab.metrics_comparison.statistics.qoe_diff_ci95.join(', ')}]`
                          : '95% CI: insufficient samples'
                      }
                      variant="outlined"
                    />
                    {ab.metrics_comparison.statistics?.welch_t_test?.p_value != null && (
                      <Chip
                        size="small"
                        label={`Welch p=${ab.metrics_comparison.statistics.welch_t_test.p_value}`}
                        color={ab.metrics_comparison.statistics.welch_t_test.significant_at_05 ? 'success' : 'default'}
                      />
                    )}
                  </Box>
                </Paper>
              )}
            </CardContent>
          </Card>
        </Grid>

        {/* Replay runner */}
        <Grid item xs={12} md={6}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Typography variant="h6" sx={{ fontWeight: 700, mb: 1.5 }}>
                True Dual-Twin Counterfactual Replay (Async Job)
              </Typography>
              <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 1.5 }}>
                Duration: {replayHours} hours (identical seed, client layout & floor geometry across both twins)
              </Typography>
              <Slider value={replayHours} min={2} max={48} step={2} onChange={(_, v) => setReplayHours(v)} />
              <Button
                variant="contained"
                startIcon={<PlayCircleIcon />}
                onClick={handleLaunchReplay}
                disabled={jobState?.status === 'queued' || jobState?.status === 'running'}
                sx={{ mt: 1 }}
              >
                {jobState?.status === 'running' || jobState?.status === 'queued'
                  ? `Running ${jobState.job_id}...`
                  : 'Launch Background Replay'}
              </Button>
              {jobState && (
                <Chip
                  size="small"
                  label={`${jobState.job_id}: ${jobState.status}`}
                  color={jobState.status === 'completed' ? 'success' : jobState.status === 'failed' ? 'error' : 'info'}
                  sx={{ ml: 2 }}
                />
              )}
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {replayResult && (
        <Card sx={{ mb: 3 }}>
          <CardContent>
            <Typography variant="h6" sx={{ fontWeight: 700, mb: 1 }}>
              Replay Result ({replayResult.duration_hours}h · {replayResult.steps} steps · measured sensing {replayResult.operations?.measured_sensing_airtime_percent}%)
            </Typography>
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={cmpData}>
                <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                <XAxis dataKey="metric" />
                <YAxis />
                <Tooltip />
                <Legend />
                <Bar dataKey="Baseline" fill="#94a3b8" radius={[4, 4, 0, 0]} />
                <Bar dataKey="RRM-Plus" fill="#22c55e" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
            <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mt: 2 }}>
              {Object.entries(replayResult.slo_attainment || {}).map(([k, ok]) => (
                <Chip key={k} size="small" label={`${k}: ${ok ? 'PASS' : 'FAIL'}`} color={ok ? 'success' : 'warning'} />
              ))}
            </Box>
          </CardContent>
        </Card>
      )}

      {/* YAML policy viewer */}
      <Card>
        <CardContent>
          <Typography variant="h6" sx={{ fontWeight: 700, mb: 1.5 }}>
            Validated Exportable Policy Templates (PyYAML + Pydantic v2)
          </Typography>
          <Box sx={{ display: 'flex', gap: 1, mb: 2, flexWrap: 'wrap' }}>
            {policies.map((p) => (
              <Button
                key={p.name}
                size="small"
                variant={selectedPolicy?.name === p.name ? 'contained' : 'outlined'}
                onClick={() => handlePickPolicy(p.name)}
              >
                {p.name}.{p.format}
              </Button>
            ))}
          </Box>
          {selectedPolicy && (
            <Paper sx={{ p: 2, bgcolor: '#0f172a', color: '#e2e8f0', overflowX: 'auto', fontFamily: 'monospace', fontSize: '0.8rem' }}>
              <pre style={{ margin: 0 }}>{JSON.stringify(selectedPolicy.content, null, 2)}</pre>
            </Paper>
          )}
        </CardContent>
      </Card>
    </Box>
  );
};

export default ExperimentsReplayPage;
