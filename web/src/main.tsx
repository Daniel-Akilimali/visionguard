import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Loading, ToastProvider } from "./components/ui";
import "./index.css";
import { ApiError } from "./lib/api";
import { AuthProvider, useAuth } from "./lib/auth";
import { LiveProvider } from "./lib/live";
import { AuthPage } from "./pages/Auth";

const Overview = lazy(() => import("./pages/Overview")), Live = lazy(() => import("./pages/Live")), Events = lazy(() => import("./pages/Events"));
const Sessions = lazy(() => import("./pages/Sessions")), SessionReport = lazy(() => import("./pages/SessionReport")), Devices = lazy(() => import("./pages/Devices"));
const Profiles = lazy(() => import("./pages/Profiles")), Team = lazy(() => import("./pages/Team")), Audit = lazy(() => import("./pages/Audit")), Settings = lazy(() => import("./pages/Settings"));

const client = new QueryClient({ defaultOptions: { queries: { staleTime: 5000, retry: (n, e) => n < 2 && !(e instanceof ApiError && e.status >= 400 && e.status < 500) } } });

function App() {
  const { me, offline, can } = useAuth();
  if (me === undefined) return <div className="grid min-h-dvh place-items-center">{offline ? <p role="alert">The server cannot be reached. Trying again.</p> : <Loading />}</div>;
  if (me === null) return <AuthPage />;
  return <LiveProvider><Suspense fallback={<Loading />}><Routes><Route element={<Layout />}>
    <Route index element={<Overview />} /><Route path="live" element={<Live />} /><Route path="events" element={<Events />} />
    <Route path="sessions" element={<Sessions />} /><Route path="sessions/:id" element={<SessionReport />} /><Route path="devices" element={<Devices />} /><Route path="profiles" element={<Profiles />} />
    {can("org.manage") && <Route path="team" element={<Team />} />}{can("audit.read") && <Route path="audit" element={<Audit />} />}<Route path="settings" element={<Settings />} />
    <Route path="*" element={<Navigate to="/" replace />} /></Route></Routes></Suspense></LiveProvider>;
}
createRoot(document.getElementById("root")!).render(<StrictMode><QueryClientProvider client={client}><ToastProvider><AuthProvider><BrowserRouter><App /></BrowserRouter></AuthProvider></ToastProvider></QueryClientProvider></StrictMode>);
