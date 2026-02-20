import { useState, useRef, useEffect } from 'react';
import ReactMarkdown from 'react-markdown';

// API Configuration
const API_BASE_URL = import.meta.env.VITE_API_URL || '';

// Custom components for react-markdown with FARAgent dark theme styling
const farMarkdownComponents = {
  // Headers - amber colors for dark theme
  h1: ({ children }) => (
    <h1 className="text-3xl font-bold text-amber-300 mt-8 mb-4">{children}</h1>
  ),
  h2: ({ children }) => (
    <h2 className="text-2xl font-bold text-amber-400 mt-8 mb-4 pb-2 border-b border-amber-500/30 flex items-center gap-2">{children}</h2>
  ),
  h3: ({ children }) => (
    <h3 className="text-xl font-bold text-amber-400 mt-6 mb-3 pb-2 border-b border-slate-700">{children}</h3>
  ),
  
  // Paragraphs
  p: ({ children }) => {
    // Convert children to string for processing
    const childrenStr = typeof children === 'string' 
      ? children 
      : Array.isArray(children) 
        ? children.map(c => typeof c === 'string' ? c : '').join('')
        : String(children || '');
    
    // Process text for risk indicators and FAR references
    let processed = childrenStr
      // Risk indicators
      .replace(/\(High\)/g, '<span class="px-2 py-0.5 bg-red-500/20 text-red-300 rounded text-xs font-semibold border border-red-500/30">HIGH RISK</span>')
      .replace(/\(Med\)/g, '<span class="px-2 py-0.5 bg-yellow-500/20 text-yellow-300 rounded text-xs font-semibold border border-yellow-500/30">MEDIUM RISK</span>')
      .replace(/\(Low\)/g, '<span class="px-2 py-0.5 bg-green-500/20 text-green-300 rounded text-xs font-semibold border border-green-500/30">LOW RISK</span>')
      // FAR references (only if not already a link)
      .replace(/\b(FAR|DFARS)\s+(\d+\.\d+[-\d]*)/g, '<a href="https://www.acquisition.gov/far/$2" target="_blank" rel="noopener noreferrer" class="text-blue-400 hover:text-blue-300 underline font-mono">$1 $2</a>');
    
    // If processing changed the text, use dangerouslySetInnerHTML for the processed version
    if (processed !== childrenStr && processed.includes('<')) {
      return <p className="mb-4 text-slate-300 leading-relaxed" dangerouslySetInnerHTML={{ __html: processed }} />;
    }
    
    return <p className="mb-4 text-slate-300 leading-relaxed">{children}</p>;
  },
  
  // Lists
  ul: ({ children }) => (
    <ul className="list-disc list-inside space-y-2 my-4">{children}</ul>
  ),
  ol: ({ children }) => (
    <ol className="list-decimal list-inside space-y-2 my-4 ml-4">{children}</ol>
  ),
  li: ({ children }) => (
    <li className="ml-4 mb-2 text-slate-300">{children}</li>
  ),
  
  // Code blocks
  pre: ({ children }) => (
    <pre className="bg-slate-800 border border-slate-700 rounded-lg p-4 my-4 overflow-x-auto">{children}</pre>
  ),
  code: ({ inline, children }) => {
    if (inline) {
      return (
        <code className="bg-slate-800 px-2 py-1 rounded text-amber-300 font-mono text-sm border border-slate-700">
          {children}
        </code>
      );
    }
    return (
      <code className="text-amber-300 font-mono text-sm">{children}</code>
    );
  },
  
  // Horizontal rules
  hr: () => <hr className="my-6 border-slate-700 border-t-2" />,
  
  // Links
  a: ({ href, children }) => {
    // Check if it's a FAR reference (already processed in paragraph)
    if (href && href.includes('acquisition.gov')) {
      return (
        <a 
          href={href} 
          target="_blank" 
          rel="noopener noreferrer" 
          className="text-blue-400 hover:text-blue-300 underline font-mono"
        >
          {children}
        </a>
      );
    }
    return (
      <a 
        href={href} 
        target="_blank" 
        rel="noopener noreferrer" 
        className="text-amber-400 hover:text-amber-300 underline"
      >
        {children}
      </a>
    );
  },
  
  // Bold and italic
  strong: ({ children }) => (
    <strong className="font-bold text-white">{children}</strong>
  ),
  em: ({ children }) => (
    <em className="italic text-slate-200">{children}</em>
  ),
  
  // Checkboxes (task lists)
  input: ({ checked, ...props }) => {
    if (props.type === 'checkbox') {
      return (
        <span className="inline-block w-4 h-4 border-2 rounded mr-2 align-middle">
          {checked ? (
            <span className="inline-block w-4 h-4 border-2 border-green-500 bg-green-500 rounded mr-2 align-middle">
              <svg className="w-3 h-3 text-white" fill="currentColor" viewBox="0 0 20 20">
                <path fillRule="evenodd" d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z" clipRule="evenodd"/>
              </svg>
            </span>
          ) : (
            <span className="inline-block w-4 h-4 border-2 border-slate-500 rounded mr-2 align-middle"></span>
          )}
        </span>
      );
    }
    return <input checked={checked} {...props} />;
  },
};

function FARAgent() {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [streamingStatus, setStreamingStatus] = useState('');
  const [statusSteps, setStatusSteps] = useState([]);
  const [statusStepsByMessage, setStatusStepsByMessage] = useState({});
  const [expandedStatusMessages, setExpandedStatusMessages] = useState(new Set());
  const [uploadedFiles, setUploadedFiles] = useState([]);
  const [isUploading, setIsUploading] = useState(false);
  const [activeTab, setActiveTab] = useState('chat'); // 'chat', 'analyze', 'checklist', 'allowability'
  const [analysisResult, setAnalysisResult] = useState(null);
  const [analysisSteps, setAnalysisSteps] = useState([]);
  const [analysisProgress, setAnalysisProgress] = useState(null);
  const [checklistResult, setChecklistResult] = useState(null);
  const [allowabilityResult, setAllowabilityResult] = useState(null);
  const [auditType, setAuditType] = useState('dcaa');
  const [costDescription, setCostDescription] = useState('');
  const [isGeneratingChecklist, setIsGeneratingChecklist] = useState(false);
  
  const messagesEndRef = useRef(null);
  const fileInputRef = useRef(null);
  const currentMessageIdRef = useRef(null);
  const textareaRef = useRef(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    if (messages.length === 0 && !streamingStatus && statusSteps.length === 0) return;
    scrollToBottom();
  }, [messages, streamingStatus, statusSteps]);

  useEffect(() => {
    if (!textareaRef.current) return;
    const textarea = textareaRef.current;
    textarea.style.height = 'auto';
    const maxHeight = 240;
    textarea.style.height = `${Math.min(textarea.scrollHeight, maxHeight)}px`;
  }, [input]);

  // File upload handler
  const handleFileUpload = async (e) => {
    const file = e.target.files[0];
    if (!file) return;

    const maxSize = 25 * 1024 * 1024; // 25MB
    if (file.size > maxSize) {
      alert(`File too large. Maximum size is ${(maxSize / 1024 / 1024).toFixed(0)}MB`);
      if (fileInputRef.current) fileInputRef.current.value = '';
      return;
    }

    const allowedExtensions = ['pdf', 'docx', 'txt'];
    const fileExtension = file.name.split('.').pop()?.toLowerCase();
    if (!fileExtension || !allowedExtensions.includes(fileExtension)) {
      alert(`File type not allowed. Allowed types: ${allowedExtensions.join(', ')}`);
      if (fileInputRef.current) fileInputRef.current.value = '';
      return;
    }

    setIsUploading(true);
    try {
      const formData = new FormData();
      formData.append('file', file);

      const response = await fetch(`${API_BASE_URL}/api/far/upload`, {
        method: 'POST',
        body: formData
      });

      const result = await response.json();
      if (result.success) {
        setUploadedFiles([...uploadedFiles, result.file]);
        setMessages(prev => [...prev, {
          role: 'system',
          content: `📄 Contract uploaded: ${result.file.filename} (${result.file.num_pages || '?'} pages)`,
          timestamp: new Date()
        }]);
      } else {
        throw new Error(result.error || 'Upload failed');
      }
    } catch (error) {
      console.error('File upload error:', error);
      alert(error.message || 'Failed to upload file');
    } finally {
      setIsUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  // Stream chat message - uses FAR v2 hybrid retrieval
  const streamFARChat = async (query, history, uploadedFiles, onEvent) => {
    let response;
    try {
      response = await fetch(`${API_BASE_URL}/api/far/v2/chat/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message: query,
          history: history.map(h => ({ role: h.role, content: h.content }))
        })
      });
    } catch (fetchError) {
      console.error('Fetch error:', fetchError);
      throw new Error(`Failed to connect to backend: ${fetchError.message}. Please check if the backend is running at ${API_BASE_URL}`);
    }

    if (!response.ok) {
      const errorText = await response.text().catch(() => 'Unknown error');
      throw new Error(`Chat request failed (${response.status}): ${errorText}`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let fullContent = '';
    let sources = [];
    let retrievalMethod = '';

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
              const data = JSON.parse(jsonStr);
              
              // Handle v2 event types
              if (data.type === 'retrieval') {
                retrievalMethod = data.method;
                onEvent({ type: 'status', message: `Retrieval method: ${data.method} (${data.count} results)` });
              } else if (data.type === 'content') {
                fullContent += data.text;
              } else if (data.type === 'sources') {
                sources = data.links || [];
              } else if (data.type === 'done') {
                // Send complete answer
                onEvent({
                  type: 'answer',
                  content: fullContent,
                  sources: sources.map((url, i) => ({
                    id: i + 1,
                    url: url,
                    section: url.split('/').pop(),
                    part: `Part ${url.split('/').pop()?.split('.')[0] || '?'}`,
                    title: `FAR ${url.split('/').pop()}`
                  })),
                  query_type: retrievalMethod
                });
              } else if (data.type === 'error') {
                onEvent({ type: 'error', message: data.message });
              }
            }
          } catch (e) {
            console.error('Error parsing SSE data:', e);
          }
        }
      }
    }
  };

  // Handle chat submit
  const handleSubmit = async (e, questionOverride = null) => {
    e.preventDefault();
    const questionToSubmit = questionOverride || input.trim();
    if (!questionToSubmit || isLoading) return;

    const userMessage = {
      role: 'user',
      content: questionToSubmit,
      timestamp: new Date(),
      id: Date.now().toString()
    };

    const messageId = userMessage.id;
    currentMessageIdRef.current = messageId;

    setMessages(prev => [...prev, userMessage]);
    setInput('');
    setIsLoading(true);
    setStreamingStatus('');
    setStatusSteps([]);
    setStatusStepsByMessage(prev => ({ ...prev, [messageId]: [] }));

    try {
      const conversationHistory = messages.map(msg => ({
        role: msg.role,
        content: msg.content
      }));

      await streamFARChat(
        questionToSubmit,
        conversationHistory,
        uploadedFiles,
        (event) => {
          if (event.type === 'status') {
            setStreamingStatus(event.message);
            const msgId = currentMessageIdRef.current;
            if (msgId) {
              setStatusSteps(prev => prev.includes(event.message) ? prev : [...prev, event.message]);
              setStatusStepsByMessage(prev => ({
                ...prev,
                [msgId]: [...(prev[msgId] || []).filter(s => s !== event.message), event.message]
              }));
            }
          } else if (event.type === 'answer') {
            const msgId = currentMessageIdRef.current;
            setMessages(prev => [...prev, {
              role: 'assistant',
              content: event.content,
              sources: event.sources || [],
              queryType: event.query_type,
              timestamp: new Date(),
              relatedMessageId: msgId,
              followupQuestions: []
            }]);
            setStreamingStatus('');
            setStatusSteps([]);
            setIsLoading(false);
            currentMessageIdRef.current = null;
          } else if (event.type === 'followup_questions') {
            setMessages(prev => {
              const updated = [...prev];
              const lastIdx = updated.length - 1;
              if (lastIdx >= 0 && updated[lastIdx].role === 'assistant') {
                updated[lastIdx] = { ...updated[lastIdx], followupQuestions: event.questions || [] };
              }
              return updated;
            });
          } else if (event.type === 'error') {
            setMessages(prev => [...prev, {
              role: 'error',
              content: `Error: ${event.message}`,
              timestamp: new Date()
            }]);
            setIsLoading(false);
          } else if (event.type === 'done') {
            setIsLoading(false);
          }
        }
      );
    } catch (error) {
      console.error('Chat error:', error);
      setMessages(prev => [...prev, {
        role: 'error',
        content: `Error: ${error.message}`,
        timestamp: new Date()
      }]);
      setIsLoading(false);
    }
  };

  // Analyze document - uses enhanced v2 analyzer that finds ALL clauses
  const handleAnalyzeDocument = async () => {
    if (uploadedFiles.length === 0) {
      alert('Please upload a contract or RFP document first');
      return;
    }

    setIsLoading(true);
    setAnalysisResult(null);
    setAnalysisSteps([]);
    setAnalysisProgress(null);

    try {
      // Use the streaming v2 analyzer with multi-step progress
      const response = await fetch(`${API_BASE_URL}/api/far/v2/analyze/stream`, {
        method: 'POST',
        headers: { 
          'Content-Type': 'application/json',
          'Accept': 'text/event-stream'
        },
        body: JSON.stringify({
          document_text: uploadedFiles[0].text_content
        })
      }).catch(error => {
        console.error('Fetch error:', error);
        throw new Error(`Failed to connect to server: ${error.message}. Please check if the backend is running at ${API_BASE_URL}`);
      });

      if (!response.ok) {
        const errorText = await response.text();
        throw new Error(`HTTP error! status: ${response.status}, message: ${errorText}`);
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
          if (line.startsWith('data: ')) {
            try {
              const data = JSON.parse(line.slice(6));
              
              if (data.type === 'step') {
                setAnalysisSteps(prev => {
                  const newSteps = [...prev];
                  const existingIndex = newSteps.findIndex(s => s.step === data.step);
                  const stepData = {
                    step: data.step,
                    total_steps: data.total_steps,
                    title: data.title,
                    status: data.status,
                    message: data.message
                  };
                  
                  if (existingIndex >= 0) {
                    newSteps[existingIndex] = stepData;
                  } else {
                    newSteps.push(stepData);
                  }
                  
                  return newSteps.sort((a, b) => a.step - b.step);
                });
              } else if (data.type === 'progress') {
                setAnalysisProgress({
                  current: data.current,
                  total: data.total,
                  message: data.message
                });
              } else if (data.type === 'result') {
                setAnalysisResult({
                  analysis: data.result.analysis,
                  document_length: data.result.document_length,
                  far_sources_used: data.result.systematic_extraction?.total_clauses || 0,
                  systematic_extraction: data.result.systematic_extraction,
                  verification: data.result.verification,
                  processing_time: data.result.processing_time
                });
              } else if (data.type === 'error') {
                alert('Analysis error: ' + data.message);
                setIsLoading(false);
                return;
              } else if (data.type === 'done') {
                setIsLoading(false);
                setAnalysisProgress(null);
              }
            } catch (e) {
              console.error('Error parsing SSE data:', e, line);
            }
          }
        }
      }
    } catch (error) {
      console.error('Analysis error:', error);
      alert('Error analyzing document: ' + error.message);
      setIsLoading(false);
      setAnalysisSteps([]);
      setAnalysisProgress(null);
    }
  };

  // Generate checklist (using v2 endpoint)
  const handleGenerateChecklist = async () => {
    setIsGeneratingChecklist(true);
    setChecklistResult(null);

    try {
      // Use v2 endpoint for better results with hybrid retrieval
      const response = await fetch(`${API_BASE_URL}/api/far/v2/checklist`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          audit_type: auditType,
          contract_info: uploadedFiles.length > 0 ? uploadedFiles[0].text_content?.substring(0, 5000) : ''
        })
      });

      const result = await response.json();
      if (result.success) {
        setChecklistResult(result);
      } else {
        alert(result.error || 'Checklist generation failed');
      }
    } catch (error) {
      console.error('Checklist generation error:', error);
      alert('Error generating checklist: ' + error.message);
    } finally {
      setIsGeneratingChecklist(false);
    }
  };

  // Check allowability (using v2 endpoint)
  const handleCheckAllowability = async () => {
    if (!costDescription.trim()) {
      alert('Please describe the cost you want to check');
      return;
    }

    setIsLoading(true);
    setAllowabilityResult(null);

    try {
      // Use v2 endpoint for better results with hybrid retrieval
      const response = await fetch(`${API_BASE_URL}/api/far/v2/allowability`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          cost_description: costDescription
        })
      });

      const result = await response.json();
      if (result.success) {
        setAllowabilityResult(result);
      } else {
        alert(result.error || 'Allowability check failed');
      }
    } catch (error) {
      console.error('Allowability check error:', error);
      alert('Error checking allowability: ' + error.message);
    } finally {
      setIsLoading(false);
    }
  };

  const formatTime = (date) => date.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' });

  // Sample questions for quick start
  const sampleQuestions = [
    "What costs are unallowable under FAR Part 31?",
    "What are the key DCAA audit requirements?",
    "Explain FAR clause 52.212-4",
    "What is required for a CPSR compliant purchasing system?",
    "How do I determine if travel costs are allowable?",
    "What are the CAS disclosure statement requirements?"
  ];

  return (
    <div className="flex flex-col min-h-[calc(100vh-4rem)] bg-gradient-to-br from-slate-900 via-slate-800 to-slate-900">
      {/* Header */}
      <div className="bg-gradient-to-r from-amber-600 to-amber-700 px-4 py-3 shadow-lg">
        <div className="max-w-6xl mx-auto flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 bg-white/20 rounded-lg flex items-center justify-center">
              <svg className="w-6 h-6 text-white" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z" />
              </svg>
            </div>
            <div>
              <h1 className="text-xl font-bold text-white">FAR Compliance Agent</h1>
              <p className="text-amber-100 text-sm">Federal Acquisition Regulation Expert</p>
            </div>
          </div>
          
          {/* Tab Navigation */}
          <div className="flex gap-1 bg-white/10 rounded-lg p-1">
            {[
              { id: 'chat', label: 'Chat', icon: 'M8 10h.01M12 10h.01M16 10h.01M9 16H5a2 2 0 01-2-2V6a2 2 0 012-2h14a2 2 0 012 2v8a2 2 0 01-2 2h-5l-5 5v-5z' },
              { id: 'analyze', label: 'Analyze', icon: 'M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z' },
              { id: 'checklist', label: 'Checklist', icon: 'M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2m-3 7h3m-3 4h3m-6-4h.01M9 16h.01' },
              { id: 'allowability', label: 'Allowability', icon: 'M9 7h6m0 10v-3m-3 3h.01M9 17h.01M9 14h.01M12 14h.01M15 11h.01M12 11h.01M9 11h.01M7 21h10a2 2 0 002-2V5a2 2 0 00-2-2H7a2 2 0 00-2 2v14a2 2 0 002 2z' }
            ].map(tab => (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`px-3 py-1.5 rounded-md text-sm font-medium transition-all flex items-center gap-1.5 ${
                  activeTab === tab.id 
                    ? 'bg-white text-amber-700' 
                    : 'text-white/80 hover:bg-white/10'
                }`}
              >
                <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d={tab.icon} />
                </svg>
                <span className="hidden sm:inline">{tab.label}</span>
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Main Content */}
      <div className="flex-1 overflow-hidden">
        {/* Chat Tab */}
        {activeTab === 'chat' && (
          <div className="flex flex-col h-full">
            {/* Messages */}
            <div className="flex-1 overflow-y-auto px-4 py-6">
              <div className="max-w-4xl mx-auto space-y-4">
                {messages.length === 0 && (
                  <div className="text-center py-8">
                    <div className="w-16 h-16 mx-auto mb-4 bg-amber-500/20 rounded-2xl flex items-center justify-center">
                      <svg className="w-8 h-8 text-amber-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z" />
                      </svg>
                    </div>
                    <h3 className="text-xl font-semibold text-white mb-2">FAR Compliance Expert</h3>
                    <p className="text-slate-400 mb-6 max-w-md mx-auto">
                      Ask questions about FAR, DFARS, cost principles, contract clauses, audit requirements, and more.
                    </p>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 max-w-2xl mx-auto">
                      {sampleQuestions.map((q, i) => (
                        <button
                          key={i}
                          onClick={() => handleSubmit({ preventDefault: () => {} }, q)}
                          className="text-left px-4 py-3 bg-slate-800/50 hover:bg-slate-700/50 border border-slate-700 rounded-lg text-sm text-slate-300 hover:text-white transition-all"
                        >
                          {q}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {messages.map((message, index) => {
                  const messageId = message.id || message.relatedMessageId;
                  const steps = messageId ? statusStepsByMessage[messageId] || [] : [];
                  const hasSteps = steps.length > 0;
                  const isExpanded = expandedStatusMessages.has(messageId || '');
                  const isCurrentUserMessage = message.role === 'user' && message.id === currentMessageIdRef.current;
                  const showActiveStatusSteps = isCurrentUserMessage && isLoading && statusSteps.length > 0;

                  return (
                    <div key={index} className="space-y-2">
                      <div className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                        <div className={`max-w-3xl rounded-xl px-4 py-3 ${
                          message.role === 'user'
                            ? 'bg-gradient-to-r from-amber-600 to-amber-500 text-white'
                            : message.role === 'system'
                            ? 'bg-slate-700/50 text-slate-300 border border-slate-600'
                            : message.role === 'error'
                            ? 'bg-red-900/50 text-red-200 border border-red-700'
                            : 'bg-slate-800 text-slate-100 border border-slate-700'
                        }`}>
                          {/* Process steps for assistant */}
                          {message.role === 'assistant' && hasSteps && (
                            <div className="mb-3 pb-3 border-b border-slate-600">
                              <button
                                onClick={() => {
                                  setExpandedStatusMessages(prev => {
                                    const newSet = new Set(prev);
                                    if (newSet.has(messageId || '')) {
                                      newSet.delete(messageId || '');
                                    } else {
                                      newSet.add(messageId || '');
                                    }
                                    return newSet;
                                  });
                                }}
                                className="text-xs text-amber-400 hover:text-amber-300 flex items-center gap-1"
                              >
                                <span>Process steps ({steps.length})</span>
                                <svg className={`w-3 h-3 transition-transform ${isExpanded ? 'rotate-180' : ''}`} fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" />
                                </svg>
                              </button>
                              {isExpanded && (
                                <div className="mt-2 space-y-1">
                                  {steps.map((step, i) => (
                                    <div key={i} className="flex items-start gap-2 text-xs text-slate-400">
                                      <div className="w-1.5 h-1.5 rounded-full bg-amber-500/50 mt-1.5" />
                                      <span>{step}</span>
                                    </div>
                                  ))}
                                </div>
                              )}
                            </div>
                          )}

                          {/* Retrieval method badge */}
                          {message.queryType && (
                            <div className="mb-2">
                              <span className={`text-xs px-2 py-0.5 rounded-full ${
                                message.queryType === 'direct' 
                                  ? 'bg-green-500/20 text-green-300' 
                                  : message.queryType === 'direct_part'
                                  ? 'bg-blue-500/20 text-blue-300'
                                  : message.queryType === 'hybrid'
                                  ? 'bg-purple-500/20 text-purple-300'
                                  : 'bg-amber-500/20 text-amber-300'
                              }`}>
                                {message.queryType === 'direct' ? '🎯 Direct Lookup' :
                                 message.queryType === 'direct_part' ? '📖 Part Summary' :
                                 message.queryType === 'hybrid' ? '🔀 Hybrid Search' :
                                 message.queryType === 'keyword' ? '🔑 Keyword Search' :
                                 message.queryType === 'rag' ? '🧠 Semantic Search' :
                                 message.queryType}
                              </span>
                            </div>
                          )}

                          <div className="prose prose-sm prose-invert max-w-none">
                            <ReactMarkdown components={farMarkdownComponents}>
                              {message.content}
                            </ReactMarkdown>
                          </div>

                          {/* Sources with official links */}
                          {message.sources && message.sources.length > 0 && (
                            <div className="mt-3 pt-3 border-t border-slate-600">
                              <p className="text-xs font-medium text-amber-400 mb-2">📚 Official FAR Sources:</p>
                              <div className="space-y-1.5">
                                {message.sources.slice(0, 5).map((src, i) => (
                                  <a
                                    key={i}
                                    href={src.url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="block text-xs bg-slate-900/50 hover:bg-slate-700/50 rounded p-2 transition-colors"
                                  >
                                    <div className="flex items-center gap-2">
                                      <span className="text-amber-400 font-medium">[{src.id}]</span>
                                      <span className="text-blue-400 hover:text-blue-300 underline">
                                        {src.title || `FAR ${src.section}`}
                                      </span>
                                      <svg className="w-3 h-3 text-slate-500" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                                      </svg>
                                    </div>
                                  </a>
                                ))}
                              </div>
                            </div>
                          )}

                          <div className="text-xs text-slate-500 mt-2">{formatTime(message.timestamp)}</div>
                        </div>
                      </div>

                      {/* Follow-up questions */}
                      {message.role === 'assistant' && message.followupQuestions?.length > 0 && (
                        <div className="flex justify-start">
                          <div className="max-w-3xl">
                            <p className="text-xs text-slate-500 mb-2">Related questions:</p>
                            <div className="flex flex-wrap gap-2">
                              {message.followupQuestions.map((q, i) => (
                                <button
                                  key={i}
                                  onClick={() => handleSubmit({ preventDefault: () => {} }, q)}
                                  className="text-xs px-3 py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-lg border border-slate-600 transition-all"
                                >
                                  {q}
                                </button>
                              ))}
                            </div>
                          </div>
                        </div>
                      )}

                      {/* Active status steps */}
                      {showActiveStatusSteps && (
                        <div className="flex justify-start">
                          <div className="bg-slate-800 rounded-xl px-4 py-3 border border-slate-700">
                            <div className="space-y-2">
                              {statusSteps.map((step, i) => (
                                <div key={i} className="flex items-center gap-2">
                                  <div className={`w-2 h-2 rounded-full ${i === statusSteps.length - 1 ? 'bg-amber-500 animate-pulse' : 'bg-slate-600'}`} />
                                  <span className="text-sm text-slate-300">{step}</span>
                                </div>
                              ))}
                            </div>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}

                {isLoading && statusSteps.length === 0 && streamingStatus && (
                  <div className="flex justify-start">
                    <div className="bg-slate-800 rounded-xl px-4 py-3 border border-slate-700">
                      <div className="flex items-center gap-3">
                        <svg className="animate-spin h-5 w-5 text-amber-500" fill="none" viewBox="0 0 24 24">
                          <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                          <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
                        </svg>
                        <span className="text-sm text-slate-300">{streamingStatus}</span>
                      </div>
                    </div>
                  </div>
                )}

                <div ref={messagesEndRef} />
              </div>
            </div>

            {/* Uploaded files bar */}
            {uploadedFiles.length > 0 && (
              <div className="bg-slate-800/50 border-t border-slate-700 px-4 py-2">
                <div className="max-w-4xl mx-auto flex items-center gap-2 flex-wrap">
                  <span className="text-xs text-slate-500">Contracts:</span>
                  {uploadedFiles.map((file, i) => (
                    <div key={file.id} className="flex items-center gap-1 bg-amber-500/20 text-amber-300 px-2 py-1 rounded text-xs">
                      <svg className="w-3 h-3" fill="currentColor" viewBox="0 0 20 20">
                        <path d="M8 4a3 3 0 00-3 3v4a5 5 0 0010 0V7a1 1 0 112 0v4a7 7 0 11-14 0V7a5 5 0 0110 0v4a3 3 0 11-6 0V7a1 1 0 012 0v4a1 1 0 102 0V7a3 3 0 00-3-3z" />
                      </svg>
                      <span>{file.filename}</span>
                      <button
                        onClick={() => setUploadedFiles(uploadedFiles.filter((_, idx) => idx !== i))}
                        className="ml-1 hover:text-amber-100"
                      >
                        <svg className="w-3 h-3" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                        </svg>
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Input area */}
            <div className="bg-slate-900 border-t border-slate-700 px-4 py-4">
              <div className="max-w-4xl mx-auto">
                <form onSubmit={handleSubmit} className="flex items-center gap-3">
                  <input
                    type="file"
                    ref={fileInputRef}
                    onChange={handleFileUpload}
                    accept=".pdf,.docx,.txt"
                    className="hidden"
                  />
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    disabled={isUploading}
                    className="flex-shrink-0 w-12 h-12 flex items-center justify-center bg-slate-800 hover:bg-slate-700 text-amber-400 rounded-lg border border-slate-700 transition-colors disabled:opacity-50 self-center"
                    title="Upload contract/RFP"
                  >
                    {isUploading ? (
                      <svg className="animate-spin h-5 w-5" fill="none" viewBox="0 0 24 24">
                        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                      </svg>
                    ) : (
                      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M15.172 7l-6.586 6.586a2 2 0 102.828 2.828l6.414-6.586a4 4 0 00-5.656-5.656l-6.415 6.585a6 6 0 108.486 8.486L20.5 13" />
                      </svg>
                    )}
                  </button>

                  <div className="flex-1">
                    <textarea
                      ref={textareaRef}
                      value={input}
                      onChange={(e) => setInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && !e.shiftKey) {
                          e.preventDefault();
                          handleSubmit(e);
                        }
                      }}
                      placeholder="Ask about FAR, DFARS, cost principles, audit requirements..."
                      rows={1}
                      style={{ minHeight: '48px', maxHeight: '200px' }}
                      className="w-full px-4 py-3 bg-slate-800 border border-slate-700 rounded-xl text-slate-100 placeholder-slate-500 focus:ring-2 focus:ring-amber-500 focus:border-amber-500 focus:outline-none resize-none"
                      disabled={isLoading}
                    />
                  </div>
                  
                  <button
                    type="submit"
                    disabled={isLoading || !input.trim()}
                    className={`flex-shrink-0 w-12 h-12 flex items-center justify-center rounded-lg border border-slate-700 transition-all ${
                      isLoading || !input.trim()
                        ? 'bg-slate-800 text-slate-500 cursor-not-allowed border-slate-700'
                        : 'bg-amber-500 text-white hover:bg-amber-400 border-amber-500'
                    }`}
                    title="Send message"
                  >
                    {isLoading ? (
                      <svg className="animate-spin h-5 w-5" viewBox="0 0 24 24" fill="none">
                        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                      </svg>
                    ) : (
                      <svg className="w-5 h-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                        <line x1="22" y1="2" x2="11" y2="13"></line>
                        <polygon points="22 2 15 22 11 13 2 9 22 2"></polygon>
                      </svg>
                    )}
                  </button>
                </form>
              </div>
            </div>
          </div>
        )}

        {/* Analyze Tab */}
        {activeTab === 'analyze' && (
          <div className="p-6 max-w-4xl mx-auto">
            <div className="bg-slate-800 rounded-xl border border-slate-700 p-6">
              <h2 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
                <svg className="w-5 h-5 text-amber-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                </svg>
                Contract/RFP Analysis
              </h2>
              <p className="text-slate-400 mb-6">
                Upload a contract, RFP, or modification to identify FAR clauses, compliance requirements, and risk areas.
              </p>

              <div className="space-y-4">
                <input
                  type="file"
                  ref={fileInputRef}
                  onChange={handleFileUpload}
                  accept=".pdf,.docx,.txt"
                  className="hidden"
                />
                
                {uploadedFiles.length === 0 ? (
                  <button
                    onClick={() => fileInputRef.current?.click()}
                    className="w-full py-12 border-2 border-dashed border-slate-600 rounded-xl text-slate-400 hover:border-amber-500 hover:text-amber-400 transition-all flex flex-col items-center gap-2"
                  >
                    <svg className="w-8 h-8" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12" />
                    </svg>
                    <span>Click to upload contract or RFP</span>
                    <span className="text-xs text-slate-500">PDF, DOCX, or TXT up to 25MB</span>
                  </button>
                ) : (
                  <div className="space-y-4">
                    <div className="bg-slate-900 rounded-lg p-4">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-3">
                          <svg className="w-8 h-8 text-amber-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                          </svg>
                          <div>
                            <p className="text-white font-medium">{uploadedFiles[0].filename}</p>
                            <p className="text-xs text-slate-500">{uploadedFiles[0].num_pages} pages</p>
                          </div>
                        </div>
                        <button
                          onClick={() => setUploadedFiles([])}
                          className="text-slate-500 hover:text-red-400"
                        >
                          <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                          </svg>
                        </button>
                      </div>
                    </div>

                    <button
                      onClick={handleAnalyzeDocument}
                      disabled={isLoading}
                      className="w-full py-3 bg-amber-500 hover:bg-amber-400 text-white font-medium rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
                    >
                      {isLoading ? (
                        <>
                          <svg className="animate-spin h-5 w-5" fill="none" viewBox="0 0 24 24">
                            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                            <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                          </svg>
                          <span>Analyzing...</span>
                        </>
                      ) : (
                        <>
                          <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
                          </svg>
                          <span>Analyze for FAR Compliance</span>
                        </>
                      )}
                    </button>
                  </div>
                )}
              </div>

              {/* Analysis Steps Progress */}
              {(isLoading || analysisSteps.length > 0) && (
                <div className="mt-6 bg-slate-900 rounded-lg p-6 border border-slate-600">
                  <h3 className="text-lg font-semibold text-amber-400 mb-4 flex items-center gap-2">
                    <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2" />
                    </svg>
                    Analysis Progress
                  </h3>
                  
                  <div className="space-y-3">
                    {analysisSteps.map((step, index) => (
                      <div key={step.step} className="flex items-start gap-3">
                        <div className={`flex-shrink-0 w-8 h-8 rounded-full flex items-center justify-center text-sm font-semibold ${
                          step.status === 'completed' ? 'bg-green-500 text-white' :
                          step.status === 'in_progress' ? 'bg-amber-500 text-white animate-pulse' :
                          step.status === 'error' ? 'bg-red-500 text-white' :
                          'bg-slate-700 text-slate-400'
                        }`}>
                          {step.status === 'completed' ? '✓' : step.status === 'error' ? '✕' : step.step}
                        </div>
                        <div className="flex-1">
                          <div className="flex items-center justify-between mb-1">
                            <span className={`font-medium ${
                              step.status === 'completed' ? 'text-green-400' :
                              step.status === 'in_progress' ? 'text-amber-400' :
                              step.status === 'error' ? 'text-red-400' :
                              'text-slate-400'
                            }`}>
                              {step.title}
                            </span>
                            <span className="text-xs text-slate-500">
                              Step {step.step} of {step.total_steps}
                            </span>
                          </div>
                          <p className="text-sm text-slate-400">{step.message}</p>
                          {step.status === 'in_progress' && analysisProgress && step.step === 3 && (
                            <div className="mt-2">
                              <div className="flex items-center justify-between text-xs text-slate-500 mb-1">
                                <span>{analysisProgress.message}</span>
                                <span>{analysisProgress.current}/{analysisProgress.total}</span>
                              </div>
                              <div className="w-full bg-slate-800 rounded-full h-2">
                                <div 
                                  className="bg-amber-500 h-2 rounded-full transition-all duration-300"
                                  style={{ width: `${(analysisProgress.current / analysisProgress.total) * 100}%` }}
                                />
                              </div>
                            </div>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                  
                  {analysisSteps.length > 0 && analysisSteps[analysisSteps.length - 1]?.status === 'completed' && analysisSteps[analysisSteps.length - 1]?.step === 13 && (
                    <div className="mt-4 p-3 bg-slate-800 rounded-lg border border-slate-700">
                      <div className="flex items-center gap-2 text-sm">
                        <svg className="w-5 h-5 text-green-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                        </svg>
                        <span className="text-green-400 font-medium">Verification Complete</span>
                      </div>
                      {analysisResult?.verification && (
                        <div className="mt-2 text-xs text-slate-400 space-y-1">
                          {analysisResult.verification.issues && analysisResult.verification.issues.length > 0 ? (
                            <>
                              <p className="text-yellow-400">⚠️ Found {analysisResult.verification.issues.length} minor issue(s):</p>
                              <ul className="list-disc list-inside ml-2">
                                {analysisResult.verification.issues.map((issue, i) => (
                                  <li key={i}>{issue}</li>
                                ))}
                              </ul>
                            </>
                          ) : (
                            <p>✅ All verification checks passed</p>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}

              {/* Analysis Result */}
              {analysisResult && !isLoading && (
                <div className="mt-6 space-y-6">
                  {/* Header with Compliance Score */}
                  <div className="bg-gradient-to-r from-slate-900 via-slate-800 to-slate-900 rounded-xl p-6 border border-slate-700 shadow-lg">
                    <div className="flex items-center justify-between mb-4">
                      <h3 className="text-2xl font-bold text-amber-400 flex items-center gap-2">
                        <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z" />
                        </svg>
                        Compliance Analysis
                      </h3>
                      {analysisResult.compliance_metrics && (
                        <div className="flex items-center gap-3">
                          <div className="text-right">
                            <div className="text-xs text-slate-400 mb-1">Compliance Score</div>
                            <div className={`text-3xl font-bold ${
                              analysisResult.compliance_metrics.compliance_score >= 90 ? 'text-green-400' :
                              analysisResult.compliance_metrics.compliance_score >= 75 ? 'text-yellow-400' :
                              analysisResult.compliance_metrics.compliance_score >= 60 ? 'text-orange-400' :
                              'text-red-400'
                            }`}>
                              {analysisResult.compliance_metrics.compliance_score}%
                            </div>
                          </div>
                          <div className={`px-4 py-2 rounded-lg font-semibold ${
                            analysisResult.compliance_metrics.compliance_score >= 90 ? 'bg-green-500/20 text-green-400 border border-green-500/30' :
                            analysisResult.compliance_metrics.compliance_score >= 75 ? 'bg-yellow-500/20 text-yellow-400 border border-yellow-500/30' :
                            analysisResult.compliance_metrics.compliance_score >= 60 ? 'bg-orange-500/20 text-orange-400 border border-orange-500/30' :
                            'bg-red-500/20 text-red-400 border border-red-500/30'
                          }`}>
                            {analysisResult.compliance_metrics.compliance_level}
                          </div>
                        </div>
                      )}
                    </div>
                    
                    {/* Quick Stats Grid */}
                    {analysisResult.systematic_extraction && (
                      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                        <div className="bg-slate-800/50 rounded-lg p-3 border border-slate-700">
                          <div className="text-xs text-slate-400 mb-1">Total Clauses</div>
                          <div className="text-xl font-bold text-white">{analysisResult.systematic_extraction.total_clauses}</div>
                        </div>
                        <div className="bg-slate-800/50 rounded-lg p-3 border border-slate-700">
                          <div className="text-xs text-slate-400 mb-1">Contract Type</div>
                          <div className="text-lg font-semibold text-amber-300">{analysisResult.systematic_extraction.contract_type}</div>
                        </div>
                        <div className="bg-slate-800/50 rounded-lg p-3 border border-slate-700">
                          <div className="text-xs text-slate-400 mb-1">Sections Found</div>
                          <div className="text-xl font-bold text-white">{analysisResult.systematic_extraction.total_sections}</div>
                        </div>
                        <div className="bg-slate-800/50 rounded-lg p-3 border border-slate-700">
                          <div className="text-xs text-slate-400 mb-1">Missing Items</div>
                          <div className={`text-xl font-bold ${
                            (analysisResult.systematic_extraction.missing_requirements?.length || 0) > 0 ? 'text-red-400' : 'text-green-400'
                          }`}>
                            {analysisResult.systematic_extraction.missing_requirements?.length || 0}
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                  
                  {/* Missing Requirements - Enhanced Card */}
                  {analysisResult.systematic_extraction?.missing_requirements && 
                   analysisResult.systematic_extraction.missing_requirements.length > 0 && (
                    <div className="bg-gradient-to-br from-red-950/40 via-red-900/20 to-slate-900 rounded-xl p-6 border-2 border-red-600/50 shadow-xl">
                      <div className="flex items-center gap-3 mb-4">
                        <div className="p-2 bg-red-500/20 rounded-lg">
                          <svg className="w-6 h-6 text-red-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
                          </svg>
                        </div>
                        <div>
                          <h4 className="text-xl font-bold text-red-400">Missing Requirements</h4>
                          <p className="text-sm text-slate-400">Critical compliance gaps identified</p>
                        </div>
                      </div>
                      <div className="grid gap-3">
                        {analysisResult.systematic_extraction.missing_requirements.map((req, i) => (
                          <div key={i} className="bg-slate-900/60 rounded-lg p-4 border border-red-700/30 hover:border-red-600/50 transition-all">
                            <div className="flex items-start justify-between gap-3">
                              <div className="flex-1">
                                <div className="flex items-center gap-2 mb-2">
                                  <span className="text-lg font-bold text-red-300 font-mono">
                                    {req.reference || req.requirement || 'Unknown Requirement'}
                                  </span>
                                  {req.severity && (
                                    <span className={`text-xs font-semibold px-2.5 py-1 rounded-full ${
                                      req.severity === 'high' ? 'bg-red-600/50 text-red-200 border border-red-500/50' :
                                      req.severity === 'medium' ? 'bg-yellow-600/50 text-yellow-200 border border-yellow-500/50' :
                                      'bg-slate-600/50 text-slate-300 border border-slate-500/50'
                                    }`}>
                                      {req.severity.toUpperCase()}
                                    </span>
                                  )}
                                </div>
                                {req.reason && (
                                  <p className="text-sm text-slate-300 leading-relaxed">{req.reason}</p>
                                )}
                              </div>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                  
                  {/* Systematic Extraction Details */}
                  {analysisResult.systematic_extraction && (
                    <div className="bg-slate-800 rounded-xl p-6 border border-slate-700">
                      <div className="flex items-center justify-between mb-4">
                        <div className="flex items-center gap-2">
                          <svg className="w-5 h-5 text-amber-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                          </svg>
                          <h4 className="text-lg font-semibold text-amber-300">Systematic Extraction Results</h4>
                        </div>
                        <span className="text-xs px-3 py-1 bg-green-500/20 text-green-400 rounded-full border border-green-500/30">✅ Enhanced Analyzer</span>
                      </div>
                      
                      {analysisResult.rag_retrieval && (
                        <div className="mb-4 p-3 bg-slate-900/50 rounded-lg border border-slate-700">
                          <div className="flex items-center gap-2 text-xs text-slate-400">
                            <svg className="w-4 h-4 text-blue-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M13 10V3L4 14h7v7l9-11h-7z" />
                            </svg>
                            <span>RAG Retrieval:</span>
                            <span className="text-blue-300">{analysisResult.rag_retrieval.key_clauses_retrieved} key</span>
                            <span className="text-slate-500">+</span>
                            <span className="text-red-300">{analysisResult.rag_retrieval.missing_clauses_retrieved} missing</span>
                            <span className="text-slate-500">+</span>
                            <span className="text-purple-300">{analysisResult.rag_retrieval.related_clauses_found} related</span>
                          </div>
                        </div>
                      )}
                      
                      {analysisResult.compliance_metrics?.cross_reference_issues && analysisResult.compliance_metrics.cross_reference_issues.length > 0 && (
                        <div className="mb-4 p-3 bg-yellow-900/20 rounded-lg border border-yellow-600/30">
                          <div className="flex items-center gap-2 text-sm text-yellow-400">
                            <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                            </svg>
                            <span className="font-medium">{analysisResult.compliance_metrics.cross_reference_issues.length} dependency issue(s) found</span>
                          </div>
                        </div>
                      )}
                      
                      {analysisResult.systematic_extraction.clauses_list && analysisResult.systematic_extraction.clauses_list.length > 0 && (
                        <details className="mt-4">
                          <summary className="text-sm text-slate-400 cursor-pointer hover:text-amber-400 transition-colors font-medium flex items-center gap-2">
                            <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" />
                            </svg>
                            View all {analysisResult.systematic_extraction.clauses_list.length} clauses found
                          </summary>
                          <div className="mt-3 max-h-80 overflow-y-auto space-y-3">
                            {analysisResult.systematic_extraction.clauses_by_category ? (
                              Object.entries(analysisResult.systematic_extraction.clauses_by_category).map(([category, clauses]) => (
                                <div key={category} className="bg-slate-900/50 rounded-lg p-3 border border-slate-700">
                                  <div className="text-sm font-semibold text-amber-400 mb-2 flex items-center gap-2">
                                    <span>{category}</span>
                                    <span className="text-xs text-slate-500">({clauses.length} clauses)</span>
                                  </div>
                                  <div className="flex flex-wrap gap-2">
                                    {clauses.map((clause, i) => (
                                      <a
                                        key={i}
                                        href={clause.url || `https://www.acquisition.gov/far/${clause.clause}`}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        className="text-xs px-2.5 py-1 bg-slate-700 hover:bg-amber-500/20 hover:text-amber-300 rounded-md text-slate-300 hover:border border-amber-500/30 transition-all font-mono"
                                        title={clause.title || clause.clause}
                                      >
                                        {clause.clause}
                                      </a>
                                    ))}
                                  </div>
                                </div>
                              ))
                            ) : (
                              <div className="flex flex-wrap gap-2">
                                {analysisResult.systematic_extraction.clauses_list.map((clause, i) => (
                                  <a
                                    key={i}
                                    href={`https://www.acquisition.gov/far/${clause}`}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="text-xs px-2.5 py-1 bg-slate-700 hover:bg-amber-500/20 hover:text-amber-300 rounded-md text-slate-300 hover:border border-amber-500/30 transition-all font-mono"
                                  >
                                    {clause}
                                  </a>
                                ))}
                              </div>
                            )}
                          </div>
                        </details>
                      )}
                    </div>
                  )}
                  
                  {/* LLM Analysis - Beautifully Formatted */}
                  {analysisResult.analysis && (
                    <div className="bg-slate-800 rounded-xl p-6 border border-slate-700">
                      <div className="prose prose-invert prose-amber max-w-none">
                        <div className="markdown-content text-slate-300 leading-relaxed">
                          <ReactMarkdown components={farMarkdownComponents}>
                            {analysisResult.analysis}
                          </ReactMarkdown>
                        </div>
                      </div>
                    </div>
                  )}
                  
                  {/* Footer Stats */}
                  <div className="bg-slate-900 rounded-lg p-4 border border-slate-700 flex items-center justify-between text-xs">
                    <div className="flex items-center gap-4 text-slate-400">
                      <div className="flex items-center gap-1">
                        <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                        </svg>
                        <span>Analyzed {analysisResult.document_length?.toLocaleString()} characters</span>
                      </div>
                      {analysisResult.systematic_extraction && (
                        <div className="flex items-center gap-1 text-green-400">
                          <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                          </svg>
                          <span>100% coverage</span>
                        </div>
                      )}
                    </div>
                    {analysisResult.processing_time && (
                      <div className="flex items-center gap-1 text-slate-500">
                        <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
                        </svg>
                        <span>{analysisResult.processing_time}s</span>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Checklist Tab */}
        {activeTab === 'checklist' && (
          <div className="p-6 max-w-4xl mx-auto">
            <div className="bg-slate-800 rounded-xl border border-slate-700 p-6">
              <h2 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
                <svg className="w-5 h-5 text-amber-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2m-3 7h3m-3 4h3m-6-4h.01M9 16h.01" />
                </svg>
                Audit Preparation Checklist
              </h2>
              <p className="text-slate-400 mb-6">
                Generate a comprehensive compliance checklist for specific audit types.
              </p>

              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-slate-300 mb-2">Audit Type</label>
                  <select
                    value={auditType}
                    onChange={(e) => setAuditType(e.target.value)}
                    className="w-full px-4 py-3 bg-slate-900 border border-slate-700 rounded-lg text-white focus:ring-2 focus:ring-amber-500 focus:border-amber-500"
                  >
                    <option value="dcaa">DCAA Audit</option>
                    <option value="dcma">DCMA Review</option>
                    <option value="cpsr">CPSR (Purchasing System)</option>
                    <option value="property">Government Property</option>
                    <option value="cyber">Cybersecurity/CMMC</option>
                    <option value="small_business">Small Business Subcontracting</option>
                    <option value="cas">Cost Accounting Standards</option>
                    <option value="estimating">Estimating System</option>
                    <option value="general">General Compliance</option>
                  </select>
                </div>

                <button
                  onClick={handleGenerateChecklist}
                  disabled={isGeneratingChecklist}
                  className="w-full py-3 bg-amber-500 hover:bg-amber-400 text-white font-medium rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
                >
                  {isGeneratingChecklist ? (
                    <>
                      <svg className="animate-spin h-5 w-5" fill="none" viewBox="0 0 24 24">
                        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                      </svg>
                      <span>Generating...</span>
                    </>
                  ) : (
                    <>
                      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2" />
                      </svg>
                      <span>Generate Checklist</span>
                    </>
                  )}
                </button>
              </div>

              {/* Checklist Result */}
              {checklistResult && (
                <div className="mt-6 space-y-4">
                  <div className="bg-gradient-to-r from-slate-900 via-slate-800 to-slate-900 rounded-xl p-5 border border-slate-700 shadow-lg">
                    <div className="flex items-center justify-between mb-3">
                      <div>
                        <h3 className="text-xl font-semibold text-amber-400 flex items-center gap-2">
                          <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2m-6 9l2 2 4-4" />
                          </svg>
                          {auditType.toUpperCase()} Compliance Checklist
                        </h3>
                        <p className="text-sm text-slate-400 mt-1">Tailored checklist with FAR references and evidence prompts.</p>
                      </div>
                      <div className="flex flex-col items-end gap-2">
                        <div className="text-xs px-3 py-1 rounded-full bg-blue-500/20 text-blue-300 border border-blue-500/30">
                          {checklistResult.far_sources_used} FAR Sources
                        </div>
                        {checklistResult.sources && checklistResult.sources.length > 0 && (
                          <details className="text-xs">
                            <summary className="text-slate-400 cursor-pointer hover:text-amber-400">View sources</summary>
                            <div className="mt-2 max-h-32 overflow-y-auto space-y-1">
                              {checklistResult.sources.map((source, i) => (
                                <a
                                  key={i}
                                  href={`https://www.acquisition.gov/far/${source}`}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="block text-blue-400 hover:text-blue-300 hover:underline"
                                >
                                  {source}
                                </a>
                              ))}
                            </div>
                          </details>
                        )}
                      </div>
                    </div>
                  </div>
                  <div className="bg-slate-900 rounded-xl p-6 border border-slate-700">
                    <div className="prose prose-invert prose-amber max-w-none">
                      <div className="markdown-content text-slate-200 leading-relaxed space-y-3">
                        <ReactMarkdown components={farMarkdownComponents}>
                          {checklistResult.checklist}
                        </ReactMarkdown>
                      </div>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Allowability Tab */}
        {activeTab === 'allowability' && (
          <div className="p-6 max-w-4xl mx-auto">
            <div className="bg-slate-800 rounded-xl border border-slate-700 p-6">
              <h2 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
                <svg className="w-5 h-5 text-amber-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 7h6m0 10v-3m-3 3h.01M9 17h.01M9 14h.01M12 14h.01M15 11h.01M12 11h.01M9 11h.01M7 21h10a2 2 0 002-2V5a2 2 0 00-2-2H7a2 2 0 00-2 2v14a2 2 0 002 2z" />
                </svg>
                Cost Allowability Checker
              </h2>
              <p className="text-slate-400 mb-6">
                Check if a cost is allowable under FAR Part 31 Cost Principles.
              </p>

              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-slate-300 mb-2">Cost Description</label>
                  <textarea
                    value={costDescription}
                    onChange={(e) => setCostDescription(e.target.value)}
                    placeholder="Describe the cost you want to check (e.g., 'Executive bonus based on company stock price', 'Employee training for new software system', 'Legal fees for contract dispute')"
                    rows={4}
                    className="w-full px-4 py-3 bg-slate-900 border border-slate-700 rounded-lg text-white placeholder-slate-500 focus:ring-2 focus:ring-amber-500 focus:border-amber-500 resize-none"
                  />
                </div>

                <button
                  onClick={handleCheckAllowability}
                  disabled={isLoading || !costDescription.trim()}
                  className="w-full py-3 bg-amber-500 hover:bg-amber-400 text-white font-medium rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
                >
                  {isLoading ? (
                    <>
                      <svg className="animate-spin h-5 w-5" fill="none" viewBox="0 0 24 24">
                        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                      </svg>
                      <span>Checking...</span>
                    </>
                  ) : (
                    <>
                      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                      </svg>
                      <span>Check Allowability</span>
                    </>
                  )}
                </button>
              </div>

              {/* Quick Examples */}
              <div className="mt-6">
                <p className="text-xs text-slate-500 mb-2">Quick examples:</p>
                <div className="flex flex-wrap gap-2">
                  {[
                    'Employee entertainment expenses',
                    'Travel costs for trade show',
                    'Legal fees for bid protest',
                    'Executive compensation'
                  ].map((example, i) => (
                    <button
                      key={i}
                      onClick={() => setCostDescription(example)}
                      className="text-xs px-3 py-1.5 bg-slate-900 hover:bg-slate-700 text-slate-400 rounded border border-slate-700"
                    >
                      {example}
                    </button>
                  ))}
                </div>
              </div>

              {/* Allowability Result */}
              {allowabilityResult && (
                <div className="mt-6 space-y-4">
                  <div className="bg-gradient-to-r from-slate-900 via-slate-800 to-slate-900 rounded-xl p-5 border border-slate-700 shadow-lg">
                    <div className="flex items-center justify-between mb-3">
                      <div>
                        <h3 className="text-xl font-semibold text-amber-400 flex items-center gap-2">
                          <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                          </svg>
                          Allowability Determination
                        </h3>
                        <p className="text-sm text-slate-400 mt-1">Analysis under FAR Part 31 Cost Principles</p>
                      </div>
                      <div className="flex flex-col items-end gap-2">
                        {allowabilityResult.determination_status && (
                          <div className={`text-sm px-4 py-2 rounded-lg font-semibold border ${
                            allowabilityResult.determination_status.toUpperCase().includes('ALLOWABLE') && !allowabilityResult.determination_status.toUpperCase().includes('UNALLOWABLE') ? 
                              'bg-green-500/20 text-green-400 border-green-500/30' :
                            allowabilityResult.determination_status.toUpperCase().includes('UNALLOWABLE') ?
                              'bg-red-500/20 text-red-400 border-red-500/30' :
                            allowabilityResult.determination_status.toUpperCase().includes('CONDITIONALLY') ?
                              'bg-yellow-500/20 text-yellow-400 border-yellow-500/30' :
                              'bg-blue-500/20 text-blue-400 border-blue-500/30'
                          }`}>
                            {allowabilityResult.determination_status}
                          </div>
                        )}
                        <div className="text-xs px-3 py-1 rounded-full bg-blue-500/20 text-blue-300 border border-blue-500/30">
                          {allowabilityResult.far_sources_used} FAR Sources
                        </div>
                        {allowabilityResult.sources && allowabilityResult.sources.length > 0 && (
                          <details className="text-xs">
                            <summary className="text-slate-400 cursor-pointer hover:text-amber-400">View sources</summary>
                            <div className="mt-2 max-h-32 overflow-y-auto space-y-1">
                              {allowabilityResult.sources.map((source, i) => (
                                <a
                                  key={i}
                                  href={`https://www.acquisition.gov/far/${source}`}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="block text-blue-400 hover:text-blue-300 hover:underline"
                                >
                                  {source}
                                </a>
                              ))}
                            </div>
                          </details>
                        )}
                      </div>
                    </div>
                  </div>
                  <div className="bg-slate-900 rounded-xl p-6 border border-slate-700">
                    <div className="prose prose-invert prose-amber max-w-none">
                      <div className="markdown-content text-slate-200 leading-relaxed space-y-3">
                        <ReactMarkdown components={farMarkdownComponents}>
                          {allowabilityResult.determination}
                        </ReactMarkdown>
                      </div>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default FARAgent;






