import type { Metadata, Viewport } from "next";
import { IBM_Plex_Sans, Instrument_Serif, Inter } from "next/font/google";

import "./globals.css";
import "./research.css";
import "./tokens.css";

const bodyFont = IBM_Plex_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-body",
  display: "swap",
});

const interfaceFont = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
});

const displayFont = Instrument_Serif({
  subsets: ["latin"],
  weight: "400",
  variable: "--font-display",
  display: "swap",
});

export const metadata: Metadata = {
  title: "SokoScope — Find the next product worth stocking",
  description:
    "Evidence-led marketplace research for Kenyan sellers, with transparent confidence and cost scenarios.",
};

export const viewport: Viewport = {
  themeColor: "#f2efe5",
  colorScheme: "light",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className={`${bodyFont.variable} ${displayFont.variable} ${interfaceFont.variable}`}>{children}</body>
    </html>
  );
}
