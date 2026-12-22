import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";

// Self-hosted latin variable fonts keep production builds independent of external
// Google Fonts network requests, which caused intermittent CI build failures.
const inter = localFont({
  src: "./fonts/InterVariable-latin.woff2",
  variable: "--font-inter",
  weight: "400 700",
  style: "normal",
  display: "swap",
});

const jetbrainsMono = localFont({
  src: "./fonts/JetBrainsMonoVariable-latin.woff2",
  variable: "--font-jetbrains-mono",
  weight: "400 700",
  style: "normal",
  display: "swap",
});

const fraunces = localFont({
  src: [
    {
      path: "./fonts/FrauncesVariable-latin.woff2",
      weight: "400 700",
      style: "normal",
    },
    {
      path: "./fonts/FrauncesVariable-Italic-latin.woff2",
      weight: "400 700",
      style: "italic",
    },
  ],
  variable: "--font-fraunces",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Doppel — Your data stays on your device",
  description:
    "The privacy layer for the AI tools your teams already use. Sensitive information is masked before it ever leaves the browser.",
  keywords: [
    "Doppel",
    "AI Privacy",
    "Data Masking",
    "Enterprise AI Governance",
    "Data Loss Prevention",
  ],
  authors: [{ name: "Doppel" }],
  openGraph: {
    title: "Doppel — Your data stays on your device",
    description:
      "The privacy layer for the AI tools your teams already use. Sensitive information is masked before it ever leaves the browser.",
    type: "website",
  },
  twitter: {
    card: "summary_large_image",
    title: "Doppel",
    description:
      "The privacy layer for the AI tools your teams already use.",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body
        className={`${inter.variable} ${jetbrainsMono.variable} ${fraunces.variable} antialiased`}
      >
        {children}
      </body>
    </html>
  );
}
