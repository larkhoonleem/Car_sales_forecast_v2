'use client';
import { ExternalLink, Globe } from 'lucide-react';
import type { SourceItem } from '@/types/research';

interface Props {
  source: SourceItem;
  index: number;
}

function getDomain(url: string): string {
  try { return new URL(url).hostname.replace('www.', ''); }
  catch { return url; }
}

function getFavicon(url: string): string {
  try { return `https://www.google.com/s2/favicons?domain=${new URL(url).origin}&sz=16`; }
  catch { return ''; }
}

export default function SourceCard({ source, index }: Props) {
  const domain  = getDomain(source.url);
  const favicon = getFavicon(source.url);

  return (
    <a
      href={source.url}
      target="_blank"
      rel="noopener noreferrer"
      className="group flex items-start gap-3 p-3 bg-white rounded-lg border border-gray-200
                 hover:border-gray-300 hover:shadow-sm transition-all duration-150"
    >
      {/* Index */}
      <span className="shrink-0 mt-0.5 w-5 h-5 rounded-full bg-gray-100 text-gray-500 text-[10px] font-bold flex items-center justify-center">
        {index + 1}
      </span>

      {/* Content */}
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1.5 mb-1">
          {favicon
            ? <img src={favicon} alt="" width={12} height={12} className="shrink-0 opacity-70" />  // eslint-disable-line @next/next/no-img-element
            : <Globe size={11} className="text-gray-300 shrink-0" />
          }
          <span className="text-[10px] text-gray-400 truncate">{domain}</span>
          <span className="text-[10px] text-blue-500 bg-blue-50 px-1.5 py-0.5 rounded-full shrink-0">웹</span>
        </div>
        <p className="text-sm text-gray-700 group-hover:text-gray-900 line-clamp-2 leading-snug transition-colors">
          {source.title || source.url}
        </p>
        {source.snippet && (
          <p className="text-xs text-gray-400 mt-1 line-clamp-2">{source.snippet}</p>
        )}
      </div>

      <ExternalLink size={12} className="shrink-0 mt-1 text-gray-300 group-hover:text-blue-500 transition-colors" />
    </a>
  );
}
