import axios from 'axios';
import { API_BASE_URL, USE_MOCK_DATA, USE_DEMO_MODE } from '../config';

const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 30000,
});

let demoCounter = 0;

export const setAuthToken = (token) => {
  if (token) {
    apiClient.defaults.headers.common.Authorization = `Bearer ${token}`;
  } else {
    delete apiClient.defaults.headers.common.Authorization;
  }
};

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    if (!axios.isCancel(error)) {
      console.error('API Error:', error?.response?.data || error.message);
    }
    return Promise.reject(error);
  },
);

const getMockTelemetry = () => ([{
  id: 1,
  timestamp: new Date().toISOString(),
  ap_id: 'AP-MOCK-001',
  channel: 36,
  rssi: -65.5,
  snr: 30.5,
  noise_floor: -96.0,
  airtime_utilization: 0.45,
  retry_rate: 0.05,
  client_count: 12,
  qoe_score: 85.0,
  qoe_category: 'Excellent',
  interference_type: 'None',
}]);

const getMockAlerts = () => ([{
  id: 1,
  timestamp: new Date().toISOString(),
  ap_id: 'AP-MOCK-001',
  alert_type: 'retry_spike',
  metric: 'retry_rate',
  value: 0.15,
  threshold: 0.10,
  description: 'High retry rate detected',
}]);

const getMockRecommendations = () => ([{
  id: 1,
  timestamp: new Date().toISOString(),
  ap_id: 'AP-MOCK-001',
  action: 'CHANNEL_CHANGE',
  current_value: '36',
  recommended_value: '44',
  confidence: 0.95,
  reason: 'High interference on channel 36',
}]);

const getMockAPStatus = () => ([{
  ap_id: 'AP-MOCK-001',
  channel: 36,
  channel_width: 40,
  tx_power: 18,
  ssid_role: 'default',
  rf_domain: 'floor-1',
  client_count: 12,
  status: 'Healthy',
  active_alert_count: 0,
  recent_recommendation: 'None',
  ab_arm: 'treatment',
}]);

export const fetchTelemetry = async (ap_id = null, limit = 100, signal = undefined) => {
  if (USE_MOCK_DATA) return getMockTelemetry();
  const params = { limit };
  if (ap_id) params.ap_id = ap_id;
  const res = await apiClient.get('/telemetry', { params, signal });
  const data = Array.isArray(res.data) ? [...res.data] : [];

  // Fix: mutate the *latest* record (last element in chronological order), not data[0]
  if (USE_DEMO_MODE && data.length > 0) {
    demoCounter += 1;
    if (demoCounter % 10 >= 5) {
      const lastIdx = data.length - 1;
      data[lastIdx] = {
        ...data[lastIdx],
        interference_type: 'Microwave',
        noise_floor: -75,
        snr: 10,
        retry_rate: 0.45,
        qoe_score: 35.0,
        qoe_category: 'Poor',
      };
    }
  }
  return data;
};

export const fetchAlerts = async (ap_id = null, active_only = false, limit = 50, signal = undefined) => {
  if (USE_MOCK_DATA) return getMockAlerts();
  const params = { active_only, limit };
  if (ap_id) params.ap_id = ap_id;
  const res = await apiClient.get('/alerts', { params, signal });
  return res.data;
};

export const fetchRecommendations = async (ap_id = null, limit = 50, signal = undefined) => {
  if (USE_MOCK_DATA) return getMockRecommendations();
  const params = { limit };
  if (ap_id) params.ap_id = ap_id;
  const res = await apiClient.get('/recommendations', { params, signal });
  return res.data;
};

export const fetchAPStatus = async (signal = undefined) => {
  if (USE_MOCK_DATA) return getMockAPStatus();
  const res = await apiClient.get('/ap-status', { signal });
  return res.data;
};

// Sensing & Classifier
export const fetchSensingSchedule = async (signal = undefined) => {
  const res = await apiClient.get('/sensing/schedule', { signal });
  return res.data;
};

export const fetchSensingSnapshots = async (ap_id = null, limit = 10) => {
  const params = { limit };
  if (ap_id) params.ap_id = ap_id;
  const res = await apiClient.get('/sensing', { params });
  return res.data;
};

export const observeSensing = async (payload) => {
  const res = await apiClient.post('/sensing/observe', payload);
  return res.data;
};

export const fetchClassifierMetrics = async (signal = undefined) => {
  const res = await apiClient.get('/classifier/metrics', { signal });
  return res.data;
};

export const retrainClassifier = async () => {
  const res = await apiClient.post('/classifier/retrain');
  return res.data;
};

// Safe-Change Planner, Commit, Rollback & Hash-Chained Audit
export const fetchPlannerProposals = async (ap_id = null, limit = 20) => {
  const params = { limit };
  if (ap_id) params.ap_id = ap_id;
  const res = await apiClient.get('/planner/propose', { params });
  return res.data;
};

export const commitPlan = async (payload) => {
  const res = await apiClient.post('/planner/commit', payload);
  return res.data;
};

export const rollbackPlan = async (payload) => {
  const res = await apiClient.post('/planner/rollback', payload);
  return res.data;
};

export const fetchAuditHistory = async (limit = 50) => {
  const res = await apiClient.get('/planner/audit', { params: { limit } });
  return res.data;
};

// Optimization & Global Graph Planner (Fixed: POST for /optimizer/bo!)
export const fetchOptimizerBO = async (payload = { iterations: 12, channel: 36, scenario_name: 'Neighbor AP Congestion', use_simulator: true }) => {
  const res = await apiClient.post('/optimizer/bo', payload);
  return res.data;
};

export const fetchPlannerGlobal = async (signal = undefined) => {
  const res = await apiClient.get('/planner/global', { signal });
  return res.data;
};

// Experiments, Replay, Jobs & Policies
export const fetchExperimentsAB = async (signal = undefined) => {
  const res = await apiClient.get('/experiments/ab', { signal });
  return res.data;
};

export const toggleExperimentsAB = async (enabled, treatment_fraction = 0.5) => {
  const res = await apiClient.post('/experiments/ab/toggle', null, {
    params: { enabled, treatment_fraction },
  });
  return res.data;
};

export const runReplay = async (body = { hours: 24, apply_policy: true, num_aps: 3, seed: 42, async_job: true }) => {
  const res = await apiClient.post('/replay/run', body);
  return res.data;
};

export const fetchJobs = async (limit = 20) => {
  const res = await apiClient.get('/jobs', { params: { limit } });
  return res.data;
};

export const fetchJob = async (jobId) => {
  const res = await apiClient.get(`/jobs/${jobId}`);
  return res.data;
};

export const fetchPolicies = async () => {
  const res = await apiClient.get('/policies');
  return res.data;
};

export const fetchPolicy = async (name) => {
  const res = await apiClient.get(`/policies/${name}`);
  return res.data;
};

// Client View, Fleet KPIs & Simulator Controls
export const fetchClientView = async (ap_id = null) => {
  const params = ap_id ? { ap_id } : {};
  const res = await apiClient.get('/client_view', { params });
  return res.data;
};

export const fetchFleetMetrics = async (ap_id = null, limit = 500) => {
  const params = { limit };
  if (ap_id) params.ap_id = ap_id;
  const res = await apiClient.get('/metrics', { params });
  return res.data;
};

export const fetchLoopStatus = async () => {
  const res = await apiClient.get('/simulator/loops');
  return res.data;
};

export const triggerSimulator = async () => {
  const res = await apiClient.post('/simulator/trigger');
  return res.data;
};

export const setScenario = async (ap_id, scenario_name, duration_seconds = 120) => {
  const res = await apiClient.post('/scenario/set', null, {
    params: { ap_id, scenario_name, duration_seconds },
  });
  return res.data;
};

export default apiClient;
