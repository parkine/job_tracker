import { DashboardPage } from "./pages/DashboardPage";

/**
 * Root application router shell.
 * Keeps route-level composition cleanly separated from page logic and hooks.
 */
export default function App() {
  const pathname = window.location.pathname;

  switch (pathname) {
    case "/":
    default:
      return <DashboardPage />;
  }
}
