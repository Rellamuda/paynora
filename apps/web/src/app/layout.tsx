import React from 'react';
import { ThemeProvider } from '../lib/theme-context';

const basePath = process.env.GITHUB_PAGES === 'true' ? '/paynora' : '';

export const metadata = {
  title: 'MerryPay — Global Money Movement & Double-Currency Platform',
  description: 'Operational globally. Send, receive, and hold money seamlessly across Africa, Europe, the Americas, Middle East, Asia, and Oceania.',
  icons: {
    icon: [
      { url: `${basePath}/favicon.ico`, sizes: 'any' },
      { url: `${basePath}/logo.png`, type: 'image/png' },
    ],
    shortcut: `${basePath}/logo.png`,
    apple: `${basePath}/logo.png`,
  },
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body style={{ margin: 0, fontFamily: 'Inter, sans-serif' }}>
        <ThemeProvider>
          {children}
        </ThemeProvider>
      </body>
    </html>
  );
}
