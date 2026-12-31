import { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  FormControl,
  Grid,
  InputLabel,
  MenuItem,
  Select,
  Slider,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  Typography,
} from '@mui/material';
import TuneIcon from '@mui/icons-material/Tune';
import RefreshIcon from '@mui/icons-material/Refresh';
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { fetchOptimizerBO, fetchPlannerGlobal } from '../services/api';

const SCENARIOS = [
  'Neighbor AP Congestion',
  'Normal Office',
  'Microwave Burst',
  'Bluetooth Storm',
  'Crowded Conference Room',
  'Weak Signal Corner',
];

const InterferenceGraphSvg = ({ assignments, edges }) => {
  const apIds = Object.keys(assignments || {});
  if (!apIds.length) return null;
  const cx = 180;
  const cy = 125;
  const r = 82;
  const coords = {};
  apIds.forEach((id, idx) => {
    const angle = (idx / apIds.length) * 2 * Math.PI - Math.PI / 2;
    coords[id] = { x: cx + r * Math.cos(angle), y: cy + r * Math.sin(angle) };
  });

  return (
    <svg width="100%" viewBox="0 0 360 265" style={{ background: 'rgba(148,163,184,0.06)', borderRadius: 10 }}>
      {(edges || []).map((e, i) => {
        const a = coords[e.source];
        const b = coords[e.target];
        if (!a || !b) return null;
        const mx = (a.x + b.x) / 2;
        const my = (a.y + b.y) / 2;
        return (
          <g key={i}>
            <line
              x1={a.x}
              y1={a.y}
              x2={b.x}
              y2={b.y}
              stroke={e.overlapping_before ? '#f87171' : '#94a3b8'}
              strokeWidth={Math.max(2, e.coupling * 5)}
              strokeDasharray={e.overlapping_before ? '6 4' : undefined}
            />
            <rect x={mx - 18} y={my - 9} width={36} height={18} rx={4} fill="#0f172a" stroke="#475569" strokeWidth={0.8} />
            <text
              x={mx}
              y={my + 3.5}
              textAnchor="middle"
              fontSize="10"
              fontWeight="700"
              fill="#f1f5f9"
            >
              {e.coupling.toFixed(2)}
            </text>
          </g>
        );
      })}
      {apIds.map((id) => {
        const isTop = coords[id].y < cy;
        const labelY = isTop ? coords[id].y - 31 : coords[id].y + 40;
        return (
          <g key={id}>
            <circle cx={coords[id].x} cy={coords[id].y} r={24} fill="#2563eb" stroke="#93c5fd" strokeWidth={1.5} />
            <text x={coords[id].x} y={coords[id].y + 4} textAnchor="middle" fill="#ffffff" fontSize="10.5" fontWeight="700">
              Ch {assignments[id]}
            </text>
            <text x={coords[id].x} y={labelY} textAnchor="middle" fill="#e2e8f0" fontSize="10.5" fontWeight="600">
              {id}
            </text>
          </g>
        );
      })}
    </svg>
  );
};

const OptimizationPage = () => {
  const [iterations, setIterations] = useState(10);
  const [scenario, setScenario] = useState('Neighbor AP Congestion');
  const [maxWidth, setMaxWidth] = useState(80);
  const [boResult, setBoResult] = useState(null);
  const [globalPlan, setGlobalPlan] = useState(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState(null);

  const loadGraph = useCallback(async () => {
    try {
      const g = await fetchPlannerGlobal();
      setGlobalPlan(g);
    } catch (err) {
      setError(err?.response?.data?.detail || err.message);
    }
  }, []);

  useEffect(() => {
    const id = setTimeout(() => { loadGraph(); }, 0);
    return () => clearTimeout(id);
  }, [loadGraph]);

  const handleRunBO = async () => {
    setRunning(true);
    setError(null);
    try {
      const res = await fetchOptimizerBO({
        iterations,
        channel: 36,
        scenario_name: scenario,
        max_width_mhz: maxWidth,
        use_simulator: true,
      });
      setBoResult(res);
    } catch (err) {
      setError(err?.response?.data?.detail || err.message);
    } finally {
      setRunning(false);
    }
  };

  const chartData = (boResult?.history || []).map((item, idx) => ({
    step: idx + 1,
    objective: item.objective,
    acquisition: item.acquisition,
  }));

  return (
    <Box>
      <Typography variant="h5" sx={{ fontWeight: 700, mb: 3 }}>
        Bayesian Optimization & Spatial Graph Coloring Planner
      </Typography>
      {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}

      <Grid container spacing={3}>
        {/* Bayesian Optimizer */}
        <Grid item xs={12} md={7}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Typography variant="h6" sx={{ fontWeight: 700, mb: 2 }}>
                GP + Expected Improvement (Real Physics Simulator)
              </Typography>
              <Grid container spacing={2} alignItems="center" sx={{ mb: 2 }}>
                <Grid item xs={12} sm={5}>
                  <FormControl fullWidth size="small">
                    <InputLabel>Scenario</InputLabel>
                    <Select value={scenario} label="Scenario" onChange={(e) => setScenario(e.target.value)}>
                      {SCENARIOS.map((s) => <MenuItem key={s} value={s}>{s}</MenuItem>)}
                    </Select>
                  </FormControl>
                </Grid>
                <Grid item xs={6} sm={3}>
                  <FormControl fullWidth size="small">
                    <InputLabel>Role Max Width</InputLabel>
                    <Select value={maxWidth} label="Role Max Width" onChange={(e) => setMaxWidth(Number(e.target.value))}>
                      {[20, 40, 80].map((w) => <MenuItem key={w} value={w}>{w} MHz</MenuItem>)}
                    </Select>
                  </FormControl>
                </Grid>
                <Grid item xs={6} sm={4}>
                  <Typography variant="caption">Iterations: {iterations}</Typography>
                  <Slider value={iterations} min={6} max={24} step={2} onChange={(_, v) => setIterations(v)} />
                </Grid>
              </Grid>

              <Button variant="contained" startIcon={<TuneIcon />} onClick={handleRunBO} disabled={running} sx={{ mb: 2 }}>
                {running ? 'Running GP-BO...' : 'Run Bayesian Optimization'}
              </Button>

              {boResult && (
                <>
                  <Box sx={{ display: 'flex', gap: 1.5, flexWrap: 'wrap', mb: 2 }}>
                    <Chip label={`Width: ${boResult.best_parameters.channel_width_mhz} MHz`} color="primary" />
                    <Chip label={`TX Power: ${boResult.best_parameters.tx_power_dbm} dBm`} color="primary" />
                    <Chip label={`OBSS-PD: ${boResult.best_parameters.obss_pd_dbm} dBm`} color="primary" />
                    <Chip label={`Best Score: ${boResult.best_objective.toFixed(2)}`} color="success" />
                  </Box>
                  <ResponsiveContainer width="100%" height={240}>
                    <LineChart data={chartData}>
                      <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                      <XAxis dataKey="step" />
                      <YAxis />
                      <Tooltip />
                      <Line type="monotone" dataKey="objective" stroke="#2563eb" strokeWidth={2.5} name="Simulator QoE Score" />
                    </LineChart>
                  </ResponsiveContainer>
                </>
              )}
            </CardContent>
          </Card>
        </Grid>

        {/* Global Graph Planner */}
        <Grid item xs={12} md={5}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Box sx={{ display: 'flex', alignItems: 'center', mb: 1.5 }}>
                <Typography variant="h6" sx={{ fontWeight: 700 }}>
                  Slow-Loop Channel Plan
                </Typography>
                <Button size="small" startIcon={<RefreshIcon />} sx={{ ml: 'auto' }} onClick={loadGraph}>
                  Recompute
                </Button>
              </Box>
              {globalPlan && (
                <>
                  <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mb: 2 }}>
                    <Chip size="small" label={`Conflicts before: ${globalPlan.conflicts_before}`} color={globalPlan.conflicts_before > 0 ? 'error' : 'success'} />
                    <Chip size="small" label={`After: ${globalPlan.conflicts_after}`} color="success" />
                    <Chip size="small" label={`Resolved: ${globalPlan.conflicts_resolved}`} variant="outlined" />
                  </Box>
                  <InterferenceGraphSvg assignments={globalPlan.assignments} edges={globalPlan.edges} />
                  <Table size="small" sx={{ mt: 2 }}>
                    <TableHead>
                      <TableRow>
                        <TableCell sx={{ fontWeight: 700 }}>AP</TableCell>
                        <TableCell sx={{ fontWeight: 700 }}>Ch</TableCell>
                        <TableCell sx={{ fontWeight: 700 }}>Reason</TableCell>
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {Object.entries(globalPlan.assignments || {}).map(([ap, ch]) => (
                        <TableRow key={ap}>
                          <TableCell sx={{ fontWeight: 600 }}>{ap}</TableCell>
                          <TableCell sx={{ fontFamily: 'monospace' }}>{ch}</TableCell>
                          <TableCell sx={{ fontSize: '0.75rem' }}>{globalPlan.reason_codes?.[ap]}</TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </>
              )}
            </CardContent>
          </Card>
        </Grid>
      </Grid>
    </Box>
  );
};

export default OptimizationPage;
