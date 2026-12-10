import type { Metadata } from "next";
import { IBM_Plex_Mono, IBM_Plex_Sans, Newsreader } from "next/font/google";
import { Navbar } from "@/components/Navbar";
import "./globals.css";

const ibmPlexSans = IBM_Plex_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-sans",
  display: "swap",
});

const newsreader = Newsreader({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  style: ["normal", "italic"],
  variable: "--font-serif",
  display: "swap",
});

const ibmPlexMono = IBM_Plex_Mono({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "VeriClaim — Poste d'instruction & d'arbitrage sinistres",
  description:
    "Prototype déterministe d'instruction multimodale et d'arbitrage aveugle pour sinistres automobiles (WISD-Team).",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="fr"
      className={`${ibmPlexSans.variable} ${newsreader.variable} ${ibmPlexMono.variable}`}
    >
      <body className="flex min-h-screen flex-col font-sans antialiased">
        <Navbar />
        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 lg:px-8">
          {children}
        </main>
        <footer className="border-t border-line bg-sheet py-3.5 text-xs text-ink-muted">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2 px-4 sm:px-6 lg:px-8">
            <span>VeriClaim Mutual — Assureur fictif de démonstration (WISD-Team)</span>
            <span>Données 100 % synthétiques, arbitre aveugle aux pièces brutes</span>
          </div>
        </footer>
      </body>
    </html>
  );
}