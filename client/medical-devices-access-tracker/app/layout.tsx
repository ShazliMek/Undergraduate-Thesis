import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: "MedAccess | Canadian Medical Device Access Tracker",
  description: "Explore Canadian medical device licences, regulatory decisions, timelines and source quality.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return <html lang="en"><body>{children}</body></html>;
}
