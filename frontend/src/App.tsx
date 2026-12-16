import { Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import { useMe } from "./hooks/queries";
import ActivityPage from "./pages/ActivityPage";
import AnimePage from "./pages/AnimePage";
import AuthPage from "./pages/AuthPage";
import ExplorePage from "./pages/ExplorePage";
import { ForgotPasswordPage, ResetPasswordPage } from "./pages/PasswordPages";
import { DeleteAccountPage, PrivacyPage } from "./pages/LegalPages";
import HomePage from "./pages/HomePage";
import IntegrationsPage from "./pages/IntegrationsPage";
import LibraryPage from "./pages/LibraryPage";
import ListsPage from "./pages/ListsPage";
import SettingsPage from "./pages/SettingsPage";
import StatsPage from "./pages/StatsPage";

export default function App() {
  const me = useMe();
  if (me.isLoading) {
    return <div className="flex h-full items-center justify-center text-ink-400">Loading…</div>;
  }
  if (!me.data) {
    return (
      <Routes>
        <Route path="/login" element={<AuthPage mode="login" />} />
        <Route path="/signup" element={<AuthPage mode="signup" />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route path="/privacy" element={<PrivacyPage />} />
        <Route path="/delete-account" element={<DeleteAccountPage />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    );
  }
  return (
    <Routes>
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route element={<Layout user={me.data} />}>
        <Route path="privacy" element={<PrivacyPage />} />
        <Route path="delete-account" element={<DeleteAccountPage />} />
        <Route index element={<HomePage />} />
        <Route path="explore" element={<ExplorePage />} />
        <Route path="library" element={<LibraryPage />} />
        <Route path="anime/:id" element={<AnimePage />} />
        <Route path="stats" element={<StatsPage />} />
        <Route path="lists" element={<ListsPage />} />
        <Route path="integrations" element={<IntegrationsPage />} />
        <Route path="activity" element={<ActivityPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="login" element={<Navigate to="/" replace />} />
        <Route path="signup" element={<Navigate to="/integrations?welcome=1" replace />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
