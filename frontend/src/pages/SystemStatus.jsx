import { useCallback, useEffect, useState } from 'react';
import {
  Box,
  Card,
  CardContent,
  Chip,
  Grid,
  Paper,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  Typography,
} from '@mui/material';
import ShieldIcon from '@mui/icons-material/Shield';
import { useHealthStatus } from '../hooks/useHealthStatus';
import { fetchClientView, fetchFleetMetrics, fetchJobs, fetchLoopStatus } from '../services/api';

const SystemStatus = () => {
  const { data: healthData } = useHealthStatus();
  const [clientViews, setClientViews] = useState([]);
  const [metrics, setMetrics] = useState(null);
  const [loops, setLoops] = useState(null);
  const [jobs, setJobs] = useState([]);

  const loadExtras = useCallback(async () => {
    try {
      const [cv, m, l, j] = await Promise.all([
        fetchClientView(),
        fetchFleetMetrics(),
        fetchLoopStatus(),
        fetchJobs(10),
      ]);
      setClientViews(cv || []);
      setMetrics(m);
      setLoops(l);
      setJobs(j || []);
    } catch {
      // ignore transient errors in background poll
    }
  }, []);

  useEffect(() => {
    const startId = setTimeout(() => { loadExtras(); }, 0);
    const t = setInterval(loadExtras, 8000);
    return () => {
      clearTimeout(startId);
      clearInterval(t);
    };
  }, [loadExtras]);

  return (
    <Box>
      <Typography variant="h5" sx={{ fontWeight: 700, mb: 3 }}>
        Client View (802.11k/v), Fleet Health & Multi-Timescale Loops
      </Typography>

      {/* Fleet Appendix A KPIs */}
      <Grid container spacing={2.5} sx={{ mb: 3 }}>
        <Grid item xs={6} md={3}>
          <Card><CardContent>
            <Typography variant="caption" color="text.secondary" fontWeight={700}>FLEET AVG QOE</Typography>
            <Typography variant="h4" fontWeight={800}>{metrics?.fleet?.avg_qoe ?? '—'}</Typography>
          </CardContent></Card>
        </Grid>
        <Grid item xs={6} md={3}>
          <Card><CardContent>
            <Typography variant="caption" color="text.secondary" fontWeight={700}>P95 RETRY RATE</Typography>
            <Typography variant="h4" fontWeight={800}>
              {metrics?.fleet?.p95_retry_rate != null ? `${(metrics.fleet.p95_retry_rate * 100).toFixed(1)}%` : '—'}
            </Typography>
          </CardContent></Card>
        </Grid>
        <Grid item xs={6} md={3}>
          <Card><CardContent>
            <Typography variant="caption" color="text.secondary" fontWeight={700}>EDGE MEDIAN MBPS</Typography>
            <Typography variant="h4" fontWeight={800}>{metrics?.fleet?.edge_client_median_throughput_mbps ?? '—'}</Typography>
          </CardContent></Card>
        </Grid>
        <Grid item xs={6} md={3}>
          <Card><CardContent>
            <Typography variant="caption" color="text.secondary" fontWeight={700}>SENSING AIRTIME</Typography>
            <Typography variant="h4" fontWeight={800} color="success.main">
              {metrics?.fleet?.sensing_airtime_cost_percent != null ? `${metrics.fleet.sensing_airtime_cost_percent.toFixed(3)}%` : '—'}
            </Typography>
          </CardContent></Card>
        </Grid>
      </Grid>

      {/* Fleet Table */}
      <Card sx={{ mb: 3 }}>
        <CardContent>
          <Typography variant="h6" sx={{ fontWeight: 700, mb: 1.5 }}>
            AP Fleet & A/B Arm Status
          </Typography>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell sx={{ fontWeight: 700 }}>AP ID</TableCell>
                <TableCell sx={{ fontWeight: 700 }}>Role / Domain</TableCell>
                <TableCell sx={{ fontWeight: 700 }}>Radio</TableCell>
                <TableCell sx={{ fontWeight: 700 }}>Clients</TableCell>
                <TableCell sx={{ fontWeight: 700 }}>A/B Arm</TableCell>
                <TableCell sx={{ fontWeight: 700 }}>Status</TableCell>
                <TableCell sx={{ fontWeight: 700 }}>Recent Rec</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {(healthData || []).map((ap) => (
                <TableRow key={ap.ap_id}>
                  <TableCell sx={{ fontWeight: 700 }}>{ap.ap_id}</TableCell>
                  <TableCell>{ap.ssid_role || 'default'} / {ap.rf_domain || 'floor-1'}</TableCell>
                  <TableCell sx={{ fontFamily: 'monospace' }}>
                    Ch {ap.channel} · {ap.channel_width || 40}MHz · {ap.tx_power ?? 18}dBm
                  </TableCell>
                  <TableCell>{ap.client_count}</TableCell>
                  <TableCell>
                    <Chip size="small" label={ap.ab_arm || 'treatment'} color={ap.ab_arm === 'treatment' ? 'primary' : 'default'} variant="outlined" />
                  </TableCell>
                  <TableCell>
                    <Chip size="small" label={ap.status} color={ap.status === 'Healthy' ? 'success' : ap.status === 'Warning' ? 'warning' : 'error'} />
                  </TableCell>
                  <TableCell sx={{ fontSize: '0.78rem' }}>{ap.recent_recommendation}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      {/* Client-View Cards */}
      <Typography variant="h6" sx={{ fontWeight: 700, mb: 1.5 }}>
        802.11k/v Client-View & Passive Inference
      </Typography>
      <Grid container spacing={2} sx={{ mb: 3 }}>
        {clientViews.map((cv) => (
          <Grid item xs={12} md={4} key={cv.ap_id}>
            <Card sx={{ height: '100%' }}>
              <CardContent>
                <Box sx={{ display: 'flex', alignItems: 'center', mb: 1 }}>
                  <Typography variant="subtitle1" fontWeight={700}>{cv.ap_id}</Typography>
                  <Chip size="small" icon={<ShieldIcon />} label="No PII" color="success" variant="outlined" sx={{ ml: 'auto' }} />
                </Box>
                <Typography variant="body2">
                  BSS-TM Accept: <strong>{Math.round((cv.steering?.bss_tm_acceptance_rate ?? 0) * 100)}%</strong> ·
                  Coarse RTT Bin: <strong>{cv.rtt_bin_m || '—'}</strong>
                </Typography>
                <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 0.5 }}>
                  TCP/QUIC RTT Proxy: {cv.passive_inference?.estimated_tcp_quic_rtt_ms ?? '—'} ms ·
                  Retry Asymmetry: {cv.passive_inference?.retry_asymmetry}
                </Typography>
                <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 1, fontWeight: 600 }}>
                  Top 802.11k Neighbors:
                </Typography>
                {(cv.neighbor_rankings || []).slice(0, 2).map((nb) => (
                  <Chip key={nb.ap_id} size="small" label={`${nb.ap_id} (Ch ${nb.channel}, ${nb.score})`} sx={{ mr: 0.5, mt: 0.5 }} />
                ))}
              </CardContent>
            </Card>
          </Grid>
        ))}
      </Grid>

      {/* Loops & Jobs */}
      <Grid container spacing={2.5}>
        <Grid item xs={12} md={6}>
          <Paper sx={{ p: 2.5 }}>
            <Typography variant="subtitle1" fontWeight={700} sx={{ mb: 1 }}>Multi-Timescale Control Loop</Typography>
            <Typography variant="body2" sx={{ fontFamily: 'monospace' }}>
              Tick: #{loops?.sim_tick ?? 0} · Sensing Airtime: {loops?.measured_sensing_airtime_percent ?? 0}%
            </Typography>
            <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 0.5 }}>
              Fast Loop: {loops?.fast_loop_last_run || 'pending'}
            </Typography>
            <Typography variant="caption" color="text.secondary" component="div">
              Event Loop: {loops?.event_loop_last_run || 'none triggered'}
            </Typography>
          </Paper>
        </Grid>
        <Grid item xs={12} md={6}>
          <Paper sx={{ p: 2.5 }}>
            <Typography variant="subtitle1" fontWeight={700} sx={{ mb: 1 }}>Background Job Queue ({jobs.length})</Typography>
            {jobs.length === 0 ? (
              <Typography variant="caption" color="text.secondary">No background replay/BO jobs submitted yet.</Typography>
            ) : (
              jobs.slice(0, 4).map((j) => (
                <Box key={j.job_id} sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.5 }}>
                  <Typography variant="caption" sx={{ fontFamily: 'monospace' }}>{j.job_id}</Typography>
                  <Typography variant="caption">{j.job_type}</Typography>
                  <Chip size="small" label={j.status} color={j.status === 'completed' ? 'success' : j.status === 'failed' ? 'error' : 'info'} sx={{ ml: 'auto' }} />
                </Box>
              ))
            )}
          </Paper>
        </Grid>
      </Grid>
    </Box>
  );
};

export default SystemStatus;
