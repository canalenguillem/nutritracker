import { Navigate, Outlet, useLocation } from "react-router-dom";

import { PageLoader } from "../components/PageLoader";
import { rememberReturnPath } from "../features/auth/returnPath";
import { useAuth } from "../features/auth/useAuth";

export const ProtectedRoute = () => {
  const { status } = useAuth();
  const location = useLocation();

  if (status === "loading") {
    return <PageLoader message="Comprobando tu sesión…" />;
  }

  if (status !== "authenticated") {
    // The query matters: the connect page carries the assistant's request in it.
    const from = `${location.pathname}${location.search}`;
    // Signing in with Google leaves the app, which loses the router state.
    rememberReturnPath(from);
    return <Navigate to="/login" state={{ from }} replace />;
  }

  return <Outlet />;
};
