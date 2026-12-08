import { lazy, Suspense, useState, type ReactNode } from "react";
import { createBrowserRouter, isRouteErrorResponse, Navigate, useLocation, useRouteError, useSearchParams, type RouteObject } from "react-router";
import { RouterProvider } from "react-router/dom";
import { AppShell } from "./components/AppShell";
import { StatusScreen } from "./components/StatusScreen";
import { Spinner } from "./components/ui";
import { useAuth } from "./lib/auth";
import { AuthPage, safeNext } from "./pages/Auth";
import { Landing } from "./pages/Landing";

const Dashboard = lazy(() => import("./pages/Dashboard"));
const Workspace = lazy(() => import("./pages/Workspace"));
const RunPage = lazy(() => import("./pages/RunPage"));
const Library = lazy(() => import("./pages/Library"));
const DocumentPage = lazy(() => import("./pages/DocumentPage"));
const UploadPage = lazy(() => import("./pages/Upload"));
const Reports = lazy(() => import("./pages/Reports"));
const ReportPage = lazy(() => import("./pages/ReportPage"));
const HistoryPage = lazy(() => import("./pages/History"));
const SettingsPage = lazy(() => import("./pages/Settings"));

function PageFallback() {
  return (
    <div className="grid h-full place-items-center">
      <Spinner />
    </div>
  );
}

function lazyPage(node: ReactNode) {
  return <Suspense fallback={<PageFallback />}>{node}</Suspense>;
}

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, ready } = useAuth();
  const location = useLocation();
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`} replace />;
  if (!ready) return <PageFallback />;
  return children;
}

function RedirectIfAuthed({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const [params] = useSearchParams();
  // Signing in re-renders this guard before the form's own navigate() runs, so honour ?next here too.
  return user ? <Navigate to={safeNext(params.get("next"))} replace /> : children;
}

function RouteError() {
  const error = useRouteError();
  const notFound = isRouteErrorResponse(error) && error.status === 404;
  return <StatusScreen code={notFound ? "404" : "Error"} title={notFound ? "This page does not exist." : "Something broke while rendering this page."} detail={notFound ? undefined : error instanceof Error ? error.message : undefined} />;
}

export const routes: RouteObject[] = [
  { path: "/", element: <Landing />, errorElement: <RouteError /> },
  { path: "/login", element: <RedirectIfAuthed><AuthPage mode="login" /></RedirectIfAuthed> },
  { path: "/register", element: <RedirectIfAuthed><AuthPage mode="register" /></RedirectIfAuthed> },
  {
    path: "/app",
    element: (
      <RequireAuth>
        <AppShell />
      </RequireAuth>
    ),
    errorElement: <RouteError />,
    children: [
      { index: true, element: lazyPage(<Dashboard />) },
      { path: "research", element: lazyPage(<Workspace />) },
      { path: "research/:conversationId", element: lazyPage(<Workspace />) },
      { path: "runs/:runId", element: lazyPage(<RunPage />) },
      { path: "library", element: lazyPage(<Library />) },
      { path: "library/:documentId", element: lazyPage(<DocumentPage />) },
      { path: "upload", element: lazyPage(<UploadPage />) },
      { path: "reports", element: lazyPage(<Reports />) },
      { path: "reports/:reportId", element: lazyPage(<ReportPage />) },
      { path: "history", element: lazyPage(<HistoryPage />) },
      { path: "settings", element: lazyPage(<SettingsPage />) },
    ],
  },
  { path: "*", element: <StatusScreen code="404" title="This page does not exist." /> },
];

export function App() {
  const [router] = useState(() => createBrowserRouter(routes));
  return <RouterProvider router={router} />;
}
