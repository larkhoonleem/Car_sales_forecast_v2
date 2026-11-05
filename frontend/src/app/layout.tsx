import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: 'SK On 수요 예측 에이전트',
  description: '현대·기아 차량 판매 수요와 근거를 분석합니다.',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ko">
      <body>{children}</body>
    </html>
  );
}
