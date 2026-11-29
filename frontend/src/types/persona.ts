import type { SourceItem } from './research';

export type PersonaPhase = 'idle' | 'loading' | 'answering' | 'complete' | 'error';

/** What the persona knew when answering (backend: persona.context_at at the latest sales month). */
export interface PersonaContext {
  cutoff: string;       // last month of sales data, YYYY-MM
  as_of: string;        // YYYY-MM-DD
  targets: string[];    // targets detected in the question
  heuristics: number;
  patterns: number;
  chains: number;
  forecasts: number;
  signals: number;            // market data series shown (data/signals)
  events: number;             // dated events shown (data/signals/events.csv)
  mechanisms: number;         // ontology mechanisms (data/ontology/mechanisms.json)
  links: number;              // links between mechanisms
  triggers: number;           // triggers whose condition holds now
  signal_warnings: string[];  // problems in data/signals and data/ontology files
  model: string;
  query_text?: string;        // shared question parser: targets, markets, period (same as the ontology agent)
}

export interface PersonaState {
  phase: PersonaPhase;
  context?: PersonaContext;
  answer: string;           // streamed markdown
  sources: SourceItem[];    // reports behind the chain ids the answer cited
  error?: string;
  startedAt?: number;
  completedAt?: number;
}

export type PersonaSSEEvent =
  | ({ event: 'context' } & PersonaContext)
  | { event: 'answer_chunk'; chunk: string }
  | { event: 'answer_complete'; sources: SourceItem[] }
  | { event: 'error'; message: string };
