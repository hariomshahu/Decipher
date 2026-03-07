export default function AnalysisPage() {
  return (
    <div className="flex flex-col items-center justify-center h-full pb-20 px-4">
      <div className="w-16 h-16 rounded-2xl bg-brand-green/10 flex items-center justify-center mb-5">
        <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="#00A17D" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
          <polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>
        </svg>
      </div>
      <h2 className="text-xl font-semibold text-gray-900 mb-2">Analysis</h2>
      <p className="text-sm text-gray-500 max-w-md text-center leading-relaxed mb-8">
        Deep document analysis with AI-powered insights.
        Upload project documents and run structured queries across them.
      </p>

      <div className="w-full max-w-lg">
        <div className="bg-white border border-gray-100 rounded-xl p-6">
          <h3 className="text-sm font-semibold text-gray-900 mb-4">How it works</h3>
          <div className="space-y-4">
            {[
              { step: '1', title: 'Create a Project', desc: 'Group related documents into a project workspace' },
              { step: '2', title: 'Upload Documents', desc: 'Add PDFs, DOCX, or text files to your project' },
              { step: '3', title: 'Index & Analyze', desc: 'AI indexes your documents for deep analysis' },
              { step: '4', title: 'Query Insights', desc: 'Ask questions and get structured answers across all docs' },
            ].map(item => (
              <div key={item.step} className="flex items-start gap-3">
                <div className="w-7 h-7 rounded-full bg-brand-green/10 flex items-center justify-center text-xs font-bold text-brand-green shrink-0">
                  {item.step}
                </div>
                <div>
                  <p className="text-sm font-medium text-gray-900">{item.title}</p>
                  <p className="text-xs text-gray-400 mt-0.5">{item.desc}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="mt-8 px-4 py-3 bg-amber-50 border border-amber-100 rounded-lg">
        <p className="text-xs text-amber-700">This feature is coming soon. Document analysis tools will be available in a future update.</p>
      </div>
    </div>
  )
}
