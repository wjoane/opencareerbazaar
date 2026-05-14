import type { ReactNode } from "react";

export const metadata = {
  title: "jobfitengine.com",
  description: "AI-native job matching and application assistant",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
