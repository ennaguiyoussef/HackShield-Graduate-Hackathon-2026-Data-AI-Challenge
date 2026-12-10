import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        desk: "#EAECEF",
        sheet: "#FFFFFF",
        ledger: "#F4F6F8",
        ink: {
          DEFAULT: "#0C2340",
          muted: "#4A5A6D",
          subtle: "#6B7B8F",
        },
        line: {
          DEFAULT: "#D0D7E0",
          soft: "#E3E8EE",
        },
        steel: {
          DEFAULT: "#145374",
          hover: "#0F3F59",
          soft: "#E7F0F5",
        },
        verified: {
          DEFAULT: "#0D6E52",
          soft: "#E6F4EF",
          border: "#B3DFCE",
        },
        ochre: {
          DEFAULT: "#A15C07",
          soft: "#FEF3DC",
          border: "#F3D396",
        },
        bordeaux: {
          DEFAULT: "#A61B3B",
          soft: "#FCE8EC",
          border: "#F2B8C4",
        },
      },
      fontFamily: {
        sans: ["var(--font-sans)", "system-ui", "sans-serif"],
        serif: ["var(--font-serif)", "Georgia", "serif"],
        mono: ["var(--font-mono)", "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};

export default config;