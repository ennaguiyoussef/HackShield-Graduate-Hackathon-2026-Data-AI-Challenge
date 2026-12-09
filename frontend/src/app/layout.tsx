import type { Metadata } from "next";
import { Navbar } from "@/components/Navbar";
import "./globals.css";

export const metadata: Metadata = {
  title: "VeriClaim — Portail Démo & Arbitrage Sinistres",
  description: "Prototype multimodal de tri et d'arbitrage de sinistres auto (WISD-Team).",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="fr">
      <body className="min-h-screen antialiased">
        <Navbar />
        <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6">{children}</main>
        <footer className="border-t border-slate-200 bg-white py-3 text-center text-xs text-slate-500">
          VeriClaim Mutual (assureur fictif) · Données 100 % synthétiques · Arbitre aveugle aux pièces brutes
        </footer>
      </body>
    </html>
  );
}
