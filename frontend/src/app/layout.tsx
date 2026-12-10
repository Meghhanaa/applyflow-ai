import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ApplyFlow AI — Autonomous Personal Job Application Agent",
  description:
    "Enter your master profile once. Discover matched jobs, tailor ATS-friendly PDF/DOCX resumes per JD, and automate verified applications.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="font-sans antialiased">{children}</body>
    </html>
  );
}
