import { useEffect, useState } from "react";
import { DashboardPage } from "./pages/DashboardPage";
import { EmailsPage } from "./pages/EmailsPage";
import { JdsPage } from "./pages/JdsPage";

export type AppRoute = "/" | "/emails" | "/jds";

function resolveRoute(pathname: string): AppRoute {
  if (pathname.startsWith("/emails")) return "/emails";
  if (pathname.startsWith("/jds")) return "/jds";
  return "/";
}

/**
 * Root application router shell.
 * Supports clean client-side navigation between Applications (/), Emails (/emails), and JDs (/jds).
 */
export default function App() {
  const [route, setRoute] = useState<AppRoute>(() => resolveRoute(window.location.pathname));
  const [selectedJdAppId, setSelectedJdAppId] = useState<number | null>(null);

  useEffect(() => {
    const onPopState = () => setRoute(resolveRoute(window.location.pathname));
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const navigate = (nextRoute: AppRoute) => {
    if (nextRoute !== "/jds") {
      setSelectedJdAppId(null);
    }
    if (nextRoute === route) return;
    window.history.pushState({}, "", nextRoute);
    setRoute(nextRoute);
  };

  const openApplicationJd = (applicationId: number) => {
    setSelectedJdAppId(applicationId);
    if (route !== "/jds") {
      window.history.pushState({}, "", "/jds");
      setRoute("/jds");
    }
  };

  switch (route) {
    case "/emails":
      return <EmailsPage onNavigate={navigate} />;
    case "/jds":
      return <JdsPage onNavigate={navigate} initialApplicationId={selectedJdAppId} />;
    case "/":
    default:
      return <DashboardPage onNavigate={navigate} onViewJd={openApplicationJd} />;
  }
}
