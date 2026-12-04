import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "AI Orchestrator", template: "%s · AI Orchestrator" },
  description: "음원을 분석해 우리 앙상블 편성에 맞는 연주 가능한 악보로 편곡합니다.",
};

export const viewport: Viewport = { themeColor: "#0b0d10" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ko">
      <body>{children}</body>
    </html>
  );
}
