import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = { title: "Parris Home Lab Control Centre", description: "Parris Home Lab fleet orchestration dashboard" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>
        {children}
        <script
          src="/podcast-launcher-v3.js"
          data-topics="homelab"
          data-label="🎧 Listen to a different homelab podcast"
          data-launcher-label="🎧 Podcasts"
          defer
        />
      </body>
    </html>
  );
}
