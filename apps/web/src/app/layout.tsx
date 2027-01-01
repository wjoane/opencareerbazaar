import type { ReactNode } from "react";
import "./globals.css";
import { Inter } from "next/font/google";
import { Providers } from "./providers";

const inter = Inter({ subsets: ["latin"], variable: "--font-sans" });

export const metadata = {
  title: "OpenCareerBazaar",
  description: "The open-source job market that finds the jobs that fit you",
};

export default function RootLayout({
  children,
  modal,
}: {
  children: ReactNode;
  modal: ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body
        className={`${inter.variable} font-sans min-h-screen flex flex-col`}
      >
        <Providers>
          {children}
          {modal}
        </Providers>
      </body>
    </html>
  );
}
