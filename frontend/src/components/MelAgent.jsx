import { useState } from 'react';

const API_BASE_URL = import.meta.env.VITE_API_URL || '';

function MelAgent() {
  const [formData, setFormData] = useState({
    program_name: '',
    description: '',
    objectives: [''],
    duration: '',
    location: '',
    target_beneficiaries: '',
    budget: '',
    sectors: [''],
    organizations: ['']
  });

  const [loading, setLoading] = useState(false);
  const [melPlan, setMelPlan] = useState(null);
  const [formattedText, setFormattedText] = useState('');
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [showJson, setShowJson] = useState(false);
  const [streamingStatus, setStreamingStatus] = useState('');
  const [statusSteps, setStatusSteps] = useState([]);
  const [sources, setSources] = useState([]);
  const [showThinkingSteps, setShowThinkingSteps] = useState(true);

  const handleInputChange = (field, value) => {
    setFormData(prev => ({
      ...prev,
      [field]: value
    }));
  };

  const handleArrayChange = (field, index, value) => {
    setFormData(prev => ({
      ...prev,
      [field]: prev[field].map((item, i) => i === index ? value : item)
    }));
  };

  const addArrayItem = (field) => {
    setFormData(prev => ({
      ...prev,
      [field]: [...prev[field], '']
    }));
  };

  const removeArrayItem = (field, index) => {
    setFormData(prev => ({
      ...prev,
      [field]: prev[field].filter((_, i) => i !== index)
    }));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    
    if (!formData.program_name || !formData.description) {
      setError('Please fill in Program Name and Description (required fields)');
      setSuccess('');
      return;
    }

    setLoading(true);
    setError('');
    setSuccess('');
    setMelPlan(null);
    setFormattedText('');
    setStreamingStatus('');
    setStatusSteps([]);
    setSources([]);

    // Prepare data for API
    const apiData = {
      program_name: formData.program_name.trim(),
      description: formData.description.trim(),
      objectives: formData.objectives.filter(obj => obj.trim()),
      duration: formData.duration.trim(),
      location: formData.location.trim(),
      target_beneficiaries: formData.target_beneficiaries.trim(),
      budget: formData.budget.trim(),
      sectors: formData.sectors.filter(s => s.trim()),
      organizations: formData.organizations.filter(o => o.trim())
    };

    try {
      const response = await fetch(`${API_BASE_URL}/api/mel/generate/stream`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify(apiData)
      });

      if (!response.ok) {
        throw new Error('Failed to start MEL plan generation');
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (line.trim() === '') continue;
          
          if (line.startsWith('data: ')) {
            try {
              const jsonStr = line.substring(6).trim();
              if (jsonStr) {
                const event = JSON.parse(jsonStr);
                
                if (event.type === 'status') {
                  setStreamingStatus(event.message);
                  setStatusSteps(prev => {
                    if (prev.includes(event.message)) {
                      return prev;
                    }
                    return [...prev, event.message];
                  });
                } else if (event.type === 'mel_plan') {
                  setMelPlan(event.mel_plan);
                  setFormattedText(event.formatted_text);
                  console.log('MEL Plan received, sources:', event.sources); // Debug
                  if (event.sources && Array.isArray(event.sources)) {
                    setSources(event.sources);
                    console.log('Sources set:', event.sources.length); // Debug
                  } else {
                    setSources([]);
                    console.log('No sources in event'); // Debug
                  }
                  setSuccess('MEL plan generated successfully!');
                  setStreamingStatus('');
                  setLoading(false);
                } else if (event.type === 'error') {
                  throw new Error(event.message);
                } else if (event.type === 'done') {
                  setLoading(false);
                  setStreamingStatus('');
                }
              }
            } catch (e) {
              console.error('Error parsing SSE data:', e, 'Line:', line);
            }
          }
        }
      }

      if (buffer.trim()) {
        if (buffer.startsWith('data: ')) {
          try {
            const jsonStr = buffer.substring(6).trim();
            if (jsonStr) {
              const event = JSON.parse(jsonStr);
              if (event.type === 'mel_plan') {
                setMelPlan(event.mel_plan);
                setFormattedText(event.formatted_text);
                console.log('MEL Plan received (buffer), sources:', event.sources); // Debug
                if (event.sources && Array.isArray(event.sources)) {
                  setSources(event.sources);
                  console.log('Sources set (buffer):', event.sources.length); // Debug
                } else {
                  setSources([]);
                  console.log('No sources in event (buffer)'); // Debug
                }
                setSuccess('MEL plan generated successfully!');
                setStreamingStatus('');
                setLoading(false);
              }
            }
          } catch (e) {
            console.error('Error parsing final SSE data:', e);
          }
        }
      }
      
    } catch (err) {
      console.error('Error generating MEL plan:', err);
      setError(`Error: ${err.message}`);
      setSuccess('');
      setLoading(false);
      setStreamingStatus('');
    }
  };

  const downloadPlan = () => {
    if (!formattedText) {
      setError('No MEL plan available to download');
      return;
    }

    const programName = melPlan?.program_overview?.program_name || 'MEL_Plan';
    const sanitizedName = programName.replace(/[^a-z0-9]/gi, '_').toLowerCase();
    const filename = `${sanitizedName}_mel_plan_${new Date().toISOString().split('T')[0]}.txt`;
    
    const blob = new Blob([formattedText], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-white to-[#00A17D]/20 py-8 px-4">
      <div className="max-w-7xl mx-auto">
        {/* Header */}
        <div className="bg-gradient-to-r from-white to-[#00A17D]/10 rounded-xl shadow-lg p-8 mb-8 text-center">
          <h1 className="text-4xl font-bold text-[#00A17D] mb-2 font-primary">MEL Agent</h1>
          <p className="text-xl text-[#3B3838] mb-2 font-primary font-medium">AI-Powered Monitoring, Evaluation & Learning Plan Generator</p>
          <p className="text-sm text-[#575A88] font-secondary">
            Generate comprehensive MEL plans following USAID, UN, and World Bank standards
          </p>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-[1fr_1.6fr] gap-8 items-start">
          {/* Input Section */}
          <div className="bg-white rounded-xl shadow-lg p-8">
            <h2 className="text-2xl font-bold text-[#00A17D] mb-6 pb-3 border-b-4 border-[#00A17D] font-primary">
              Program Information
            </h2>

            {/* Alerts */}
            {error && (
              <div className="mb-6 p-4 bg-[#da0101]/10 border-l-4 border-[#da0101] text-[#da0101] rounded font-secondary">
                {error}
              </div>
            )}
            {success && (
              <div className="mb-6 p-4 bg-[#00A17D]/10 border-l-4 border-[#00A17D] text-[#00A17D] rounded font-secondary">
                {success}
              </div>
            )}

            <div className="mb-6 p-4 bg-gradient-to-r from-[#00A17D]/10 to-[#00A17D]/5 border-l-4 border-[#00A17D] rounded text-[#00A17D] font-secondary">
              <strong className="block mb-1 font-primary">💡 Tip:</strong>
              Fill in as much information as possible. The more details you provide, the more comprehensive your MEL plan will be.
            </div>

            <form onSubmit={handleSubmit} className="space-y-6">
              {/* Program Name */}
              <div>
                <label className="block text-sm font-semibold text-[#00A17D] mb-2 font-primary">
                  Program Name *
                </label>
                <input
                  type="text"
                  value={formData.program_name}
                  onChange={(e) => handleInputChange('program_name', e.target.value)}
                  required
                  className="w-full px-4 py-3 border-2 border-[#00A17D]/30 rounded-lg focus:border-[#00A17D] focus:ring-2 focus:ring-[#00A17D]/20 outline-none transition font-secondary"
                  placeholder="e.g., Rural Health Improvement Initiative"
                />
              </div>

              {/* Description */}
              <div>
                <label className="block text-sm font-semibold text-[#00A17D] mb-2 font-primary">
                  Program Description *
                </label>
                <textarea
                  value={formData.description}
                  onChange={(e) => handleInputChange('description', e.target.value)}
                  required
                  rows="4"
                  className="w-full px-4 py-3 border-2 border-[#00A17D]/30 rounded-lg focus:border-[#00A17D] focus:ring-2 focus:ring-[#00A17D]/20 outline-none transition resize-vertical font-secondary"
                  placeholder="Describe your program, its goals, and context..."
                />
              </div>

              {/* Objectives */}
              <div>
                <label className="block text-sm font-semibold text-[#00A17D] mb-2 font-primary">
                  Program Objectives
                </label>
                {formData.objectives.map((obj, index) => (
                  <div key={index} className="flex gap-2 mb-2">
                    <input
                      type="text"
                      value={obj}
                      onChange={(e) => handleArrayChange('objectives', index, e.target.value)}
                      className="flex-1 px-4 py-3 border-2 border-[#00A17D]/30 rounded-lg focus:border-[#00A17D] focus:ring-2 focus:ring-[#00A17D]/20 outline-none transition font-secondary"
                      placeholder="Enter an objective"
                    />
                    {formData.objectives.length > 1 && (
                      <button
                        type="button"
                        onClick={() => removeArrayItem('objectives', index)}
                        className="px-4 py-3 bg-[#da0101] text-white rounded-lg hover:bg-[#da0101]/90 transition font-secondary"
                      >
                        Remove
                      </button>
                    )}
                  </div>
                ))}
                <button
                  type="button"
                  onClick={() => addArrayItem('objectives')}
                  className="mt-2 px-4 py-2 bg-gradient-to-r from-[#00A17D] to-[#00A17D]/90 text-white rounded-lg hover:from-[#00A17D]/90 hover:to-[#00A17D] transition font-semibold font-primary"
                >
                  + Add Objective
                </button>
              </div>

              {/* Duration */}
              <div>
                <label className="block text-sm font-semibold text-[#00A17D] mb-2 font-primary">
                  Program Duration
                </label>
                <input
                  type="text"
                  value={formData.duration}
                  onChange={(e) => handleInputChange('duration', e.target.value)}
                  className="w-full px-4 py-3 border-2 border-gray-200 rounded-lg focus:border-indigo-500 focus:ring-2 focus:ring-indigo-200 outline-none transition"
                  placeholder="e.g., 3 years (2024-2027)"
                />
              </div>

              {/* Location */}
              <div>
                <label className="block text-sm font-semibold text-[#00A17D] mb-2 font-primary">
                  Program Location
                </label>
                <input
                  type="text"
                  value={formData.location}
                  onChange={(e) => handleInputChange('location', e.target.value)}
                  className="w-full px-4 py-3 border-2 border-gray-200 rounded-lg focus:border-indigo-500 focus:ring-2 focus:ring-indigo-200 outline-none transition"
                  placeholder="e.g., Kenya, Tanzania, Uganda"
                />
              </div>

              {/* Target Beneficiaries */}
              <div>
                <label className="block text-sm font-semibold text-[#00A17D] mb-2 font-primary">
                  Target Beneficiaries
                </label>
                <textarea
                  value={formData.target_beneficiaries}
                  onChange={(e) => handleInputChange('target_beneficiaries', e.target.value)}
                  rows="3"
                  className="w-full px-4 py-3 border-2 border-[#00A17D]/30 rounded-lg focus:border-[#00A17D] focus:ring-2 focus:ring-[#00A17D]/20 outline-none transition resize-vertical font-secondary"
                  placeholder="Describe who will benefit from this program..."
                />
              </div>

              {/* Budget */}
              <div>
                <label className="block text-sm font-semibold text-[#00A17D] mb-2 font-primary">
                  Budget (Optional)
                </label>
                <input
                  type="text"
                  value={formData.budget}
                  onChange={(e) => handleInputChange('budget', e.target.value)}
                  className="w-full px-4 py-3 border-2 border-gray-200 rounded-lg focus:border-indigo-500 focus:ring-2 focus:ring-indigo-200 outline-none transition"
                  placeholder="e.g., $2.5 million USD"
                />
              </div>

              {/* Sectors */}
              <div>
                <label className="block text-sm font-semibold text-[#00A17D] mb-2 font-primary">
                  Sectors
                </label>
                {formData.sectors.map((sector, index) => (
                  <div key={index} className="flex gap-2 mb-2">
                    <input
                      type="text"
                      value={sector}
                      onChange={(e) => handleArrayChange('sectors', index, e.target.value)}
                      className="flex-1 px-4 py-3 border-2 border-[#00A17D]/30 rounded-lg focus:border-[#00A17D] focus:ring-2 focus:ring-[#00A17D]/20 outline-none transition font-secondary"
                      placeholder="e.g., Health, Education"
                    />
                    {formData.sectors.length > 1 && (
                      <button
                        type="button"
                        onClick={() => removeArrayItem('sectors', index)}
                        className="px-4 py-3 bg-[#da0101] text-white rounded-lg hover:bg-[#da0101]/90 transition font-secondary"
                      >
                        Remove
                      </button>
                    )}
                  </div>
                ))}
                <button
                  type="button"
                  onClick={() => addArrayItem('sectors')}
                  className="mt-2 px-4 py-2 bg-gradient-to-r from-[#00A17D] to-[#00A17D]/90 text-white rounded-lg hover:from-[#00A17D]/90 hover:to-[#00A17D] transition font-semibold font-primary"
                >
                  + Add Sector
                </button>
              </div>

              {/* Organizations */}
              <div>
                <label className="block text-sm font-semibold text-[#00A17D] mb-2 font-primary">
                  Implementing Organizations
                </label>
                {formData.organizations.map((org, index) => (
                  <div key={index} className="flex gap-2 mb-2">
                    <input
                      type="text"
                      value={org}
                      onChange={(e) => handleArrayChange('organizations', index, e.target.value)}
                      className="flex-1 px-4 py-3 border-2 border-[#00A17D]/30 rounded-lg focus:border-[#00A17D] focus:ring-2 focus:ring-[#00A17D]/20 outline-none transition font-secondary"
                      placeholder="Organization name"
                    />
                    {formData.organizations.length > 1 && (
                      <button
                        type="button"
                        onClick={() => removeArrayItem('organizations', index)}
                        className="px-4 py-3 bg-[#da0101] text-white rounded-lg hover:bg-[#da0101]/90 transition font-secondary"
                      >
                        Remove
                      </button>
                    )}
                  </div>
                ))}
                <button
                  type="button"
                  onClick={() => addArrayItem('organizations')}
                  className="mt-2 px-4 py-2 bg-gradient-to-r from-[#00A17D] to-[#00A17D]/90 text-white rounded-lg hover:from-[#00A17D]/90 hover:to-[#00A17D] transition font-semibold font-primary"
                >
                  + Add Organization
                </button>
              </div>

              {/* Submit Button */}
              <button
                type="submit"
                disabled={loading}
                className="w-full bg-gradient-to-r from-[#00A17D] to-[#00A17D]/90 text-white py-4 rounded-lg font-semibold text-lg hover:from-[#00A17D]/90 hover:to-[#00A17D] disabled:opacity-60 disabled:cursor-not-allowed transition transform hover:-translate-y-1 hover:shadow-lg font-primary"
              >
                {loading ? (
                  <span className="flex items-center justify-center">
                    <svg className="animate-spin -ml-1 mr-3 h-5 w-5 text-white" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                    </svg>
                    Generating MEL plan...
                  </span>
                ) : (
                  'Generate MEL Plan'
                )}
              </button>

              {loading && streamingStatus && (
                <div className="mt-4 p-4 bg-gradient-to-r from-[#00A17D]/10 to-[#00A17D]/5 border border-[#00A17D]/30 rounded-lg">
                  <div className="flex items-center gap-2 mb-2">
                    <svg className="animate-spin h-4 w-4 text-[#00A17D]" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                    </svg>
                    <span className="text-sm font-medium text-[#00A17D] font-primary">{streamingStatus}</span>
                  </div>
                  {statusSteps.length > 0 && (
                    <div className="mt-3 space-y-2">
                      {statusSteps.map((step, idx) => (
                        <div key={idx} className="text-xs text-[#575A88] flex items-start gap-2 font-secondary">
                          <svg className="w-4 h-4 text-[#00A17D] flex-shrink-0 mt-0.5" fill="currentColor" viewBox="0 0 20 20">
                            <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clipRule="evenodd" />
                          </svg>
                          <span className="flex-1">{step}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </form>
          </div>

          {/* Output Section */}
          <div className="bg-white rounded-xl shadow-lg p-8">
            <h2 className="text-2xl font-bold text-gray-800 mb-6 pb-3 border-b-4 border-indigo-600">
              Generated MEL Plan
            </h2>

            {/* Thinking Steps */}
            {showThinkingSteps && statusSteps.length > 0 && !loading && (
              <div className="mb-6 p-4 bg-gradient-to-r from-[#00A17D]/10 to-[#00A17D]/5 border border-[#00A17D]/30 rounded-lg">
                <h3 className="font-semibold text-[#00A17D] mb-3 flex items-center gap-2 font-primary">
                  <svg className="w-5 h-5 text-[#00A17D]" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9.663 17h4.673M12 3v1m6.364 1.636l-.707.707M21 12h-1M4 12H3m3.343-5.657l-.707-.707m2.828 9.9a5 5 0 117.072 0l-.548.547A3.374 3.374 0 0014 18.469V19a2 2 0 11-4 0v-.531c0-.895-.356-1.754-.988-2.386l-.548-.547z" />
                  </svg>
                  Thinking Process ({statusSteps.length} steps)
                </h3>
                <div className="space-y-2">
                  {statusSteps.map((step, idx) => (
                    <div key={idx} className="text-sm text-[#3B3838] flex items-start gap-2 font-secondary">
                      <div className="flex-shrink-0 w-5 h-5 rounded-full bg-[#00A17D]/20 text-[#00A17D] flex items-center justify-center text-xs font-semibold mt-0.5 font-primary">
                        {idx + 1}
                      </div>
                      <div className="flex-1">{step}</div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {!formattedText && !loading ? (
              <div className="text-center py-20 text-[#575A88]">
                <div className="text-6xl mb-4">📋</div>
                <p className="text-lg mb-2 text-[#00A17D] font-primary font-semibold">Your MEL plan will appear here</p>
                <p className="text-sm font-secondary">Fill in the form and click "Generate MEL Plan" to get started</p>
              </div>
            ) : formattedText ? (
              <div>
                <div className="bg-gray-50 rounded-lg p-6 max-h-[600px] overflow-y-auto font-mono text-xs whitespace-pre-wrap break-words border-2 border-gray-200">
                  {formattedText}
                </div>

                <div className="flex gap-4 mt-6">
                  <button
                    onClick={downloadPlan}
                    className="flex-1 bg-gradient-to-r from-[#00A17D] to-[#00A17D]/90 text-white py-3 rounded-lg font-semibold hover:from-[#00A17D]/90 hover:to-[#00A17D] transition transform hover:-translate-y-1 font-primary"
                  >
                    📥 Download as Text
                  </button>
                  <button
                    onClick={() => setShowJson(!showJson)}
                    className="flex-1 bg-gradient-to-r from-[#575A88] to-[#575A88]/90 text-white py-3 rounded-lg font-semibold hover:from-[#575A88]/90 hover:to-[#575A88] transition transform hover:-translate-y-1 font-primary"
                  >
                    📋 {showJson ? 'Hide' : 'View'} JSON
                  </button>
                </div>

                {showJson && melPlan && (
                  <div className="mt-4 bg-gray-900 text-gray-100 rounded-lg p-6 max-h-[600px] overflow-y-auto font-mono text-xs whitespace-pre-wrap break-words">
                    {JSON.stringify(melPlan, null, 2)}
                  </div>
                )}

                {/* Sources Section - Shown AFTER MEL plan content */}
                <div className="mt-6 border-t border-gray-200 pt-4">
                  <div className="flex items-center justify-between mb-3">
                    <p className="text-xs font-semibold text-[#575A88] font-secondary">
                      Sources: Similar Programs & MEL Plans from Knowledge Base ({sources && sources.length ? sources.length : 0})
                    </p>
                    <button
                      onClick={() => setShowThinkingSteps(!showThinkingSteps)}
                      className="text-xs text-[#00A17D] hover:text-[#00A17D]/80 font-primary"
                    >
                      {showThinkingSteps ? 'Hide' : 'Show'} Thinking Steps
                    </button>
                  </div>
                  {sources && sources.length > 0 ? (
                    <>
                      <div className="space-y-2 max-h-96 overflow-y-auto pr-2">
                        {sources.map((source, idx) => (
                          <div key={source.id || idx} className="text-xs bg-[#00A17D]/5 rounded p-2">
                            <div className="flex items-start justify-between">
                              <div className="flex-1">
                                <span className="font-medium text-[#00A17D]">[{source.id || idx + 1}]</span>
                                <span className="ml-2 text-[#3B3838] font-secondary">{source.title || 'Document'}</span>
                                {source.url && (
                                  <a
                                    href={source.url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="ml-2 text-[#00A17D] hover:text-[#00A17D]/80 hover:underline"
                                  >
                                    View
                                  </a>
                                )}
                              </div>
                              {source.score && (
                                <span className="text-[#575A88] text-xs ml-2 font-secondary">
                                  {(source.score * 100).toFixed(1)}% match
                                </span>
                              )}
                            </div>
                            {source.excerpt && (
                              <p className="text-[#3B3838] mt-1 text-xs line-clamp-2 font-secondary">{source.excerpt}</p>
                            )}
                          </div>
                        ))}
                      </div>
                      <p className="text-xs text-gray-500 mt-3 italic">
                        💡 These documents were used to inform the MEL plan based on similar programs and contexts
                      </p>
                    </>
                  ) : (
                    <div className="text-xs text-[#575A88] italic bg-[#00A17D]/5 p-3 rounded font-secondary">
                      <p>ℹ️ No similar programs found in knowledge base. MEL plan generated using industry best practices (USAID, UN, World Bank standards).</p>
                    </div>
                  )}
                </div>
              </div>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  );
}

export default MelAgent;

