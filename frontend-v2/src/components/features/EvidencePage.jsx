export default function EvidencePage() {
  return (
    <div className="flex flex-col items-center justify-center h-full pb-20 px-4">
      <div className="w-16 h-16 rounded-2xl bg-brand-green/10 flex items-center justify-center mb-5">
        <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="#00A17D" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
          <path d="M2 3h6a4 4 0 014 4v14a3 3 0 00-3-3H2z"/>
          <path d="M22 3h-6a4 4 0 00-4 4v14a3 3 0 013-3h7z"/>
        </svg>
      </div>
      <h2 className="text-xl font-semibold text-gray-900 mb-2">Evidence</h2>
      <p className="text-sm text-gray-500 max-w-md text-center leading-relaxed mb-8">
        Evidence tracing and verification across document collections.
        Extract narratives, map actors, and detect patterns.
      </p>

      <div className="w-full max-w-lg grid grid-cols-2 gap-3">
        {[
          { icon: '🔍', title: 'Extract Narratives', desc: 'Identify key narratives from documents' },
          { icon: '🔗', title: 'Trace Evidence', desc: 'Follow evidence chains across sources' },
          { icon: '👥', title: 'Map Actors', desc: 'Identify and map stakeholder relationships' },
          { icon: '📈', title: 'Detect Patterns', desc: 'Find recurring patterns and themes' },
          { icon: '⚠️', title: 'Gap Analysis', desc: 'Identify gaps in evidence coverage' },
          { icon: '📊', title: 'Comparison', desc: 'Compare findings across collections' },
        ].map(item => (
          <button
            key={item.title}
            className="flex flex-col items-center gap-2 p-4 bg-white border border-gray-100 rounded-xl hover:border-gray-200 hover:shadow-sm transition-all text-center"
          >
            <span className="text-2xl">{item.icon}</span>
            <p className="text-sm font-medium text-gray-900">{item.title}</p>
            <p className="text-xs text-gray-400">{item.desc}</p>
          </button>
        ))}
      </div>

      <div className="mt-8 px-4 py-3 bg-amber-50 border border-amber-100 rounded-lg">
        <p className="text-xs text-amber-700">This feature is coming soon. Evidence tracing tools will be available in a future update.</p>
      </div>
    </div>
  )
}
