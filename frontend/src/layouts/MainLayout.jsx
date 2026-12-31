import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  AppBar,
  Box,
  Chip,
  CssBaseline,
  Divider,
  Drawer,
  List,
  ListItem,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  Toolbar,
  Typography,
} from '@mui/material';
import DashboardIcon from '@mui/icons-material/Dashboard';
import GraphicEqIcon from '@mui/icons-material/GraphicEq';
import VerifiedUserIcon from '@mui/icons-material/VerifiedUser';
import HubIcon from '@mui/icons-material/Hub';
import ScienceIcon from '@mui/icons-material/Science';
import DevicesIcon from '@mui/icons-material/Devices';
import WifiIcon from '@mui/icons-material/Wifi';
import { useLiveStream } from '../hooks/useLiveStream';

const drawerWidth = 248;

const NAV_ITEMS = [
  { label: 'NOC Overview', path: '/', icon: <DashboardIcon /> },
  { label: 'Sensing & Classifier', path: '/sensing', icon: <GraphicEqIcon /> },
  { label: 'Planner & Audit', path: '/planner', icon: <VerifiedUserIcon /> },
  { label: 'BO & Graph Plan', path: '/optimization', icon: <HubIcon /> },
  { label: 'A/B, Replay & Policies', path: '/experiments', icon: <ScienceIcon /> },
  { label: 'Client View & Health', path: '/system-status', icon: <DevicesIcon /> },
];

const MainLayout = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const { streamStatus } = useLiveStream();

  return (
    <Box sx={{ display: 'flex' }}>
      <CssBaseline />
      <AppBar position="fixed" sx={{ zIndex: (theme) => theme.zIndex.drawer + 1 }}>
        <Toolbar sx={{ gap: 1.5 }}>
          <WifiIcon />
          <Typography variant="h6" noWrap component="div" sx={{ fontWeight: 700 }}>
            AetherRRM — Client-Centric Wi-Fi RRM
          </Typography>
          <Chip size="small" label="v2.0" sx={{ bgcolor: 'rgba(255,255,255,0.16)', color: '#fff', fontFamily: 'monospace' }} />
          <Box sx={{ flexGrow: 1 }} />
          <Chip
            size="small"
            label={streamStatus === 'live' ? 'SSE Live' : streamStatus === 'connecting' ? 'Connecting...' : 'Polling Fallback'}
            color={streamStatus === 'live' ? 'success' : 'warning'}
            variant="filled"
            sx={{ fontWeight: 600 }}
          />
        </Toolbar>
      </AppBar>
      <Drawer
        variant="permanent"
        sx={{
          width: drawerWidth,
          flexShrink: 0,
          '& .MuiDrawer-paper': { width: drawerWidth, boxSizing: 'border-box' },
        }}
      >
        <Toolbar />
        <Box sx={{ overflow: 'auto', pt: 1 }}>
          <List>
            {NAV_ITEMS.map((item) => (
              <ListItem key={item.path} disablePadding>
                <ListItemButton
                  selected={location.pathname === item.path}
                  onClick={() => navigate(item.path)}
                  sx={{ mx: 1, borderRadius: 1.5, mb: 0.5 }}
                >
                  <ListItemIcon sx={{ minWidth: 38 }}>{item.icon}</ListItemIcon>
                  <ListItemText
                    primary={item.label}
                    slotProps={{
                      primary: {
                        sx: { fontSize: '0.88rem', fontWeight: location.pathname === item.path ? 700 : 500 },
                      },
                    }}
                  />
                </ListItemButton>
              </ListItem>
            ))}
          </List>
          <Divider sx={{ my: 2 }} />
          <Box sx={{ px: 2.5, pb: 2 }}>
            <Typography variant="caption" color="text.secondary" component="div" sx={{ fontWeight: 600, mb: 0.5 }}>
              Simulation-First Prototype
            </Typography>
            <Typography variant="caption" color="text.disabled" component="div">
              Arista H4 TechMeet14 Closed-Loop Modular Monolith
            </Typography>
          </Box>
        </Box>
      </Drawer>
      <Box component="main" sx={{ flexGrow: 1, p: 3, minWidth: 0 }}>
        <Toolbar />
        <Outlet />
      </Box>
    </Box>
  );
};

export default MainLayout;
