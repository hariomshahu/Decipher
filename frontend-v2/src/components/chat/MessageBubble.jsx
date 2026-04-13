import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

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
    <div className="mt-3 pt-3 border-t border-gray-100">
      <p className="text-xs font-medium text-gray-500 mb-1.5">Sources</p>
      <div className="flex flex-wrap gap-1.5">
        {sources.map((source, idx) => (
          <span key={source.id || idx} className="inline-flex items-center text-xs bg-gray-50 text-gray-600 px-2 py-1 rounded-md border border-gray-100">
            <span className="font-medium text-brand-green mr-1">[{source.id || idx + 1}]</span>
            {source.url ? (
              <a href={source.url} target="_blank" rel="noopener noreferrer" className="hover:underline">
                {source.title || 'Source'}
              </a>
            ) : (
              source.title || 'Document'
            )}
          </span>
        ))}
      </div>
    </div>
  )
}

function StatusSteps({ steps, isActive }) {
  if (!steps?.length) return null
  return (
    <div className="space-y-1.5 mb-3">
      {steps.map((step, idx) => (
        <div key={idx} className="flex items-start gap-2">
          <div className="flex flex-col items-center mt-1">
            <div className={`w-1.5 h-1.5 rounded-full ${
              isActive && idx === steps.length - 1 ? 'bg-brand-green animate-pulse' : 'bg-gray-300'
            }`} />
            {idx < steps.length - 1 && <div className="w-px h-4 bg-gray-200 mt-0.5" />}
          </div>
          <p className="text-xs text-gray-500 leading-relaxed">{step}</p>
        </div>
      ))}
    </div>
  )
}

export default function MessageBubble({ message, statusSteps, isActiveLoading }) {
  if (message.role === 'system') {
    return (
      <div className="flex justify-center animate-fade-in">
        <div className="text-xs text-gray-400 bg-gray-50 px-3 py-1.5 rounded-full">
          {message.content}
        </div>
      </div>
    )
  }

  if (message.role === 'error') {
    return (
      <div className="flex justify-start animate-fade-in">
        <div className="max-w-[680px] bg-red-50 border border-red-100 text-red-600 rounded-2xl px-4 py-3 text-sm">
          {message.content}
        </div>
      </div>
    )
  }

  if (message.role === 'user') {
    return (
      <div className="flex justify-end animate-fade-in">
        <div className="max-w-[680px] rounded-2xl px-4 py-3" style={{ backgroundColor: '#E9E9E980' }}>
          <p className="text-[15px] leading-[1.6] text-gray-900 whitespace-pre-wrap">{message.content}</p>
        </div>
      </div>
    )
  }

  // Assistant message
  return (
    <div className="flex justify-start animate-fade-in">
      <div className="max-w-[680px] w-full rounded-2xl px-4 py-3" style={{ backgroundColor: '#F6F5F8' }}>
        {statusSteps?.length > 0 && (
          <StatusSteps steps={statusSteps} isActive={isActiveLoading} />
        )}
        <div className="text-gray-700">
          <ReactMarkdown components={markdownComponents} remarkPlugins={[remarkGfm]}>
            {message.content}
          </ReactMarkdown>
        </div>
        <SourcesList sources={message.sources} />
      </div>
    </div>
  )
}
