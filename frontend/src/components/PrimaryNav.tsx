import { Briefcase, FileText, Mail } from "lucide-react";
import type { AppRoute } from "../App";

interface PrimaryNavProps {
  activeRoute: AppRoute;
  onNavigate: (route: AppRoute) => void;
}

export function PrimaryNav({ activeRoute, onNavigate }: PrimaryNavProps) {
  const items: Array<{ route: AppRoute; label: string; icon: typeof Briefcase }> = [
    { route: "/", label: "Applications", icon: Briefcase },
    { route: "/emails", label: "Emails", icon: Mail },
    { route: "/jds", label: "JDs", icon: FileText },
  ];

  return (
    <nav
      aria-label="Primary views"
      className="inline-flex h-9 w-fit items-center self-center rounded-lg border border-slate-200 bg-slate-100 p-1 text-xs font-medium xl:justify-self-center"
    >
      {items.map(({ route, label, icon: Icon }) => {
        const active = activeRoute === route;
        return (
          <button
            key={route}
            type="button"
            onClick={() => onNavigate(route)}
            className={`inline-flex h-full items-center justify-center gap-1.5 rounded-md px-3 leading-none transition ${
              active
                ? "bg-white text-slate-900 shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Icon className="h-3.5 w-3.5 shrink-0" />
            <span>{label}</span>
          </button>
        );
      })}
    </nav>
  );
}
