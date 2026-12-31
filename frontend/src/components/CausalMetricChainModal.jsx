import { useMemo, useState } from 'react';
import {
  Box,
  Button,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  Grid,
  IconButton,
  LinearProgress,
  Stack,
  Tooltip,
  Typography,
} from '@mui/material';
import AccountTreeIcon from '@mui/icons-material/AccountTree';
import CloseIcon from '@mui/icons-material/Close';
import ContentCopyIcon from '@mui/icons-material/ContentCopy';
import InsightsIcon from '@mui/icons-material/Insights';
import RouterIcon from '@mui/icons-material/Router';
import SignalWifiStatusbar4BarIcon from '@mui/icons-material/SignalWifiStatusbar4Bar';
import SpeedIcon from '@mui/icons-material/Speed';
import TuneIcon from '@mui/icons-material/Tune';

import {
  buildCausalChain,
  buildPlainText,
  normalizeInterferenceLabel,
} from '../utils/causalChain';

const fmt = (value, suffix = '', digits = 1) => {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return 'N/A';
  return `${Number(value).toFixed(digits)}${suffix}`;
};

const actionLabel = (action) => (action || 'NONE').replace(/_/g, ' ');

const MetricTile = ({ icon, label, value, detail }) => (
  <Box
    sx={{
      border: '1px solid',
      borderColor: 'divider',
      borderRadius: 2,
      p: 1.5,
      minHeight: 106,
      bgcolor: 'background.paper',
    }}
  >
    <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 0.75 }}>
      <Box sx={{ color: 'primary.main', display: 'flex' }}>{icon}</Box>
      <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 700, textTransform: 'uppercase' }}>
        {label}
      </Typography>
    </Stack>
    <Typography variant="h6" sx={{ fontWeight: 800, lineHeight: 1.2 }}>
      {value}
    </Typography>
    {detail ? (
      <Typography variant="caption" color="text.secondary">
        {detail}
      </Typography>
    ) : null}
  </Box>
);

const ChainStep = ({ index, title, value, detail }) => (
  <Box
    sx={{
      display: 'grid',
      gridTemplateColumns: '34px 1fr',
      columnGap: 1.5,
      alignItems: 'start',
    }}
  >
    <Box
      sx={{
        width: 30,
        height: 30,
        borderRadius: '50%',
        bgcolor: 'primary.main',
        color: 'primary.contrastText',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        fontWeight: 800,
        fontSize: 13,
      }}
    >
      {index}
    </Box>
    <Box>
      <Typography variant="body2" sx={{ fontWeight: 800 }}>
        {title}
      </Typography>
      <Typography variant="body2">{value}</Typography>
      {detail ? (
        <Typography variant="caption" color="text.secondary">
          {detail}
        </Typography>
      ) : null}
    </Box>
  </Box>
);

const ImpactRow = ({ label, before, after, suffix = '', digits = 1 }) => (
  <Box sx={{ mb: 1.25 }}>
    <Stack direction="row" justifyContent="space-between" spacing={2}>
      <Typography variant="body2" color="text.secondary">
        {label}
      </Typography>
      <Typography variant="body2" sx={{ fontWeight: 800 }}>
        {fmt(before, suffix, digits)} to {fmt(after, suffix, digits)}
      </Typography>
    </Stack>
    {before !== null && before !== undefined && after !== null && after !== undefined ? (
      <LinearProgress
        variant="determinate"
        value={Math.max(0, Math.min(100, suffix === '%' ? after : Number(after)))}
        sx={{ mt: 0.75, height: 7, borderRadius: 8 }}
      />
    ) : null}
  </Box>
);

const CausalMetricChainModal = ({ open, onClose, telemetry, recommendation, apId }) => {
  const [copied, setCopied] = useState(false);
  const chain = useMemo(() => buildCausalChain(telemetry, recommendation), [telemetry, recommendation]);
  const reportText = useMemo(() => buildPlainText(chain, apId), [chain, apId]);

  if (!chain) {
    return (
      <Dialog open={open} onClose={onClose} maxWidth="sm" fullWidth>
        <DialogTitle>Causal Metric Chain</DialogTitle>
        <DialogContent>
          <Typography color="text.secondary">Telemetry is not available yet.</Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>Close</Button>
        </DialogActions>
      </Dialog>
    );
  }

  const { env, propagation, rf, network, qoe, rootCause, recommendation: rec, impact } = chain;
  const dominant = rootCause.dominant;
  const copyReport = async () => {
    try {
      await navigator.clipboard.writeText(reportText);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  return (
    <Dialog open={open} onClose={onClose} maxWidth="lg" fullWidth scroll="paper">
      <DialogTitle sx={{ pr: 7 }}>
        <Stack direction="row" spacing={1.5} alignItems="center">
          <AccountTreeIcon color="primary" />
          <Box>
            <Typography variant="h6" sx={{ fontWeight: 900 }}>
              Causal Metric Chain
            </Typography>
            <Typography variant="caption" color="text.secondary">
              {apId || telemetry?.ap_id || 'Selected AP'} | {telemetry?.scenario_name || 'Live scenario'}
            </Typography>
          </Box>
        </Stack>
        <Tooltip title="Close">
          <IconButton onClick={onClose} sx={{ position: 'absolute', right: 12, top: 12 }} aria-label="Close">
            <CloseIcon />
          </IconButton>
        </Tooltip>
      </DialogTitle>

      <DialogContent dividers>
        <Grid container spacing={2.5}>
          <Grid item xs={12}>
            <Box
              sx={{
                border: '1px solid',
                borderColor: 'divider',
                borderRadius: 2,
                p: 2,
                bgcolor: 'rgba(25, 118, 210, 0.06)',
              }}
            >
              <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} justifyContent="space-between">
                <Box>
                  <Typography variant="overline" color="primary" sx={{ fontWeight: 900 }}>
                    Dominant Root Cause
                  </Typography>
                  <Typography variant="h6" sx={{ fontWeight: 900 }}>
                    {dominant.label}
                  </Typography>
                  <Typography variant="body2" color="text.secondary">
                    {dominant.reason}
                  </Typography>
                </Box>
                <Chip
                  color={dominant.conf >= 0.8 ? 'primary' : 'default'}
                  label={`${Math.round(dominant.conf * 100)}% confidence`}
                  sx={{ alignSelf: { xs: 'flex-start', sm: 'center' }, fontWeight: 800 }}
                />
              </Stack>
            </Box>
          </Grid>

          <Grid item xs={12} md={3}>
            <MetricTile
              icon={<RouterIcon fontSize="small" />}
              label="Environment"
              value={`${fmt(env.distance, ' m')} from AP`}
              detail={`${env.clientCount ?? 'N/A'} clients | ${env.wallCount ?? 'N/A'} walls`}
            />
          </Grid>
          <Grid item xs={12} md={3}>
            <MetricTile
              icon={<SignalWifiStatusbar4BarIcon fontSize="small" />}
              label="RF Quality"
              value={`${fmt(rf.snr, ' dB')} SNR`}
              detail={`${fmt(rf.rssi, ' dBm')} RSSI | ${rf.snrQ.label}`}
            />
          </Grid>
          <Grid item xs={12} md={3}>
            <MetricTile
              icon={<SpeedIcon fontSize="small" />}
              label="Network"
              value={`${fmt(network.retryPct, '%')} retry`}
              detail={`${fmt(network.airtimePct, '%')} airtime | ${network.modulation}`}
            />
          </Grid>
          <Grid item xs={12} md={3}>
            <MetricTile
              icon={<InsightsIcon fontSize="small" />}
              label="QoE"
              value={`${fmt(qoe.qoeScore, '/100')}`}
              detail={qoe.qoeCategory || 'No category'}
            />
          </Grid>

          <Grid item xs={12} md={7}>
            <Typography variant="subtitle1" sx={{ fontWeight: 900, mb: 1.5 }}>
              Metric Flow
            </Typography>
            <Stack spacing={2}>
              <ChainStep
                index="1"
                title="Environment and Channel"
                value={`${normalizeInterferenceLabel(env.intType) || 'No active interference'} at ${fmt(env.freqMhz, ' MHz', 0)}`}
                detail={`Path loss ${fmt(propagation.pathLoss, ' dB')} | model RSSI ${fmt(propagation.modelRssi, ' dBm')}`}
              />
              <ChainStep
                index="2"
                title="RF Signal Quality"
                value={`${fmt(rf.rssi, ' dBm')} RSSI against ${fmt(rf.noiseFloor, ' dBm')} noise floor`}
                detail={`SNR classified as ${rf.snrQ.label}`}
              />
              <ChainStep
                index="3"
                title="MAC and PHY Pressure"
                value={`${fmt(network.retryPct, '%')} retries with ${fmt(network.airtimePct, '%')} airtime utilization`}
                detail={`Selected modulation: ${network.modulation}`}
              />
              <ChainStep
                index="4"
                title="User Experience"
                value={`QoE ${fmt(qoe.qoeScore, '/100')} (${qoe.qoeCategory || 'unknown'})`}
                detail={`Estimated latency ${fmt(qoe.latencyMs, ' ms', 0)} | throughput degradation ${fmt(qoe.thputDegPct, '%')}`}
              />
              <ChainStep
                index="5"
                title="RRM Action"
                value={actionLabel(rec.action)}
                detail={rec.recReason || 'No active recommendation reason returned.'}
              />
            </Stack>
          </Grid>

          <Grid item xs={12} md={5}>
            <Typography variant="subtitle1" sx={{ fontWeight: 900, mb: 1.5 }}>
              Root Cause Ranking
            </Typography>
            <Stack spacing={1.25} sx={{ mb: 2.5 }}>
              {rootCause.ranked.slice(0, 4).map((cause) => (
                <Box key={cause.label}>
                  <Stack direction="row" justifyContent="space-between" spacing={2}>
                    <Typography variant="body2" sx={{ fontWeight: 800 }}>
                      {cause.label}
                    </Typography>
                    <Typography variant="body2" color="text.secondary">
                      {Math.round(cause.conf * 100)}%
                    </Typography>
                  </Stack>
                  <LinearProgress
                    variant="determinate"
                    value={Math.round(cause.conf * 100)}
                    sx={{ mt: 0.5, height: 6, borderRadius: 8 }}
                  />
                  <Typography variant="caption" color="text.secondary">
                    {cause.reason}
                  </Typography>
                </Box>
              ))}
            </Stack>

            <Divider sx={{ my: 2 }} />

            <Typography variant="subtitle1" sx={{ fontWeight: 900, mb: 1.5 }}>
              Predicted Impact
            </Typography>
            <ImpactRow label="QoE" before={impact.qoeBefore} after={impact.qoeAfter} suffix="/100" />
            <ImpactRow label="SNR" before={impact.snrBefore} after={impact.snrAfter} suffix=" dB" />
            <ImpactRow label="Retry Rate" before={(impact.retryBefore ?? 0) * 100} after={(impact.retryAfter ?? 0) * 100} suffix="%" />

            <Divider sx={{ my: 2 }} />

            <Stack direction="row" spacing={1} alignItems="center">
              <TuneIcon color="primary" fontSize="small" />
              <Typography variant="body2" sx={{ fontWeight: 900 }}>
                {actionLabel(rec.action)}
              </Typography>
              <Chip size="small" label={`${Math.round((rec.confidence || 0) * 100)}%`} />
            </Stack>
            <Typography variant="caption" color="text.secondary">
              {rec.currentValue ? `Current ${rec.currentValue}` : 'Current value N/A'}
              {rec.recommendedValue ? ` | Recommended ${rec.recommendedValue}` : ''}
            </Typography>
          </Grid>
        </Grid>
      </DialogContent>

      <DialogActions sx={{ justifyContent: 'space-between', px: 3, py: 1.5 }}>
        <Typography variant="caption" color={copied ? 'success.main' : 'text.secondary'}>
          {copied ? 'Report copied' : 'Engineering report ready'}
        </Typography>
        <Stack direction="row" spacing={1}>
          <Button startIcon={<ContentCopyIcon />} onClick={copyReport} variant="outlined">
            Copy Report
          </Button>
          <Button onClick={onClose} variant="contained">
            Done
          </Button>
        </Stack>
      </DialogActions>
    </Dialog>
  );
};

export default CausalMetricChainModal;
