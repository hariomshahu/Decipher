export default function MelAgentPage() {
  return (
    <div className="flex flex-col items-center justify-center h-full pb-20 px-4">
      <div className="w-16 h-16 rounded-2xl bg-brand-green/10 flex items-center justify-center mb-5">
        <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="#00A17D" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
          <path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/>
          <polyline points="14 2 14 8 20 8"/>
          <line x1="16" y1="13" x2="8" y2="13"/>
          <line x1="16" y1="17" x2="8" y2="17"/>
          <polyline points="10 9 9 9 8 9"/>
        </svg>
      </div>
      <h2 className="text-xl font-semibold text-gray-900 mb-2">MEL Agent</h2>
      <p className="text-sm text-gray-500 max-w-md text-center leading-relaxed mb-8">
        Generate monitoring, evaluation, and learning plans powered by AI.
        Create comprehensive MEL frameworks from project documents.
      </p>

      <div className="w-full max-w-lg space-y-3">
        {[
          { icon: '📋', title: 'Generate MEL Plan', desc: 'Create a full MEL framework from your project description' },
          { icon: '📊', title: 'Indicators Library', desc: 'Browse standard development indicators by sector' },
          { icon: '🎯', title: 'Results Framework', desc: 'Build a theory of change and results chain' },
        ].map(item => (
          <button
            key={item.title}
            className="w-full flex items-start gap-4 p-4 bg-white border border-gray-100 rounded-xl hover:border-gray-200 hover:shadow-sm transition-all text-left"
          >
            <span className="text-2xl">{item.icon}</span>
            <div>
              <p className="text-sm font-medium text-gray-900">{item.title}</p>
              <p className="text-xs text-gray-400 mt-0.5">{item.desc}</p>
            </div>
          </button>
        ))}
      </div>

      <div className="mt-8 px-4 py-3 bg-amber-50 border border-amber-100 rounded-lg">
        <p className="text-xs text-amber-700">This feature is coming soon. MEL plan generation will be available in a future update.</p>
      </div>
    </div>
  )
}
