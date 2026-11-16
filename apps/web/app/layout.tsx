import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Open Trade — Simulated Trading Workspace",
  description:
    "Paper-trading dashboard with a deterministic simulation engine. All balances and orders are simulated.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body>{children}</body>
    </html>
  );
}
