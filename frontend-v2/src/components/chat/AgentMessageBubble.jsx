import { useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import ToolCallCard from './ToolCallCard'

const markdownComponents = {
  h1: ({ children }) => (
    <h1 className="text-xl font-semibold text-gray-900 mt-4 mb-2 first:mt-0">{children}</h1>
  ),
  h2: ({ children }) => (
    <h2 className="text-lg font-semibold text-gray-900 mt-3.5 mb-1.5 first:mt-0">{children}</h2>
  ),
  h3: ({ children }) => (
    <h3 className="text-base font-semibold text-gray-900 mt-3 mb-1 first:mt-0">{children}</h3>
  ),
  h4: ({ children }) => (
    <h4 className="text-sm font-semibold text-gray-900 mt-2.5 mb-1 first:mt-0">{children}</h4>
  ),
  p: ({ children }) => (
    <p className="text-[15px] leading-[1.7] text-gray-700 mb-2 last:mb-0">{children}</p>
  ),
  ul: ({ children }) => (
    <ul className="list-disc list-outside ml-5 space-y-1 my-2">{children}</ul>
  ),
  ol: ({ children }) => (
    <ol className="list-decimal list-outside ml-5 space-y-1 my-2">{children}</ol>
  ),
  li: ({ children }) => (
    <li className="text-[15px] leading-[1.7] text-gray-700 pl-1">{children}</li>
  ),
  pre: ({ children }) => (
    <pre className="bg-gray-50 border border-gray-200 rounded-lg p-3 my-2 overflow-x-auto text-sm">{children}</pre>
  ),
  code: ({ inline, children }) => {
    if (inline) {
      return (
        <code className="bg-gray-100 text-gray-800 px-1.5 py-0.5 rounded text-[13px] font-mono">
          {children}
        </code>
      )
    }
    return <code className="text-sm text-gray-800 font-mono">{children}</code>
  },
  hr: () => <hr className="my-3 border-gray-200" />,
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noopener noreferrer" className="text-brand-green hover:underline">
      {children}
    </a>
  ),
  strong: ({ children }) => <strong className="font-semibold text-gray-900">{children}</strong>,
  em: ({ children }) => <em className="italic">{children}</em>,
  blockquote: ({ children }) => (
    <blockquote className="border-l-3 border-brand-green/30 pl-3 my-2 text-gray-600 italic">{children}</blockquote>
  ),
  table: ({ children }) => (
    <div className="overflow-x-auto my-3 rounded-lg border border-gray-200">
      <table className="min-w-full text-sm">{children}</table>
    </div>
  ),
  thead: ({ children }) => <thead className="bg-gray-50">{children}</thead>,
  tbody: ({ children }) => <tbody className="divide-y divide-gray-100">{children}</tbody>,
  tr: ({ children }) => <tr className="hover:bg-gray-50/50">{children}</tr>,
  th: ({ children }) => (
    <th className="px-3 py-2 text-left text-xs font-semibold text-gray-600 uppercase tracking-wider">{children}</th>
  ),
  td: ({ children }) => (
    <td className="px-3 py-2 text-sm text-gray-700">{children}</td>
  ),
}

function SourcesList({ sources }) {
  if (!sources?.length) return null
  return (
    <div className="mt-4 pt-3 border-t border-gray-200/60">
      <p className="text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-2">Sources</p>
      <div className="flex flex-wrap gap-1.5">
        {sources.map((source, idx) => {
          const rawId = source.id ?? idx + 1
          const idStr = String(rawId)
          const displayId = /^\d+$/.test(idStr) ? idStr : String(idx + 1)
          return (
            <span key={source.id || idx} className="inline-flex items-center max-w-full text-[12px] bg-white text-gray-600 pl-1 pr-2.5 py-1 rounded-lg border border-gray-200/80 shadow-[0_1px_2px_rgba(0,0,0,0.04)] hover:shadow-[0_2px_4px_rgba(0,0,0,0.08)] transition-shadow">
              <span className="w-5 h-5 rounded-md bg-emerald-100 text-emerald-700 text-[10px] font-bold flex items-center justify-center mr-1.5 shrink-0 overflow-hidden">
                {displayId}
              </span>
              {source.url ? (
                <a href={source.url} target="_blank" rel="noopener noreferrer" className="hover:text-emerald-700 hover:underline truncate max-w-[200px]">
                  {source.title || 'Source'}
                </a>
              ) : (
                <span className="truncate max-w-[200px]">{source.title || 'Document'}</span>
              )}
            </span>
          )
        })}
      </div>
    </div>
  )
}

const TOOL_RUNNING_TEXT = {
  knowledge_base_search: 'Searching knowledge base',
  web_search: 'Searching the web',
  document_deep_read: 'Reading document',
  web_page_read: 'Reading web page',
  batch_document_analysis: 'Analyzing documents',
  theory_of_change: 'Building theory of change',
  intervention_finder: 'Finding interventions',
  evidence_extractor: 'Extracting evidence',
  upload_analyzer: 'Analyzing upload',
}

function deriveStatusText(latestStatus, thinkingSteps, toolCalls) {
  const running = toolCalls.filter(tc => tc.status === 'running')
  if (running.length > 0) {
    const counts = {}
    running.forEach(tc => {
      const label = TOOL_RUNNING_TEXT[tc.tool] || tc.tool
      counts[label] = (counts[label] || 0) + 1
    })
    const parts = Object.entries(counts).map(([label, count]) =>
      count > 1 ? `${label} (${count})` : label
    )
    return parts.join(', ') + '...'
  }
  const done = toolCalls.filter(tc => tc.status === 'done')
  if (done.length > 0 && done.length === toolCalls.length) {
    return 'Curating final answer...'
  }
  if (latestStatus) return latestStatus
  if (thinkingSteps.length > 0) return 'Analyzing...'
  return 'Thinking...'
}

function ToolsSummary({ toolCalls }) {
  const [expanded, setExpanded] = useState(false)
  const doneCount = toolCalls.filter(tc => tc.status === 'done').length

  const labels = toolCalls.map(tc => {
    const names = {
      knowledge_base_search: 'knowledge base',
      web_search: 'web',
      document_deep_read: 'document',
      web_page_read: 'web page',
      batch_document_analysis: 'documents',
      theory_of_change: 'theory of change',
      intervention_finder: 'interventions',
      evidence_extractor: 'evidence',
      upload_analyzer: 'upload',
    }
    return names[tc.tool] || tc.tool
  })

  const unique = [...new Set(labels)]
  const summaryText = `Searched ${unique.join(' and ')}`

  return (
    <div className="mt-4 pt-3 border-t border-gray-200/60">
      <button
        onClick={() => setExpanded(!expanded)}
        className="flex items-center gap-1.5 text-[12px] text-gray-400 hover:text-gray-500 transition-colors"
      >
        <svg
          width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor"
          strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"
          className={`shrink-0 transition-transform duration-150 ${expanded ? 'rotate-90' : ''}`}
        >
          <polyline points="9 6 15 12 9 18" />
        </svg>
        <span>{summaryText}</span>
        <span className="text-gray-300">·</span>
        <span className="text-gray-300">{doneCount} step{doneCount !== 1 ? 's' : ''}</span>
      </button>
      {expanded && (
        <div className="ml-[18px] mt-1">
          {toolCalls.map((tc) => (
            <ToolCallCard
              key={tc.id}
              tool={tc.tool}
              input={tc.input}
              id={tc.id}
              status={tc.status}
              summary={tc.summary}
              details={tc.details}
            />
          ))}
        </div>
      )}
    </div>
  )
}

export default function AgentMessageBubble({ message, isActiveLoading }) {
  const { thinkingSteps = [], toolCalls = [], content, sources, latestStatus } = message

  const hasTools = toolCalls.length > 0
  const hasContent = content && content.length > 0
  const allDone = hasTools && toolCalls.every(tc => tc.status === 'done')

  return (
    <div className="flex justify-start animate-fade-in">
      <div className="max-w-[720px] w-full rounded-2xl px-5 py-4 bg-[#F7F7F9] border border-gray-100/80">
        {/* Single green dot — text changes in place */}
        {isActiveLoading && !hasContent && (
          <div className="flex items-center gap-2">
            <div className="w-1.5 h-1.5 rounded-full bg-brand-green animate-pulse shrink-0" />
            <p className="text-xs text-gray-500 transition-all duration-200">{deriveStatusText(latestStatus, thinkingSteps, toolCalls)}</p>
          </div>
        )}

        {/* Final answer */}
        {hasContent && (
          <div className="text-gray-700">
            <ReactMarkdown components={markdownComponents} remarkPlugins={[remarkGfm]}>
              {content}
            </ReactMarkdown>
          </div>
        )}

        <SourcesList sources={sources} />

        {/* Tool summary after answer */}
        {hasContent && hasTools && allDone && (
          <ToolsSummary toolCalls={toolCalls} />
        )}
      </div>
    </div>
  )
}
