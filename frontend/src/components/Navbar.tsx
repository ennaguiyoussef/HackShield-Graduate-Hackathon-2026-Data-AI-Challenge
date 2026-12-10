"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BarChart3, FileCheck2, Scale, ShieldAlert } from "lucide-react";

const NAV_ITEMS = [
  { href: "/", label: "Instruction (5 étapes)", icon: FileCheck2 },
  { href: "/review", label: "Revue humaine", icon: ShieldAlert },
  { href: "/evaluation", label: "Évaluation Holdout", icon: BarChart3 },
];

export function Navbar() {
  const pathname = usePathname();

  return (
    <header className="sticky top-0 z-30 border-b border-white/10 bg-ink text-white">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6 lg:px-8">
        <Link href="/" className="flex items-center gap-3 focus-visible:outline-white">
          <span className="flex h-8 w-8 items-center justify-center rounded-md border border-white/20 bg-white/10">
            <Scale className="h-4 w-4 text-white" />
          </span>
          <div className="leading-tight">
            <span className="block font-serif text-lg font-medium tracking-tight text-white">
              VeriClaim
            </span>
            <span className="block text-[11px] text-white/65">
              Poste d&apos;arbitrage automobile
            </span>
          </div>
        </Link>

        <nav aria-label="Navigation principale" className="flex items-center gap-1">
          {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
            const active = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                className={`inline-flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
                  active
                    ? "bg-white text-ink"
                    : "text-white/80 hover:bg-white/10 hover:text-white"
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