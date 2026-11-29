'use client';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { BrainCircuit, ExternalLink, Loader2 } from 'lucide-react';
import clsx from 'clsx';
import SourceCard from './SourceCard';
import type { PersonaState } from '@/types/persona';

interface Props {
  state: PersonaState;
}

export default function PersonaAnswer({ state }: Props) {
  const { phase, context, answer, sources, error } = state;
  if (phase === 'idle') return null;
  const isStreaming = phase === 'loading' || phase === 'answering';

  return (
    <div className="animate-slide-in space-y-4 w-full max-w-[92%]">
      <div className="bg-white rounded-lg border border-gray-200 overflow-hidden">
        {/* Header stripe: who answered and with what knowledge */}
        <div className="px-6 py-4 border-b border-gray-100 bg-gray-50 flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="flex items-center gap-1.5 text-xs font-semibold text-gray-700 uppercase tracking-wider">
            <BrainCircuit size={13} />
            현대차·기아 판매 예측 애널리스트
          </span>
          {context && (
            <span className="text-xs text-gray-500">
              판매 실적 {context.cutoff}까지 · 판단 규칙 {context.heuristics} · 패턴 {context.patterns} ·
              보고서 chain {context.chains} · 전망치 {context.forecasts} ·
              시장 데이터 {context.signals ?? 0} · 이벤트 {context.events ?? 0} ·
              메커니즘 {context.mechanisms ?? 0} · 활성 트리거 {context.triggers ?? 0}
            </span>
          )}
          {context?.query_text && (
            <span className="w-full rounded bg-indigo-50 px-2 py-1 text-xs text-indigo-900">
              <span className="font-semibold">질문 해석 (공유 파서)</span> {context.query_text}
            </span>
          )}
          {context?.signal_warnings?.length ? (
            <span className="w-full text-xs text-amber-700" title={context.signal_warnings.join('\n')}>
              데이터 파일 문제 {context.signal_warnings.length}건: {context.signal_warnings[0]}
            </span>
          ) : null}
          {isStreaming && (
            <span className="ml-auto flex items-center gap-1.5 text-xs text-blue-600 bg-blue-50 px-2.5 py-1 rounded-full">
              <Loader2 size={11} className="animate-spin" />
              {phase === 'loading' ? '자료를 불러오는 중…' : '답변 작성 중…'}
            </span>
          )}
        </div>

        {answer && (
          <div className={clsx('px-6 py-5 prose', isStreaming && 'streaming-cursor')}>
            <ReactMarkdown remarkPlugins={[[remarkGfm, { singleTilde: false }]]}>{answer}</ReactMarkdown>
          </div>
        )}

        {phase === 'error' && (
          <div className="m-4 p-3 rounded-lg bg-red-50 border border-red-100 text-sm text-red-600">
            답변 중 오류가 발생했습니다. {error}
          </div>
        )}
      </div>

      {sources.length > 0 && (
        <div className="bg-white rounded-lg border border-gray-200 overflow-hidden">
          <div className="flex items-center gap-2 px-5 py-3 border-b border-gray-100 bg-gray-50">
            <span className="font-medium text-sm text-gray-700">인용한 보고서 ({sources.length})</span>
            <ExternalLink size={12} className="text-gray-400" />
          </div>
          <div className="p-4 grid grid-cols-1 md:grid-cols-2 gap-2">
            {sources.map((src, i) => (
              <SourceCard key={`${src.url}-${i}`} source={src} index={i} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
