export default function FarAgentPage() {
  return (
    <div className="flex flex-col items-center justify-center h-full pb-20 px-4">
      <div className="w-16 h-16 rounded-2xl bg-brand-green/10 flex items-center justify-center mb-5">
        <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="#00A17D" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>
        </svg>
      </div>
      <h2 className="text-xl font-semibold text-gray-900 mb-2">FAR Agent</h2>
      <p className="text-sm text-gray-500 max-w-md text-center leading-relaxed mb-8">
        Federal Acquisition Regulation compliance assistant.
        Get instant answers on procurement rules and regulations.
      </p>

      <div className="w-full max-w-lg space-y-3">
        {[
          { icon: '⚖️', title: 'Compliance Check', desc: 'Verify contract documents against FAR requirements' },
          { icon: '📑', title: 'Generate Checklist', desc: 'Create compliance checklists for procurement actions' },
          { icon: '💰', title: 'Cost Allowability', desc: 'Check if specific costs are allowable under FAR' },
          { icon: '💬', title: 'Ask FAR Expert', desc: 'Chat with an AI expert on federal acquisition regulations' },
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
        <p className="text-xs text-amber-700">This feature is coming soon. FAR compliance tools will be available in a future update.</p>
      </div>
    </div>
  )
}
