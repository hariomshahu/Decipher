import { useState } from 'react'

export default function DecfinderPage() {
  const [query, setQuery] = useState('')

  return (
    <div className="flex flex-col h-full">
      <div className="flex-1 flex flex-col items-center justify-center pb-20 px-4">
        <div className="w-16 h-16 rounded-2xl bg-brand-green/10 flex items-center justify-center mb-5">
          <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="#00A17D" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="11" cy="11" r="8"/>
            <line x1="21" y1="21" x2="16.65" y2="16.65"/>
          </svg>
        </div>
        <h2 className="text-xl font-semibold text-gray-900 mb-2">Decfinder</h2>
        <p className="text-sm text-gray-500 max-w-md text-center leading-relaxed mb-8">
          Search and explore the full USAID document library with advanced filters.
          Find documents by country, sector, date, and more.
        </p>

        <div className="w-full max-w-xl">
          <div className="relative">
            <svg
              width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
              strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
              className="absolute left-4 top-1/2 -translate-y-1/2 text-gray-400"
            >
              <circle cx="11" cy="11" r="8"/>
              <line x1="21" y1="21" x2="16.65" y2="16.65"/>
            </svg>
            <input
              type="text"
              value={query}
              onChange={e => setQuery(e.target.value)}
              placeholder="Search documents by title, content, or keyword..."
              className="w-full pl-12 pr-4 py-3.5 bg-white border border-gray-200 rounded-xl text-sm text-gray-900 placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-brand-green/20 focus:border-brand-green/40 transition-all"
            />
          </div>

          <div className="flex flex-wrap gap-2 mt-4 justify-center">
            {['Health', 'Education', 'Governance', 'Agriculture', 'Climate'].map(tag => (
              <button
                key={tag}
                className="px-3 py-1.5 text-xs font-medium text-gray-500 bg-white border border-gray-200 rounded-full hover:border-brand-green/40 hover:text-brand-green transition-colors"
              >
                {tag}
              </button>
            ))}
          </div>
        </div>

        <div className="mt-8 px-4 py-3 bg-amber-50 border border-amber-100 rounded-lg">
          <p className="text-xs text-amber-700">This feature is coming soon. Full document search will be available in a future update.</p>
        </div>
      </div>
    </div>
  )
}
