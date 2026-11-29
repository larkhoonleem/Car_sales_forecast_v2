'use client';
import { useState, useCallback } from 'react';
import type { ForecastData } from '@/types/forecast';

const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:8000';

// ── Car model detection ──────────────────────────────────────────────────────

// Country-specific terms — matched first
const SEARCH_TERMS: Record<string, string[]> = {
  Toyota_Camry:           ['camry'],
  Toyota_Corolla:         ['corolla'],
  Toyota_Rav4:            ['rav4', 'rav 4'],
  Toyota_Highlander:      ['highlander'],
  Toyota_Tacoma:          ['tacoma'],
  Toyota_Tundra:          ['tundra'],
  Honda_Accord:           ['accord'],
  Honda_Civic:            ['civic'],
  Honda_Crv:              ['cr-v', 'crv', 'cr v'],
  Honda_Pilot:            ['pilot'],
  'Ford_F-series':        ['f-series', 'f series', 'f150', 'f-150', 'f 150'],
  Ford_Explorer:          ['explorer'],
  Ford_Escape:            ['escape'],
  Ford_Mustang:           ['mustang'],
  GM_Silverado:           ['silverado'],
  GM_Equinox:             ['equinox'],
  GM_Traverse:            ['traverse'],
  GM_Malibu:              ['malibu'],
  GM_Colorado:            ['colorado'],
  GMC_Sierra:             ['sierra'],
  GMC_Terrain:            ['terrain'],
  GMC_Yukon:              ['yukon'],
  Jeep_Grand_cherokee:    ['grand cherokee', 'grand_cherokee'],
  Jeep_Wrangler:          ['wrangler'],
  Nissan_Rogue:           ['rogue'],
  Nissan_Altima:          ['altima'],
  Nissan_Frontier:        ['frontier'],
  'Hyundai_IONIQ5_United States': ['ioniq5 us', 'ioniq 5 us', 'ioniq us', 'ioniq united states'],
  'Hyundai_IONIQ5_South Korea':   ['ioniq5 korea', 'ioniq 5 korea', 'ioniq korea', 'ioniq south korea'],
  Hyundai_Sonata:         ['sonata'],
  Hyundai_Tucson:         ['tucson'],
  Hyundai_SantaFe:        ['santa fe', 'santafe', 'santa_fe'],
  Hyundai_Elantra:        ['elantra'],
  Kia_Sportage:           ['sportage'],
  Kia_Sorento:            ['sorento'],
  Kia_Forte:              ['forte'],
  Kia_EV6:                ['ev6', 'ev 6'],
  Kia_EV9:                ['ev9', 'ev 9'],
  Hyundai_Ioniq9:         ['ioniq9', 'ioniq 9', 'ioniq-9', '아이오닉9', '아이오닉 9', '아이오닉-9'],
  Kia_Telluride:          ['telluride'],
  // ── Battery products ──────────────────────────────────────────────────────
  NV_ME_US:               ['nv me us', 'nv_me_us', 'nv-me-us', 'nv me'],
  Subaru_Outback:         ['outback'],
  Subaru_Forester:        ['forester'],
  Subaru_Impreza:         ['impreza'],
  Tesla_Model3:           ['model 3', 'model3'],
  Tesla_ModelY:           ['model y', 'modely'],
};

// Generic terms that expand to all country variants
const MULTI_TARGETS: Record<string, string[]> = {
  'ioniq5':  ['Hyundai_Ioniq5'],
  'ioniq 5': ['Hyundai_Ioniq5'],
  'ioniq-5': ['Hyundai_Ioniq5'],
  'ioniq':   ['Hyundai_Ioniq5'],
  '아이오닉5': ['Hyundai_Ioniq5'],
  '아이오닉 5': ['Hyundai_Ioniq5'],
  '아이오닉-5': ['Hyundai_Ioniq5'],
};

function detectTargets(query: string): string[] {
  const q = query.toLowerCase();
  // Country-specific terms take priority
  for (const [target, terms] of Object.entries(SEARCH_TERMS)) {
    for (const term of terms) {
      if (q.includes(term.toLowerCase())) return [target];
    }
  }
  // Generic terms → all country variants
  for (const [term, targets] of Object.entries(MULTI_TARGETS)) {
    if (q.includes(term.toLowerCase())) return targets;
  }
  return [];
}

// ── Hook ────────────────────────────────────────────────────────────────────

async function fetchOne(target: string): Promise<{ target: string; data?: ForecastData; notFound?: true }> {
  const resp = await fetch(`${BACKEND}/api/forecast/${target}`);
  if (resp.status === 404) return { target, notFound: true };
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  const main: ForecastData = await resp.json();

  const compResp = await fetch(`${BACKEND}/api/forecast/${target}/components`);
  if (compResp.ok) {
    const comps = await compResp.json();
    if (Array.isArray(comps.seasonal)) main.seasonal = comps.seasonal;
    if (Array.isArray(comps.trend))    main.trend    = comps.trend;
    if (Array.isArray(comps.residual)) main.residual = comps.residual;
  }

  const ctxResp = await fetch(`${BACKEND}/api/context/${target}`);
  if (ctxResp.ok) {
    const ctx = await ctxResp.json();
    if (Array.isArray(ctx.agency)  && ctx.agency.length  > 0) main.agency  = ctx.agency;
    if (Array.isArray(ctx.factors) && ctx.factors.length > 0) main.factors = ctx.factors;
  }

  const gcamResp = await fetch(`${BACKEND}/api/forecast/${target}/gradcam`);
  if (gcamResp.ok) {
    const gcam = await gcamResp.json();
    if (gcam.trend_gradcam || gcam.seasonal_gradcam) main.gradcam = gcam;
  }

  return { target, data: main };
}

export function useForecast() {
  const [forecastDataList, setForecastDataList] = useState<ForecastData[]>([]);
  const [detectedTargets, setDetectedTargets]   = useState<string[]>([]);
  const [isLoading, setIsLoading]               = useState(false);
  const [notFoundTargets, setNotFoundTargets]   = useState<string[]>([]);
  const [error, setError]                       = useState<string | null>(null);

  const checkAndFetch = useCallback(async (query: string) => {
    const targets = detectTargets(query);
    setDetectedTargets(targets);
    setNotFoundTargets([]);

    if (targets.length === 0) {
      setForecastDataList([]);
      return;
    }

    setIsLoading(true);
    setError(null);
    setForecastDataList([]);

    try {
      const results = await Promise.all(targets.map(fetchOne));
      setForecastDataList(results.filter((r) => r.data).map((r) => r.data!));
      setNotFoundTargets(results.filter((r) => r.notFound).map((r) => r.target));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsLoading(false);
    }
  }, []);

  const clearForecast = useCallback(() => {
    setForecastDataList([]);
    setDetectedTargets([]);
    setNotFoundTargets([]);
    setError(null);
  }, []);

  return { forecastDataList, detectedTargets, isLoading, notFoundTargets, error, checkAndFetch, clearForecast };
}
