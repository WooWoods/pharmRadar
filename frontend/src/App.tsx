import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { LocaleProvider } from './i18n/localeContext';
import { AdminPage } from './pages/AdminPage';
import { AiddFrontierPage } from './pages/AiddFrontierPage';
import { ApprovalsReportsPage } from './pages/ApprovalsReportsPage';
import { DashboardPage } from './pages/DashboardPage';
import { DrugDetailPage } from './pages/DrugDetailPage';
import { DrugsPage } from './pages/DrugsPage';
import { EvidencePage } from './pages/EvidencePage';
import { RadarPage } from './pages/RadarPage';
import { TargetsPage } from './pages/TargetsPage';
import { TrialsPage } from './pages/TrialsPage';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 5 * 60_000,
      gcTime: 30 * 60_000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

export function AppRoutes() {
  return (
    <LocaleProvider>
      <Routes>
        <Route path="/" element={<DashboardPage />} />
        <Route path="/radar" element={<RadarPage />} />
        <Route path="/aidd" element={<AiddFrontierPage />} />
        <Route path="/drugs" element={<DrugsPage />} />
        <Route path="/drugs/:drugId" element={<DrugDetailPage />} />
        <Route path="/targets" element={<TargetsPage />} />
        <Route path="/trials" element={<TrialsPage />} />
        <Route path="/trials/diff" element={<TrialsPage />} />
        <Route path="/evidence" element={<EvidencePage />} />
        <Route path="/approvals" element={<ApprovalsReportsPage />} />
        <Route path="/admin" element={<AdminPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </LocaleProvider>
  );
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </QueryClientProvider>
  );
}

export default App;
