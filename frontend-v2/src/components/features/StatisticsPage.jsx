export default function StatisticsPage() {
  return (
    <div className="flex flex-col items-center justify-center h-full pb-20">
      <div className="w-16 h-16 rounded-2xl bg-brand-green/10 flex items-center justify-center mb-5">
        <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="#00A17D" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
          <line x1="18" y1="20" x2="18" y2="10"/>
          <line x1="12" y1="20" x2="12" y2="4"/>
          <line x1="6" y1="20" x2="6" y2="14"/>
        </svg>
      </div>
      <h2 className="text-xl font-semibold text-gray-900 mb-2">Statistics</h2>
      <p className="text-sm text-gray-500 max-w-md text-center leading-relaxed">
        Data analytics and insights across your USAID document library.
        View trends, distributions, and key metrics.
      </p>
      <div className="mt-8 grid grid-cols-3 gap-4 w-full max-w-lg">
        {[
          { label: 'Total Documents', value: '90,423', change: '+1.2%' },
          { label: 'Countries Covered', value: '127', change: '+3' },
          { label: 'Active Programs', value: '2,841', change: '+56' },
        ].map(stat => (
          <div key={stat.label} className="bg-white rounded-xl border border-gray-100 p-4 text-center">
            <p className="text-2xl font-bold text-gray-900">{stat.value}</p>
            <p className="text-xs text-gray-400 mt-1">{stat.label}</p>
            <span className="text-xs text-green-500 font-medium">{stat.change}</span>
          </div>
        ))}
      </div>
      <div className="mt-8 px-4 py-3 bg-amber-50 border border-amber-100 rounded-lg">
        <p className="text-xs text-amber-700">This feature is coming soon. Full analytics dashboard will be available in a future update.</p>
      </div>
    </div>
  )
}
