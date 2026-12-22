import type { Metadata } from "next";
import { Hanken_Grotesk } from "next/font/google";
import Link from "next/link";
import type { ReactNode } from "react";

import "./globals.css";

const font = Hanken_Grotesk({ subsets: ["latin"], weight: ["400", "500", "700"] });

export const metadata: Metadata = {
  title: { default: "Product content", template: "%s | Product content" },
  robots: { index: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={font.className}>
      <body>
        <header>
          <Link href="/">
            <b>Product content</b>
          </Link>
          <span className="mute">Nothing goes live until you approve it</span>
        </header>
        <main>{children}</main>
      </body>
    </html>
  );
}
