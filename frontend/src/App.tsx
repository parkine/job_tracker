import { useEffect, useState } from "react";
import { DashboardPage } from "./pages/DashboardPage";
import { EmailsPage } from "./pages/EmailsPage";

export type AppRoute = "/" | "/emails";

function resolveRoute(pathname: string): AppRoute {
  if (pathname.startsWith("/emails")) return "/emails";
  return "/";
}

/**
 * Root application router shell.
 * Supports clean client-side navigation between Applications (/) and Emails (/emails).
 */
export default function App() {
  const [route, setRoute] = useState<AppRoute>(() => resolveRoute(window.location.pathname));

  useEffect(() => {
    const onPopState = () => setRoute(resolveRoute(window.location.pathname));
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const navigate = (nextRoute: AppRoute) => {
    if (nextRoute === route) return;
    window.history.pushState({}, "", nextRoute);
    setRoute(nextRoute);
  };

  switch (route) {
    case "/emails":
      return <EmailsPage onNavigate={navigate} />;
    case "/":
    default:
      return <DashboardPage onNavigate={navigate} />;
  }
}
