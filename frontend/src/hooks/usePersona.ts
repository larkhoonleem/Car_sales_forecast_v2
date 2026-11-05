'use client';
import { useState, useCallback, useRef } from 'react';
import type { PersonaContext, PersonaSSEEvent, PersonaState } from '@/types/persona';

// Connect directly to FastAPI — Next.js proxy buffers SSE and breaks streaming
const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:8000';

const INITIAL: PersonaState = { phase: 'idle', answer: '', sources: [] };

export function usePersona() {
  const [state, setState] = useState<PersonaState>(INITIAL);
  const abortRef = useRef<AbortController | null>(null);

  const reset = useCallback(() => {
    abortRef.current?.abort();
    setState(INITIAL);
  }, []);

  const ask = useCallback(async (question: string) => {
    abortRef.current?.abort();
    abortRef.current = new AbortController();
    setState({ ...INITIAL, phase: 'loading', startedAt: Date.now() });

    try {
      const response = await fetch(`${BACKEND}/api/persona/ask`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question }),
        signal: abortRef.current.signal,
      });

      if (!response.ok || !response.body) {
        const detail = await response.json().then((b) => b.detail).catch(() => null);
        throw new Error(detail ?? `Server error: ${response.status}`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() ?? '';

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue;
          const raw = line.slice(6).trim();
          if (!raw) continue;

          let evt: PersonaSSEEvent;
          try {
            evt = JSON.parse(raw);
          } catch {
            continue;
          }

          setState((prev) => applyEvent(prev, evt));
        }
      }
    } catch (err: unknown) {
      if (err instanceof Error && err.name === 'AbortError') return;
      setState((prev) => ({
        ...prev,
        phase: 'error',
        error: err instanceof Error ? err.message : String(err),
      }));
    }
  }, []);

  return { state, ask, reset };
}

function applyEvent(prev: PersonaState, evt: PersonaSSEEvent): PersonaState {
  switch (evt.event) {
    case 'context': {
      const { event: _, ...context } = evt;
      return { ...prev, phase: 'answering', context: context as PersonaContext };
    }
    case 'answer_chunk':
      return { ...prev, answer: prev.answer + evt.chunk };
    case 'answer_complete':
      return { ...prev, phase: 'complete', sources: evt.sources, completedAt: Date.now() };
    case 'error':
      return { ...prev, phase: 'error', error: evt.message };
    default:
      return prev;
  }
}
