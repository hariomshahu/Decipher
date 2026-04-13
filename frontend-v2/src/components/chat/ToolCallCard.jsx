import { useState } from 'react'

const TOOL_LABELS = {
  knowledge_base_search: 'Knowledge Base Search',
  web_search: 'Web Search',
  document_deep_read: 'Document Deep Read',
  theory_of_change: 'Theory of Change',
  intervention_finder: 'Intervention Finder',
  evidence_extractor: 'Evidence Extractor',
  upload_analyzer: 'Upload Analyzer',
  web_page_read: 'Web Page Read',
  batch_document_analysis: 'Deep Document Analysis',
}

function InputSummary({ tool, input }) {
  if (!input) return null
  if (tool === 'knowledge_base_search' || tool === 'web_search') {
    return <span>"{input.query}"</span>
  }
  if (tool === 'document_deep_read') {
    const fname = (input.s3_key || '').split('/').pop()
    return <span>{fname || input.s3_key}</span>
  }
  if (tool === 'web_page_read') {
    const url = input.url || ''
    const short = url.length > 50 ? url.substring(0, 50) + '...' : url
    return <span>{short}</span>
  }
  if (tool === 'batch_document_analysis') {
    return <span>Analyzing {input.documents || '?'} documents</span>
  }
  return null
}

function KBResultCard({ result, index }) {
  const countries = Array.isArray(result.country) ? result.country.join(', ') : result.country || ''
  const TitleTag = result.url ? 'a' : 'p'
  const titleProps = result.url
    ? { href: result.url, target: '_blank', rel: 'noopener noreferrer', className: 'text-[12px] font-medium text-emerald-700 hover:underline leading-snug cursor-pointer' }
    : { className: 'text-[12px] font-medium text-gray-700 leading-snug' }

  return (
    <div className="flex items-start gap-2 py-1.5 border-b border-gray-100 last:border-0">
      <span className="shrink-0 text-[10px] text-gray-400 font-medium mt-0.5 w-4 text-right">{index}</span>
      <div className="min-w-0 flex-1">
        <TitleTag {...titleProps}>{result.doc_title}</TitleTag>
        {result.text_preview && (
          <p className="text-[11px] text-gray-400 mt-0.5 leading-relaxed line-clamp-1">{result.text_preview}</p>
        )}
      </div>
    </div>
  )
}

function WebResultCard({ result }) {
  return (
    <div className="flex items-start gap-2 py-1.5 border-b border-gray-100 last:border-0">
      <div className="min-w-0 flex-1">
        <a href={result.url} target="_blank" rel="noopener noreferrer" className="text-[12px] font-medium text-sky-700 hover:underline leading-snug">
          {result.title}
        </a>
        {result.url && (
          <span className="text-[10px] text-gray-300 ml-1.5">{result.url.replace(/^https?:\/\//, '').split('/')[0]}</span>
        )}
        {result.snippet && (
          <p className="text-[11px] text-gray-400 mt-0.5 leading-relaxed line-clamp-1">{result.snippet}</p>
        )}
      </div>
    </div>
  )
}

function ToolDetails({ tool, details }) {
  if (!details || typeof details !== 'object') return null

  if (tool === 'knowledge_base_search' && details.results?.length) {
    return (
      <div className="mt-1.5">
        {details.results.map((r, i) => (
          <KBResultCard key={i} result={r} index={r.rank || i + 1} />
        ))}
      </div>
    )
  }

  if (tool === 'web_search' && details.results?.length) {
    return (
      <div className="mt-1.5">
        {details.results.map((r, i) => (
          <WebResultCard key={i} result={r} />
        ))}
      </div>
    )
  }

  if (tool === 'web_page_read' || tool === 'document_deep_read') {
    return null
  }

  if (tool === 'batch_document_analysis') {
    return (
      <div className="mt-1.5">
        <p className="text-[11px] text-gray-400">Analyzed {details.documents_analyzed || '?'} documents</p>
        {details.analysis_preview && (
          <p className="text-[11px] text-gray-500 mt-1 leading-relaxed whitespace-pre-wrap">{details.analysis_preview}</p>
        )}
      </div>
    )
  }

  return null
}

export default function ToolCallCard({ tool, input, id, status, summary, details }) {
  const [expanded, setExpanded] = useState(false)
  const label = TOOL_LABELS[tool] || tool
  const isRunning = status === 'running'

  return (
    <div className="py-0.5 animate-fade-in">
      <button
        onClick={() => !isRunning && setExpanded(!expanded)}
        className="flex items-center gap-1.5 text-left group"
      >
        {isRunning ? (
          <span className="shrink-0 w-3 h-3 border-2 border-gray-300 border-t-gray-500 rounded-full animate-spin" />
        ) : (
          <svg
            width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor"
            strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"
            className={`shrink-0 text-gray-400 transition-transform duration-150 ${expanded ? 'rotate-90' : ''}`}
          >
            <polyline points="9 6 15 12 9 18" />
          </svg>
        )}
        <span className="text-[12px] font-medium text-gray-500 group-hover:text-gray-700 transition-colors">
          {label}
        </span>
        <span className="text-[12px] text-gray-400 truncate max-w-[300px]">
          <InputSummary tool={tool} input={input} />
        </span>
      </button>

      {!isRunning && summary && !expanded && (
        <p className="text-[11px] text-gray-400 ml-[22px] mt-0.5 truncate">{summary}</p>
      )}

      {expanded && (
        <div className="ml-[22px] mt-1">
          {summary && <p className="text-[11px] text-gray-500 mb-1">{summary}</p>}
          <ToolDetails tool={tool} details={details} />
        </div>
      )}
    </div>
  )
}
