import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { ThemeProvider } from '@mui/material/styles';
import theme from './theme';
import ErrorBoundary from './components/ErrorBoundary';
import MainLayout from './layouts/MainLayout';
import Overview from './pages/Overview';
import SensingClassifierPage from './pages/SensingClassifierPage';
import PlannerAuditPage from './pages/PlannerAuditPage';
import OptimizationPage from './pages/OptimizationPage';
import ExperimentsReplayPage from './pages/ExperimentsReplayPage';
import SystemStatus from './pages/SystemStatus';

function App() {
  return (
    <ThemeProvider theme={theme}>
      <ErrorBoundary>
        <BrowserRouter>
          <Routes>
            <Route path="/" element={<MainLayout />}>
              <Route index element={<Overview />} />
              <Route path="sensing" element={<SensingClassifierPage />} />
              <Route path="planner" element={<PlannerAuditPage />} />
              <Route path="optimization" element={<OptimizationPage />} />
              <Route path="experiments" element={<ExperimentsReplayPage />} />
              <Route path="system-status" element={<SystemStatus />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </ErrorBoundary>
    </ThemeProvider>
  );
}

export default App;
