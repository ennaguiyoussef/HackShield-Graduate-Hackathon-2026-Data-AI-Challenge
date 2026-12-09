"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BarChart3, FileCheck2, ShieldAlert } from "lucide-react";

const NAV_ITEMS = [
  { href: "/", label: "Démo 5 étapes", icon: FileCheck2 },
  { href: "/review", label: "Revue humaine (HITL)", icon: ShieldAlert },
  { href: "/evaluation", label: "Évaluation & Métriques", icon: BarChart3 },
];

export function Navbar() {
  const pathname = usePathname();

  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3 sm:px-6">
        <div className="flex items-center gap-3">
          <span className="rounded-lg bg-slate-900 px-2.5 py-1 text-xs font-bold tracking-wider text-white">
            VERICLAIM
          </span>
          <span className="text-sm font-medium text-slate-600">
            Arbitrage multimodal &amp; traçabilité · WISD-Team
          </span>
        </div>

        <nav className="flex items-center gap-2">
          {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
            const active = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition-colors ${
                  active
                    ? "bg-slate-900 text-white"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                }`}
              >
                <Icon className="h-4 w-4" />
                <span>{label}</span>
              </Link>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
