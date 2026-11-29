'use client';
import { useState, useRef, useEffect } from 'react';
import dynamic from 'next/dynamic';
import Image from 'next/image';
import Link from 'next/link';
import { Send, RotateCcw, Loader2, Clock, BarChart2, BrainCircuit, MessageSquare, Network, Newspaper } from 'lucide-react';
import PersonaAnswer from '@/components/PersonaAnswer';
import { usePersona } from '@/hooks/usePersona';
import { useForecast } from '@/hooks/useForecast';

// Dynamically import chart to avoid SSR issues with recharts
const ForecastChart = dynamic(() => import('@/components/ForecastChart'), { ssr: false });

// Questions the analyst persona can answer (one per skill in agents/hyundai_analyst/skills.md)
const EXAMPLE_QUESTIONS = [
  '현대 아이오닉 5 수요 예측',
  '현대 아이오닉 5 과거 판매 변곡점 분석',
  '투싼 다음 3개월 미국 판매 전망',
  '기아 텔루라이드 최근 월간 판매 코멘트',
  '미국 IRA EV 세액공제 종료가 현대차·기아 판매에 준 영향',
  '미국 수입차 관세가 현대차·기아 판매에 미치는 영향',
];

export default function Home() {
  const [inputQuery, setInputQuery]         = useState('');
  const [submittedQuery, setSubmittedQuery] = useState('');

  const { state: persona, ask, reset }                                           = usePersona();
  const { forecastDataList, isLoading: forecastLoading, notFoundTargets,
          error: forecastError, checkAndFetch, clearForecast }                   = useForecast();
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const isIdle = persona.phase === 'idle';
  const busy   = persona.phase === 'loading' || persona.phase === 'answering';

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [persona.phase, persona.answer, forecastDataList, notFoundTargets]);

  async function handleSend(question?: string) {
    const q = (question ?? inputQuery).trim();
    if (!q || busy) return;

    setSubmittedQuery(q);
    setInputQuery('');
    clearForecast();

    // The persona answers every question; show the model forecast alongside when one exists
    void checkAndFetch(q);
    await ask(q);
  }

  function handleReset() {
    reset();
    clearForecast();
    setSubmittedQuery('');
    setInputQuery('');
  }

  const elapsed = persona.startedAt
    ? Math.round(((persona.completedAt ?? Date.now()) - persona.startedAt) / 1000)
    : 0;

  return (
    <div className="flex flex-col min-h-[100dvh] bg-background">

      {/* ── Header ──────────────────────────────────────────────────────────── */}
      <header className="border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/60">
        <div className="max-w-3xl mx-auto px-4">
          <div className="flex h-16 items-center gap-3">
            <Image
              src="/sk-on-logo.png"
              alt="SK On"
              width={80}
              height={32}
              className="h-8 w-auto"
              priority
            />
            <h1 className="text-xl font-semibold">SK On 수요 예측 에이전트</h1>
            <div className="ml-auto flex items-center gap-3">
              {!isIdle && elapsed > 0 && (
                <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <Clock size={12} />
                  {elapsed}s
                </div>
              )}
              <Link href="/analysis"
                className="flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-md border border-slate-300 text-slate-700 hover:bg-slate-100 transition-colors font-medium">
                <BarChart2 size={13} />
                종합 분석
              </Link>
              <Link href="/dlinear"
                className="flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-md border border-slate-300 text-slate-700 hover:bg-slate-100 transition-colors font-medium">
                <BarChart2 size={13} />
                DLinear 학습
              </Link>
              <Link href="/briefing"
                className="flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-md border border-slate-300 text-slate-700 hover:bg-slate-100 transition-colors font-medium">
                <Newspaper size={13} />
                브리핑
              </Link>
              <Link href="/ask-ontology"
                className="flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-md bg-indigo-600 text-white hover:bg-indigo-700 transition-colors font-medium">
                <Network size={13} />
                온톨로지 Q&A
              </Link>
              <Link href="/ontology"
                className="flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-md border border-slate-300 text-slate-700 hover:bg-slate-100 transition-colors font-medium">
                <Network size={13} />
                온톨로지
              </Link>
              <Link href="/reports"
                className="flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-md bg-slate-900 text-white hover:bg-slate-700 transition-colors font-medium">
                <BrainCircuit size={13} />
                리서치 에이전트
              </Link>
            </div>
          </div>
        </div>
      </header>

      {/* ── Scrollable chat area ─────────────────────────────────────────────── */}
      <div className="flex-1 overflow-y-auto custom-scrollbar px-3 py-3 md:px-4 md:py-6">
        <div className="max-w-[1306px] mx-auto space-y-4">

          {/* Welcome message with example questions */}
          {isIdle && (
            <div className="min-h-[60vh] flex flex-col items-center justify-center text-center animate-slide-in">
              <h2 className="text-3xl font-semibold tracking-tight">무엇을 도와 드릴까요?</h2>
              <p className="mt-3 max-w-xl text-sm leading-relaxed text-muted-foreground">
                SK On 수요 예측 에이전트에 오신 것을 환영합니다. EV 판매 관련 질문을 하시면,
                최신 판매 실적과 판단 규칙·인과 패턴을 근거로 답변해 드립니다.
              </p>
              <div className="mt-8 grid w-full max-w-2xl grid-cols-1 sm:grid-cols-2 gap-3">
                {EXAMPLE_QUESTIONS.map((q) => (
                  <button
                    key={q}
                    onClick={() => handleSend(q)}
                    className="flex items-center gap-2 px-4 py-3 rounded-lg border border-border bg-background
                               text-sm text-left hover:bg-secondary transition-colors"
                  >
                    <MessageSquare size={14} className="shrink-0 text-muted-foreground" />
                    {q}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* User query bubble */}
          {!isIdle && submittedQuery && (
            <div className="flex justify-end animate-slide-in">
              <div className="bg-primary text-primary-foreground rounded-lg px-4 py-3 max-w-[85%]">
                <p className="text-sm whitespace-pre-wrap">{submittedQuery}</p>
              </div>
            </div>
          )}

          {/* Persona answer */}
          {!isIdle && (
            <div className="flex justify-start">
              <PersonaAnswer state={persona} />
            </div>
          )}

          {/* ── Forecast chart section ── */}

          {/* Loading indicator */}
          {forecastLoading && (
            <div className="flex justify-start animate-slide-in">
              <div className="bg-muted rounded-lg px-4 py-3 flex items-center gap-2 text-sm text-muted-foreground">
                <BarChart2 size={14} className="animate-pulse" />
                판매 예측 데이터 로딩 중…
              </div>
            </div>
          )}

          {/* No forecast data found */}
          {notFoundTargets.length > 0 && (
            <div className="flex justify-start animate-slide-in">
              <div className="bg-muted rounded-lg px-4 py-3 max-w-[92%] space-y-2">
                {notFoundTargets.map((t) => (
                  <div key={t}>
                    <p className="text-sm font-medium">
                      {(t === 'Hyundai_Ioniq5' ? '현대 아이오닉 5' : t.replace(/_/g, ' '))} 예측 데이터가 없습니다.
                    </p>
                    <p className="text-xs text-muted-foreground mt-1">이 차량의 학습 데이터와 예측 결과를 확인해 주세요.</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Forecast error */}
          {forecastError && (
            <div className="flex justify-start animate-slide-in">
              <div className="bg-red-50 border border-red-100 rounded-lg px-4 py-3 text-sm text-red-600 max-w-[92%]">
                예측 데이터를 불러오지 못했습니다. 서버 연결 상태를 확인해 주세요.
              </div>
            </div>
          )}

          {/* Forecast charts */}
          {forecastDataList.length > 0 && (
            <div className="flex justify-start animate-slide-in">
              <div className="w-full max-w-[92%] space-y-6">
                {forecastDataList.map((d) => (
                  <ForecastChart key={d.target} data={d} />
                ))}
              </div>
            </div>
          )}

          {/* Back to the example questions */}
          {(persona.phase === 'complete' || persona.phase === 'error') && (
            <div className="flex justify-start">
              <button
                onClick={handleReset}
                className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors"
              >
                <RotateCcw size={10} />
                새 질문 (예시 보기)
              </button>
            </div>
          )}

          <div ref={messagesEndRef} />
        </div>
      </div>

      {/* ── Sticky bottom ───────────────────────────────────────────────────── */}
      <div className="border-t bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/60 sticky bottom-0 pb-[env(safe-area-inset-bottom)]">
        <div className="container max-w-3xl mx-auto p-3 md:p-4">
          <div className="flex gap-2">
            <input
              type="text"
              value={inputQuery}
              onChange={(e) => setInputQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  handleSend();
                }
              }}
              placeholder="현대차·기아 판매에 대해 질문하세요 (예: 아이오닉 5 다음 분기 미국 판매는?)"
              disabled={busy}
              className="flex-1 px-4 py-3 rounded-lg border border-input bg-background text-sm
                         placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary
                         disabled:opacity-60 disabled:cursor-not-allowed transition-colors"
            />
            <button
              onClick={() => handleSend()}
              disabled={busy || !inputQuery.trim()}
              className="px-4 py-3 bg-primary text-primary-foreground rounded-lg
                         hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {busy
                ? <Loader2 className="h-5 w-5 animate-spin" />
                : <Send className="h-5 w-5" />
              }
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
