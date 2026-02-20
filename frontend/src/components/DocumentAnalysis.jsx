import { useState, useEffect, useRef } from 'react';
import { useAuth } from '../context/AuthContext';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

const API_BASE_URL = import.meta.env.VITE_API_URL || '';

// Dark theme markdown components
const markdownComponents = {
  h1: ({ children }) => <h1 className="text-2xl font-bold text-purple-300 mt-6 mb-4">{children}</h1>,
  h2: ({ children }) => <h2 className="text-xl font-bold text-purple-400 mt-5 mb-3 pb-2 border-b border-purple-500/30">{children}</h2>,
  h3: ({ children }) => <h3 className="text-lg font-semibold text-purple-400 mt-4 mb-2">{children}</h3>,
  p: ({ children }) => <p className="mb-3 text-slate-300 leading-relaxed">{children}</p>,
  ul: ({ children }) => <ul className="list-disc list-inside space-y-1 my-3 ml-4">{children}</ul>,
  ol: ({ children }) => <ol className="list-decimal list-inside space-y-1 my-3 ml-4">{children}</ol>,
  li: ({ children }) => <li className="text-slate-300">{children}</li>,
  strong: ({ children }) => <strong className="font-semibold text-white">{children}</strong>,
  code: ({ inline, children }) => inline 
    ? <code className="bg-purple-500/20 text-purple-300 px-1.5 py-0.5 rounded text-sm font-mono">{children}</code>
    : <code className="block bg-slate-800 p-3 rounded-lg text-sm font-mono overflow-x-auto text-slate-300">{children}</code>,
  table: ({ children }) => <div className="overflow-x-auto my-4"><table className="min-w-full border-collapse border border-purple-500/30">{children}</table></div>,
  thead: ({ children }) => <thead className="bg-purple-500/10">{children}</thead>,
  th: ({ children }) => <th className="border border-purple-500/30 px-3 py-2 text-left font-semibold text-purple-300">{children}</th>,
  td: ({ children }) => <td className="border border-purple-500/30 px-3 py-2 text-slate-300">{children}</td>,
  a: ({ href, children }) => <a href={href} target="_blank" rel="noopener noreferrer" className="text-purple-400 hover:text-purple-300 underline">{children}</a>,
  blockquote: ({ children }) => <blockquote className="border-l-4 border-purple-500 pl-4 my-4 text-slate-400 italic">{children}</blockquote>,
};

function DocumentAnalysis() {
  const { getAuthToken } = useAuth();
  
  // State
  const [view, setView] = useState('list'); // 'list', 'project'
  const [projects, setProjects] = useState([]);
  const [currentProject, setCurrentProject] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  
  // New project form
  const [showNewProject, setShowNewProject] = useState(false);
  const [newProjectName, setNewProjectName] = useState('');
  const [newProjectDesc, setNewProjectDesc] = useState('');
  const [creating, setCreating] = useState(false);
  
  // Upload state
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState('');
  const fileInputRef = useRef(null);
  
  // Indexing state
  const [indexing, setIndexing] = useState(false);
  const [indexProgress, setIndexProgress] = useState(null);
  
  // Chat state
  const [query, setQuery] = useState('');
  const [querying, setQuerying] = useState(false);
  const [messages, setMessages] = useState([]);
  const [thinkingSteps, setThinkingSteps] = useState([]);
  const [docIndex, setDocIndex] = useState([]);  // Consistent document numbering
  const [showDocIndex, setShowDocIndex] = useState(false);
  const [showUserGuide, setShowUserGuide] = useState(false);
  const [conversationId, setConversationId] = useState(null);  // Persistent conversation ID
  const chatEndRef = useRef(null);
  const abortControllerRef = useRef(null);  // For query cancellation
  
  // History state
  const [conversations, setConversations] = useState([]);  // List of past conversations
  const [showHistory, setShowHistory] = useState(false);   // Toggle history panel
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [loadingConversation, setLoadingConversation] = useState(false);
  const [renamingConv, setRenamingConv] = useState(null);  // conversation_id being renamed
  const [renameValue, setRenameValue] = useState('');
  
  // Documents panel collapse state - auto-collapse on mobile
  const [docsCollapsed, setDocsCollapsed] = useState(window.innerWidth < 768);
  
  // Generate new conversation ID when starting fresh
  const generateConversationId = () => {
    return `conv-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
  };
  
  // Auth headers helper
  const getHeaders = async (includeContentType = true) => {
    const headers = {};
    if (includeContentType) {
      headers['Content-Type'] = 'application/json';
    }
    try {
      const token = await getAuthToken();
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }
    } catch (e) {
      console.warn('Could not get auth token:', e);
    }
    return headers;
  };

  // Load projects on mount
  useEffect(() => {
    loadProjects();
  }, []);

  // Auto-scroll chat
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, thinkingSteps]);

  const loadProjects = async () => {
    setLoading(true);
    setError('');
    try {
      const headers = await getHeaders();
      const response = await fetch(`${API_BASE_URL}/api/analysis/projects`, { headers });
      if (!response.ok) throw new Error('Failed to load projects');
      const data = await response.json();
      setProjects(data.projects || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const createProject = async (e) => {
    e.preventDefault();
    if (!newProjectName.trim()) return;
    
    setCreating(true);
    setError('');
    try {
      const headers = await getHeaders();
      const response = await fetch(`${API_BASE_URL}/api/analysis/projects`, {
        method: 'POST',
        headers,
        body: JSON.stringify({
          name: newProjectName.trim(),
          description: newProjectDesc.trim()
        })
      });
      
      if (!response.ok) throw new Error('Failed to create project');
      const project = await response.json();
      
      setProjects(prev => [project, ...prev]);
      setNewProjectName('');
      setNewProjectDesc('');
      setShowNewProject(false);
      openProject(project);
    } catch (err) {
      setError(err.message);
    } finally {
      setCreating(false);
    }
  };

  const openProject = async (project) => {
    setLoading(true);
    setError('');
    setMessages([]);
    setThinkingSteps([]);
    setDocIndex([]);
    setShowDocIndex(false);
    setConversationId(generateConversationId());  // New conversation for new project
    try {
      const headers = await getHeaders();
      const response = await fetch(`${API_BASE_URL}/api/analysis/projects/${project.project_id}`, { headers });
      if (!response.ok) throw new Error('Failed to load project');
      const data = await response.json();
      setCurrentProject(data);
      setView('project');
      // Load conversation history for this project
      loadConversations(data.project_id);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  // Load all conversations for the current project
  const loadConversations = async (projectId) => {
    if (!projectId) return;
    
    setLoadingHistory(true);
    try {
      const headers = await getHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/analysis/projects/${projectId}/conversations`,
        { headers }
      );
      
      if (!response.ok) throw new Error('Failed to load conversations');
      const data = await response.json();
      setConversations(data.conversations || []);
    } catch (err) {
      console.error('Error loading conversations:', err);
      setConversations([]);
    } finally {
      setLoadingHistory(false);
    }
  };

  // Load a specific conversation and restore its state
  const loadConversation = async (conv) => {
    if (!currentProject || !conv.conversation_id) return;
    
    setLoadingConversation(true);
    setError('');
    
    try {
      const headers = await getHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/analysis/projects/${currentProject.project_id}/conversations/${conv.conversation_id}`,
        { headers }
      );
      
      if (!response.ok) throw new Error('Failed to load conversation');
      const data = await response.json();
      
      // Restore conversation state
      setConversationId(conv.conversation_id);
      
      // Restore messages from history
      const history = data.history || [];
      const restoredMessages = history.map((msg, idx) => ({
        id: idx,
        role: msg.role,
        content: msg.content,
        timestamp: msg.timestamp || new Date().toISOString()
      }));
      setMessages(restoredMessages);
      
      // Restore document index if available
      if (data.doc_index && data.doc_index.length > 0) {
        setDocIndex(data.doc_index);
      }
      
      // Clear thinking steps (they're from past queries)
      setThinkingSteps([]);
      
      // Close history panel after loading
      setShowHistory(false);
      
    } catch (err) {
      setError(err.message);
    } finally {
      setLoadingConversation(false);
    }
  };

  // Delete a conversation
  const deleteConversation = async (convId, e) => {
    e.stopPropagation(); // Prevent triggering loadConversation
    
    if (!confirm('Delete this conversation? This cannot be undone.')) return;
    
    try {
      const headers = await getHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/analysis/projects/${currentProject.project_id}/conversations/${convId}`,
        { method: 'DELETE', headers }
      );
      
      if (!response.ok) throw new Error('Failed to delete conversation');
      
      // Remove from list
      setConversations(prev => prev.filter(c => c.conversation_id !== convId));
      
      // If this was the active conversation, start a new one
      if (conversationId === convId) {
        startNewChat();
      }
    } catch (err) {
      setError(err.message);
    }
  };

  // Rename a conversation
  const renameConversation = async (convId, newTitle) => {
    if (!newTitle.trim()) {
      setRenamingConv(null);
      return;
    }
    
    try {
      const headers = await getHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/analysis/projects/${currentProject.project_id}/conversations/${convId}`,
        { 
          method: 'PATCH', 
          headers,
          body: JSON.stringify({ title: newTitle.trim() })
        }
      );
      
      if (!response.ok) throw new Error('Failed to rename conversation');
      
      // Update in list
      setConversations(prev => prev.map(c => 
        c.conversation_id === convId 
          ? { ...c, title: newTitle.trim() }
          : c
      ));
      
      setRenamingConv(null);
      setRenameValue('');
    } catch (err) {
      setError(err.message);
    }
  };

  // Export conversation as JSON or text
  const exportConversation = (conv) => {
    const data = {
      title: conv.title || 'Untitled Conversation',
      exported_at: new Date().toISOString(),
      messages: messages.map(m => ({
        role: m.role,
        content: m.content
      }))
    };
    
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `conversation-${conv.conversation_id?.substring(0, 8) || 'export'}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  // Start a new chat (reset conversation state)
  const startNewChat = () => {
    setConversationId(generateConversationId());
    setMessages([]);
    setThinkingSteps([]);
    setDocIndex([]);
    setShowDocIndex(false);
    setShowHistory(false);
  };

  const deleteProject = async (projectId) => {
    if (!confirm('Are you sure you want to delete this project? This cannot be undone.')) return;
    
    try {
      const headers = await getHeaders();
      const response = await fetch(`${API_BASE_URL}/api/analysis/projects/${projectId}`, {
        method: 'DELETE',
        headers
      });
      
      if (!response.ok) throw new Error('Failed to delete project');
      setProjects(prev => prev.filter(p => p.project_id !== projectId));
      
      if (currentProject?.project_id === projectId) {
        setCurrentProject(null);
        setView('list');
      }
    } catch (err) {
      setError(err.message);
    }
  };

  const handleFileUpload = async (e) => {
    const files = e.target.files;
    if (!files || files.length === 0 || !currentProject) return;
    
    setUploading(true);
    setUploadProgress('Preparing upload...');
    setError('');
    
    try {
      const headers = await getHeaders();
      
      const fileInfos = Array.from(files).map(f => ({
        filename: f.name,
        content_type: f.type || 'application/octet-stream'
      }));
      
      const presignResponse = await fetch(
        `${API_BASE_URL}/api/analysis/projects/${currentProject.project_id}/presigned-upload`,
        {
          method: 'POST',
          headers,
          body: JSON.stringify({ files: fileInfos })
        }
      );
      
      if (!presignResponse.ok) throw new Error('Failed to get upload URLs');
      const { upload_urls } = await presignResponse.json();
      
      const uploadedFiles = [];
      for (let i = 0; i < files.length; i++) {
        const file = files[i];
        const urlInfo = upload_urls[i];
        
        setUploadProgress(`Uploading ${file.name} (${i + 1}/${files.length})...`);
        
        await fetch(urlInfo.upload_url, {
          method: 'PUT',
          body: file,
          headers: { 'Content-Type': file.type || 'application/octet-stream' }
        });
        
        uploadedFiles.push({
          doc_id: urlInfo.doc_id,
          filename: urlInfo.filename,
          s3_key: urlInfo.s3_key
        });
      }
      
      setUploadProgress('Processing documents...');
      const confirmResponse = await fetch(
        `${API_BASE_URL}/api/analysis/projects/${currentProject.project_id}/confirm-upload`,
        {
          method: 'POST',
          headers,
          body: JSON.stringify({ files: uploadedFiles })
        }
      );
      
      if (!confirmResponse.ok) throw new Error('Failed to confirm upload');
      
      await openProject(currentProject);
      setUploadProgress('');
    } catch (err) {
      setError(err.message);
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const startIndexing = async () => {
    if (!currentProject) return;
    
    setIndexing(true);
    setIndexProgress({ status: 'starting', message: 'Starting indexing...' });
    setError('');
    
    try {
      const headers = await getHeaders();
      
      const response = await fetch(
        `${API_BASE_URL}/api/analysis/projects/${currentProject.project_id}/index/start`,
        { method: 'POST', headers }
      );
      
      if (!response.ok) throw new Error('Failed to start indexing');
      const data = await response.json();
      
      if (data.status === 'complete') {
        setIndexProgress({ status: 'complete', message: 'All documents already indexed' });
        setTimeout(() => {
          setIndexing(false);
          setIndexProgress(null);
        }, 2000);
        return;
      }
      
      const taskId = data.task_id;
      const pollStatus = async () => {
        const statusResponse = await fetch(
          `${API_BASE_URL}/api/analysis/projects/${currentProject.project_id}/index/status?task_id=${taskId}`,
          { headers }
        );
        
        if (!statusResponse.ok) throw new Error('Failed to get status');
        const status = await statusResponse.json();
        
        if (status.status === 'running') {
          const progress = status.progress || {};
          setIndexProgress({
            status: 'running',
            message: `Indexing ${progress.current_document || ''}...`,
            documentsComplete: progress.documents_complete || 0,
            totalDocuments: progress.total_documents || 0,
            totalChunks: progress.total_chunks || 0
          });
          setTimeout(pollStatus, 2000);
        } else if (status.status === 'completed') {
          setIndexProgress({ status: 'complete', message: 'Indexing complete!' });
          await openProject(currentProject);
          setTimeout(() => {
            setIndexing(false);
            setIndexProgress(null);
          }, 2000);
        } else if (status.status === 'failed') {
          throw new Error(status.error || 'Indexing failed');
        } else {
          setTimeout(pollStatus, 2000);
        }
      };
      
      setTimeout(pollStatus, 1000);
    } catch (err) {
      setError(err.message);
      setIndexing(false);
      setIndexProgress(null);
    }
  };

  const deleteDocument = async (docId) => {
    if (!confirm('Delete this document?')) return;
    
    try {
      const headers = await getHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/analysis/projects/${currentProject.project_id}/documents/${docId}`,
        { method: 'DELETE', headers }
      );
      
      if (!response.ok) throw new Error('Failed to delete document');
      await openProject(currentProject);
    } catch (err) {
      setError(err.message);
    }
  };

  // Cancel ongoing query
  const cancelQuery = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    setQuerying(false);
    setThinkingSteps([]);
  };

  const runQuery = async (e) => {
    e.preventDefault();
    if (!query.trim() || !currentProject) return;
    
    const userMessage = query.trim();
    setQuery('');
    
    // Ensure we have a conversation ID
    let currentConvId = conversationId;
    if (!currentConvId) {
      currentConvId = generateConversationId();
      setConversationId(currentConvId);
    }
    
    setMessages(prev => [...prev, { role: 'user', content: userMessage }]);
    setQuerying(true);
    setThinkingSteps([]);
    setError('');
    
    // Create abort controller for this request
    abortControllerRef.current = new AbortController();
    
    let assistantMessage = '';
    
    try {
      const headers = await getHeaders();
      
      // Send conversation_id - backend manages full history with sliding window
      const response = await fetch(
        `${API_BASE_URL}/api/analysis/projects/${currentProject.project_id}/query`,
        {
          method: 'POST',
          headers,
          body: JSON.stringify({ 
            query: userMessage,
            conversation_id: currentConvId
          }),
          signal: abortControllerRef.current.signal
        }
      );
      
      if (!response.ok) throw new Error('Query failed');
      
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
          if (!line.startsWith('data: ')) continue;
          
          try {
            const event = JSON.parse(line.substring(6));
            
            if (event.type === 'start') {
              setThinkingSteps(prev => [...prev, 'Starting analysis...']);
            } else if (event.type === 'intent') {
              const intentLabels = {
                'analytical': 'Mode: Structured Analysis',
                'conversational': 'Mode: Conversational Explanation', 
                'direct': 'Mode: Direct Answer',
                'utility': 'Mode: Utility/Formatting',
                'reformat': 'Mode: Reformatting Previous Response'
              };
              setThinkingSteps(prev => [...prev, intentLabels[event.intent] || `Query type: ${event.intent}`]);
            } else if (event.type === 'searching') {
              setThinkingSteps(prev => [...prev, event.message]);
            } else if (event.type === 'hyde') {
              setThinkingSteps(prev => [...prev, 'HyDE: Generated hypothetical answer for better retrieval']);
            } else if (event.type === 'thinking') {
              setThinkingSteps(prev => [...prev, event.step]);
            } else if (event.type === 'doc_index') {
              // Store consistent document index for the conversation
              if (event.documents && event.documents.length > 0) {
                setDocIndex(event.documents);
              }
            } else if (event.type === 'found') {
              setThinkingSteps(prev => [...prev, `Found ${event.chunks} relevant passages from ${event.documents?.length || 0} documents`]);
            } else if (event.type === 'generating') {
              setThinkingSteps(prev => [...prev, event.message]);
            } else if (event.type === 'content') {
              // Clear thinking steps as soon as content starts streaming
              if (assistantMessage === '') {
                setThinkingSteps([]);
              }
              assistantMessage += event.content;
              setMessages(prev => {
                const newMessages = [...prev];
                const lastMsg = newMessages[newMessages.length - 1];
                if (lastMsg?.role === 'assistant') {
                  lastMsg.content = assistantMessage;
                } else {
                  newMessages.push({ role: 'assistant', content: assistantMessage });
                }
                return newMessages;
              });
            } else if (event.type === 'complete') {
              // Ensure thinking steps are cleared (safety net)
              setThinkingSteps([]);
              // Refresh conversation history to include this new query
              if (currentProject?.project_id) {
                loadConversations(currentProject.project_id);
              }
            } else if (event.type === 'error') {
              throw new Error(event.error);
            }
          } catch (parseErr) {
            console.error('Parse error:', parseErr);
          }
        }
      }
    } catch (err) {
      // Handle different error types
      if (err.name === 'AbortError') {
        // User cancelled - don't show as error
        setMessages(prev => [...prev, { role: 'assistant', content: '_Query cancelled._' }]);
      } else if (!navigator.onLine) {
        setError('No internet connection. Please check your network and try again.');
        setMessages(prev => [...prev, { role: 'assistant', content: 'Error: No internet connection. Please check your network.' }]);
      } else if (err.message === 'Query failed') {
        setError('Server error. Please try again in a moment.');
        setMessages(prev => [...prev, { role: 'assistant', content: 'Error: Server temporarily unavailable. Please try again.' }]);
      } else {
        setError(err.message);
        setMessages(prev => [...prev, { role: 'assistant', content: `Error: ${err.message}` }]);
      }
    } finally {
      setQuerying(false);
      setThinkingSteps([]);
      abortControllerRef.current = null;
    }
  };

  // Render project list - Dark theme
  const renderProjectList = () => (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-bold text-white">Document Analysis</h1>
          <p className="text-slate-400 mt-1">Upload documents and analyze them with AI</p>
        </div>
        <button
          onClick={() => setShowNewProject(true)}
          className="flex items-center gap-2 px-4 py-2 bg-purple-600 hover:bg-purple-500 text-white rounded-lg transition shadow-lg shadow-purple-500/25"
        >
          <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 4v16m8-8H4" />
          </svg>
          New Project
        </button>
      </div>

      {/* New Project Modal */}
      {showNewProject && (
        <div className="fixed inset-0 bg-black/70 flex items-center justify-center z-50 p-4">
          <div className="bg-slate-800 rounded-2xl shadow-2xl max-w-md w-full p-6 border border-slate-700">
            <h2 className="text-xl font-bold text-white mb-4">Create New Project</h2>
            <form onSubmit={createProject} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-slate-300 mb-1">Project Name</label>
                <input
                  type="text"
                  value={newProjectName}
                  onChange={(e) => setNewProjectName(e.target.value)}
                  placeholder="e.g., Climate Policy Analysis"
                  className="w-full px-4 py-2 bg-slate-900 border border-slate-600 rounded-lg text-white placeholder-slate-500 focus:ring-2 focus:ring-purple-500 focus:border-transparent"
                  autoFocus
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-300 mb-1">Description (optional)</label>
                <textarea
                  value={newProjectDesc}
                  onChange={(e) => setNewProjectDesc(e.target.value)}
                  placeholder="What is this project about?"
                  rows={3}
                  className="w-full px-4 py-2 bg-slate-900 border border-slate-600 rounded-lg text-white placeholder-slate-500 focus:ring-2 focus:ring-purple-500 focus:border-transparent resize-none"
                />
              </div>
              <div className="flex gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setShowNewProject(false)}
                  className="flex-1 px-4 py-2 border border-slate-600 text-slate-300 rounded-lg hover:bg-slate-700 transition"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={creating || !newProjectName.trim()}
                  className="flex-1 px-4 py-2 bg-purple-600 hover:bg-purple-500 text-white rounded-lg transition disabled:opacity-50"
                >
                  {creating ? 'Creating...' : 'Create Project'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Projects Grid */}
      {loading ? (
        <div className="flex items-center justify-center py-12">
          <div className="animate-spin rounded-full h-10 w-10 border-t-2 border-b-2 border-purple-500"></div>
        </div>
      ) : projects.length === 0 ? (
        <div className="text-center py-12 bg-slate-800/50 backdrop-blur-sm rounded-2xl border border-slate-700">
          <div className="inline-flex items-center justify-center w-16 h-16 rounded-full bg-purple-500/20 mb-4">
            <svg className="w-8 h-8 text-purple-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
            </svg>
          </div>
          <h3 className="text-lg font-semibold text-white mb-2">No projects yet</h3>
          <p className="text-slate-400 mb-4">Create your first project to start analyzing documents</p>
          <button
            onClick={() => setShowNewProject(true)}
            className="px-4 py-2 bg-purple-600 hover:bg-purple-500 text-white rounded-lg transition"
          >
            Create Project
          </button>
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {projects.map((project) => (
            <div
              key={project.project_id}
              className="bg-slate-800/50 backdrop-blur-sm rounded-xl border border-slate-700 p-5 hover:border-purple-500/50 hover:shadow-lg hover:shadow-purple-500/10 transition cursor-pointer group"
              onClick={() => openProject(project)}
            >
              <div className="flex items-start justify-between mb-3">
                <div className="w-10 h-10 rounded-lg bg-purple-500/20 flex items-center justify-center">
                  <svg className="w-5 h-5 text-purple-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M3 7v10a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-6l-2-2H5a2 2 0 00-2 2z" />
                  </svg>
                </div>
                <button
                  onClick={(e) => { e.stopPropagation(); deleteProject(project.project_id); }}
                  className="p-1 text-slate-500 hover:text-red-400 opacity-0 group-hover:opacity-100 transition"
                >
                  <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                  </svg>
                </button>
              </div>
              <h3 className="font-semibold text-white mb-1 truncate">{project.name}</h3>
              {project.description && (
                <p className="text-sm text-slate-400 mb-3 line-clamp-2">{project.description}</p>
              )}
              <div className="flex items-center gap-4 text-xs text-slate-500">
                <span className="flex items-center gap-1">
                  <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                  </svg>
                  {project.documents?.length || 0} docs
                </span>
                {project.index_stats?.indexed && (
                  <span className="flex items-center gap-1 text-green-400">
                    <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M5 13l4 4L19 7" />
                    </svg>
                    Indexed
                  </span>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );

  // Render project detail with two-column layout - Dark theme
  const renderProjectDetail = () => {
    if (!currentProject) return null;
    
    const documents = currentProject.documents || [];
    const unindexedCount = documents.filter(d => !d.indexed).length;
    const indexedCount = documents.filter(d => d.indexed).length;
    
    return (
      <div className="h-[calc(100vh-6rem)] flex flex-col">
        {/* Header */}
        <div className="flex items-center gap-4 mb-4 flex-shrink-0">
          <button
            onClick={() => { setView('list'); setCurrentProject(null); setMessages([]); setDocIndex([]); setShowDocIndex(false); setConversationId(null); setConversations([]); setShowHistory(false); }}
            className="p-2 hover:bg-slate-700/50 rounded-lg transition"
          >
            <svg className="w-5 h-5 text-slate-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M15 19l-7-7 7-7" />
            </svg>
          </button>
          <div className="flex-1 min-w-0">
            <h1 className="text-xl font-bold text-white truncate">{currentProject.name}</h1>
            {currentProject.description && (
              <p className="text-slate-400 text-sm truncate">{currentProject.description}</p>
            )}
          </div>
        </div>

        {/* Two Column Layout */}
        <div className="flex-1 flex gap-2 md:gap-4 min-h-0 relative">
          {/* Left Column - Documents (Collapsible) */}
          {/* On mobile: overlay drawer. On desktop: side panel */}
          <div className={`
            ${docsCollapsed 
              ? 'hidden md:flex w-12' 
              : 'absolute md:relative inset-0 md:inset-auto z-20 md:z-auto w-full md:w-80 lg:w-96'
            }
            bg-slate-800/95 md:bg-slate-800/80 backdrop-blur-sm rounded-xl border border-slate-700 flex flex-col overflow-hidden transition-all duration-300 flex-shrink-0
          `}>
            {/* Collapsed View - Desktop only */}
            {docsCollapsed ? (
              <div className="hidden md:flex flex-col items-center py-4 h-full">
                <button
                  onClick={() => setDocsCollapsed(false)}
                  className="p-2 hover:bg-slate-700/50 rounded-lg transition mb-4"
                  title="Expand Documents"
                >
                  <svg className="w-5 h-5 text-slate-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 5l7 7-7 7" />
                  </svg>
                </button>
                <div className="flex-1 flex flex-col items-center gap-2">
                  <div className="w-8 h-8 rounded-lg bg-purple-500/20 flex items-center justify-center">
                    <svg className="w-4 h-4 text-purple-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                    </svg>
                  </div>
                  <span className="text-xs text-slate-500 [writing-mode:vertical-lr] rotate-180">{documents.length} docs</span>
                </div>
              </div>
            ) : (
              <>
            {/* Documents Header */}
            <div className="p-3 md:p-4 border-b border-slate-700 flex-shrink-0">
              <div className="flex items-center justify-between mb-3">
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setDocsCollapsed(true)}
                    className="p-1.5 hover:bg-slate-700/50 rounded transition"
                    title="Close Documents"
                  >
                    <svg className="w-4 h-4 text-slate-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                    </svg>
                  </button>
                  <h2 className="font-semibold text-white text-sm md:text-base">Documents</h2>
                </div>
                <span className="text-xs text-slate-500">{documents.length} files</span>
              </div>
              <div className="flex gap-2">
                {unindexedCount > 0 && (
                  <button
                    onClick={startIndexing}
                    disabled={indexing}
                    className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 bg-emerald-600 hover:bg-emerald-500 text-white text-xs rounded-lg transition disabled:opacity-50"
                  >
                    {indexing ? (
                      <>
                        <div className="animate-spin rounded-full h-3 w-3 border-t-2 border-b-2 border-white"></div>
                        Indexing...
                      </>
                    ) : (
                      <>
                        <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
                        </svg>
                        Index ({unindexedCount})
                      </>
                    )}
                  </button>
                )}
                <label className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 bg-purple-600 hover:bg-purple-500 text-white text-xs rounded-lg transition cursor-pointer">
                  <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12" />
                  </svg>
                  Upload
                  <input
                    ref={fileInputRef}
                    type="file"
                    multiple
                    accept=".pdf,.docx,.txt"
                    onChange={handleFileUpload}
                    className="hidden"
                  />
                </label>
              </div>
            </div>

            {/* Progress Indicator */}
            {(uploading || indexing) && (
              <div className="px-4 py-3 bg-purple-500/10 border-b border-purple-500/30 flex-shrink-0">
                <div className="flex items-center gap-2 text-sm">
                  <div className="animate-spin rounded-full h-4 w-4 border-t-2 border-b-2 border-purple-400"></div>
                  <span className="text-purple-300 truncate">
                    {uploadProgress || indexProgress?.message || 'Processing...'}
                  </span>
                </div>
                {indexProgress && indexProgress.totalDocuments > 0 && (
                  <div className="mt-2">
                    <div className="h-1.5 bg-slate-700 rounded-full overflow-hidden">
                      <div 
                        className="h-full bg-purple-500 transition-all duration-300"
                        style={{ width: `${(indexProgress.documentsComplete / indexProgress.totalDocuments) * 100}%` }}
                      />
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Document List */}
            <div className="flex-1 overflow-y-auto p-2">
              {documents.length === 0 ? (
                <div className="text-center py-8 text-slate-500">
                  <svg className="w-10 h-10 mx-auto mb-2 text-slate-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                  </svg>
                  <p className="text-sm">No documents yet</p>
                  <p className="text-xs text-slate-600 mt-1">Upload PDFs, DOCX, or TXT</p>
                </div>
              ) : (
                <div className="space-y-1">
                  {documents.map((doc) => (
                    <div
                      key={doc.doc_id}
                      className="flex items-center gap-2 p-2 rounded-lg hover:bg-slate-700/50 transition group"
                    >
                      <div className={`w-7 h-7 rounded flex-shrink-0 flex items-center justify-center ${doc.indexed ? 'bg-emerald-500/20' : 'bg-slate-700'}`}>
                        <svg className={`w-3.5 h-3.5 ${doc.indexed ? 'text-emerald-400' : 'text-slate-500'}`} fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          {doc.indexed ? (
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M5 13l4 4L19 7" />
                          ) : (
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                          )}
                        </svg>
                      </div>
                      <div className="flex-1 min-w-0">
                        <p className="text-sm font-medium text-slate-200 truncate">{doc.filename}</p>
                        <p className="text-xs text-slate-500">
                          {doc.num_pages || doc.page_count} pg{doc.indexed ? ` • ${doc.chunks_count || doc.chunk_count || 0} chunks` : ''}
                        </p>
                      </div>
                      <button
                        onClick={() => deleteDocument(doc.doc_id)}
                        className="p-1 text-slate-600 hover:text-red-400 opacity-0 group-hover:opacity-100 transition flex-shrink-0"
                      >
                        <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                        </svg>
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
              </>
            )}
          </div>

          {/* Right Column - Chat (expands when docs collapsed) */}
          <div className="flex-1 bg-slate-800/80 backdrop-blur-sm rounded-xl border border-slate-700 flex flex-col overflow-hidden min-w-0">
            {/* Chat Header - Responsive */}
            <div className="p-3 md:p-4 border-b border-slate-700 flex-shrink-0">
              <div className="flex flex-col gap-2">
                {/* Top row - Title + Mobile docs button */}
                <div className="flex items-center justify-between">
                  <div className="flex-1 min-w-0">
                    <h2 className="font-semibold text-white text-sm md:text-base">Ask Questions</h2>
                    <p className="text-[10px] md:text-xs text-slate-500 mt-0.5 truncate">
                      {indexedCount > 0 
                        ? `${indexedCount} docs ready` 
                        : 'Index docs first'}
                    </p>
                  </div>
                  {/* Mobile: show docs button if collapsed */}
                  {docsCollapsed && (
                    <button
                      onClick={() => setDocsCollapsed(false)}
                      className="md:hidden p-2 bg-purple-600 rounded-lg text-white"
                      title="Show Documents"
                    >
                      <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                      </svg>
                    </button>
                  )}
                </div>
                
                {/* Buttons row - scrollable on mobile */}
                <div className="flex items-center gap-1.5 md:gap-2 overflow-x-auto pb-1 -mx-1 px-1" style={{ scrollbarWidth: 'none', msOverflowStyle: 'none' }}>
                  {/* History Button */}
                  <button
                    onClick={() => setShowHistory(!showHistory)}
                    className={`flex items-center gap-1 md:gap-1.5 px-2 md:px-3 py-1.5 text-[10px] md:text-xs rounded-lg transition whitespace-nowrap flex-shrink-0 ${
                      showHistory 
                        ? 'bg-blue-500/30 text-blue-300 border border-blue-500/50' 
                        : 'bg-slate-700/50 text-slate-400 hover:bg-slate-700 border border-slate-600'
                    }`}
                  >
                    <svg className="w-3.5 h-3.5 md:w-3.5 md:h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
                    </svg>
                    <span className="hidden sm:inline">History</span>
                    {conversations.length > 0 && (
                      <span className="px-1 py-0.5 bg-blue-500/30 rounded text-blue-300 text-[9px] md:text-[10px]">
                        {conversations.length}
                      </span>
                    )}
                  </button>
                  
                  {/* New Chat Button */}
                  <button
                    onClick={startNewChat}
                    className="flex items-center gap-1 md:gap-1.5 px-2 md:px-3 py-1.5 text-[10px] md:text-xs rounded-lg transition bg-slate-700/50 text-slate-400 hover:bg-slate-700 border border-slate-600 whitespace-nowrap flex-shrink-0"
                  >
                    <svg className="w-3.5 h-3.5 md:w-3.5 md:h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 4v16m8-8H4" />
                    </svg>
                    <span className="hidden sm:inline">New</span>
                  </button>
                  
                  <button
                    onClick={() => setShowUserGuide(!showUserGuide)}
                    className={`flex items-center gap-1 md:gap-1.5 px-2 md:px-3 py-1.5 text-[10px] md:text-xs rounded-lg transition whitespace-nowrap flex-shrink-0 ${
                      showUserGuide 
                        ? 'bg-purple-500/30 text-purple-300 border border-purple-500/50' 
                        : 'bg-slate-700/50 text-slate-400 hover:bg-slate-700 border border-slate-600'
                    }`}
                  >
                    <svg className="w-3.5 h-3.5 md:w-3.5 md:h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                    </svg>
                    <span className="hidden sm:inline">Guide</span>
                  </button>
                  {docIndex.length > 0 && (
                    <button
                      onClick={() => setShowDocIndex(!showDocIndex)}
                      className={`flex items-center gap-1 md:gap-1.5 px-2 md:px-3 py-1.5 text-[10px] md:text-xs rounded-lg transition whitespace-nowrap flex-shrink-0 ${
                        showDocIndex 
                          ? 'bg-purple-500/30 text-purple-300 border border-purple-500/50' 
                          : 'bg-slate-700/50 text-slate-400 hover:bg-slate-700 border border-slate-600'
                      }`}
                    >
                      <svg className="w-3.5 h-3.5 md:w-3.5 md:h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                      </svg>
                      <span className="hidden sm:inline">Docs</span>
                    </button>
                  )}
                </div>
              </div>
              
              {/* User Guide */}
              {showUserGuide && (
                <div className="mt-3 p-4 bg-slate-900/50 rounded-lg border border-slate-600 max-h-80 overflow-y-auto">
                  <h3 className="text-sm font-semibold text-purple-400 mb-3">How Document Analysis Works</h3>
                  
                  <div className="space-y-4 text-xs text-slate-300">
                    <div>
                      <h4 className="font-medium text-white mb-1">Response Modes</h4>
                      <p className="text-slate-400 mb-2">The AI automatically detects what type of response you need:</p>
                      <ul className="space-y-2 ml-2">
                        <li><span className="text-purple-400">Structured Analysis</span> - For summaries, key findings, comparisons. Use phrases like "summarize", "key findings", "compare".</li>
                        <li><span className="text-purple-400">Conversational Explanation</span> - For in-depth explanations in flowing prose. Use phrases like "tell me more", "explain in depth", "why is this important".</li>
                        <li><span className="text-purple-400">Direct Answer</span> - For specific factual questions. Use phrases like "what year", "who authored", "how many".</li>
                        <li><span className="text-purple-400">Statistics Extraction</span> - For actual numerical data (dollar amounts, percentages, counts). Use phrases like "give me all stats", "what are the numbers", "show funding amounts", "list all statistics and values".</li>
                        <li><span className="text-purple-400">Utility</span> - For formatted lists and citations. Use phrases like "list all", "show citations".</li>
                      </ul>
                    </div>

                    <div>
                      <h4 className="font-medium text-white mb-1">Document Citations</h4>
                      <p className="text-slate-400">Responses include citations like [Doc 1], [Doc 2]. Click "Doc Index" to see which document each number refers to. Numbers stay consistent throughout your conversation.</p>
                    </div>

                    <div>
                      <h4 className="font-medium text-white mb-1">Tips for Better Results</h4>
                      <ul className="space-y-1 ml-2 text-slate-400">
                        <li>Be specific in your questions</li>
                        <li>Ask follow-up questions to go deeper</li>
                        <li>Use "explain" or "tell me more" for detailed explanations instead of templates</li>
                        <li>Reference document numbers from previous answers for continuity</li>
                        <li>For numerical data, ask for "stats with values" or "actual numbers" to get figures, not just metric names</li>
                      </ul>
                    </div>
                  </div>
                </div>
              )}

              {/* Document Index Legend */}
              {showDocIndex && docIndex.length > 0 && (
                <div className="mt-3 p-3 bg-slate-900/50 rounded-lg border border-slate-600">
                  <p className="text-xs text-purple-400 font-medium mb-2">Document Reference Index</p>
                  <p className="text-xs text-slate-500 mb-2">These numbers stay consistent throughout the conversation:</p>
                  <div className="space-y-1 max-h-32 overflow-y-auto">
                    {docIndex.map((doc) => (
                      <div key={doc.doc_id} className="flex items-center gap-2 text-xs">
                        <span className="w-8 text-purple-400 font-mono">[{doc.num}]</span>
                        <span className="text-slate-300 truncate">{doc.name}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Conversation History Panel */}
              {showHistory && (
                <div className="mt-3 p-3 bg-slate-900/80 rounded-lg border border-blue-500/30 relative shadow-xl backdrop-blur-sm">
                  <div className="flex items-center justify-between mb-3">
                    <p className="text-xs text-blue-400 font-medium">Conversation History</p>
                    <div className="flex items-center gap-2">
                      {loadingHistory && (
                        <div className="animate-spin rounded-full h-3 w-3 border-t-2 border-b-2 border-blue-400"></div>
                      )}
                      <button
                        onClick={() => setShowHistory(false)}
                        className="p-1 text-slate-500 hover:text-slate-300 transition"
                        title="Close history"
                      >
                        <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                        </svg>
                      </button>
                    </div>
                  </div>
                  
                  {conversations.length === 0 ? (
                    <div className="text-center py-4">
                      <svg className="w-8 h-8 mx-auto mb-2 text-slate-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z" />
                      </svg>
                      <p className="text-xs text-slate-500">No conversations yet</p>
                      <p className="text-xs text-slate-600 mt-1">Start chatting to create your first conversation</p>
                    </div>
                  ) : (
                    <div className="space-y-1.5 max-h-48 overflow-y-auto">
                      {conversations.map((conv) => (
                        <div
                          key={conv.conversation_id}
                          className={`group flex items-center gap-2 p-2 rounded-lg transition ${
                            conversationId === conv.conversation_id
                              ? 'bg-blue-500/20 border border-blue-500/40'
                              : 'hover:bg-slate-800 border border-transparent'
                          }`}
                        >
                          {renamingConv === conv.conversation_id ? (
                            /* Inline rename input */
                            <form
                              className="flex-1 flex gap-1"
                              onSubmit={(e) => { e.preventDefault(); renameConversation(conv.conversation_id, renameValue); }}
                            >
                              <input
                                type="text"
                                value={renameValue}
                                onChange={(e) => setRenameValue(e.target.value)}
                                className="flex-1 px-2 py-1 text-xs bg-slate-800 border border-blue-500 rounded text-white focus:outline-none"
                                autoFocus
                                onBlur={() => renameConversation(conv.conversation_id, renameValue)}
                                onKeyDown={(e) => e.key === 'Escape' && setRenamingConv(null)}
                              />
                            </form>
                          ) : (
                            /* Normal display */
                            <div
                              className="flex-1 min-w-0 cursor-pointer"
                              onClick={() => loadConversation(conv)}
                            >
                              <p className={`text-xs font-medium truncate ${
                                conversationId === conv.conversation_id ? 'text-blue-300' : 'text-slate-300'
                              }`}>
                                {conv.title?.substring(0, 50) || 'Untitled conversation'}
                                {conv.title?.length > 50 && '...'}
                              </p>
                              <p className="text-[10px] text-slate-500 mt-0.5">
                                {conv.message_count || 0} messages · {new Date(conv.updated_at || conv.created_at).toLocaleDateString()}
                              </p>
                            </div>
                          )}
                          <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 transition flex-shrink-0">
                            {/* Rename button */}
                            <button
                              onClick={(e) => { 
                                e.stopPropagation(); 
                                setRenamingConv(conv.conversation_id); 
                                setRenameValue(conv.title || ''); 
                              }}
                              className="p-1 text-slate-600 hover:text-blue-400"
                              title="Rename conversation"
                            >
                              <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M11 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-5m-1.414-9.414a2 2 0 112.828 2.828L11.828 15H9v-2.828l8.586-8.586z" />
                              </svg>
                            </button>
                            {/* Export button (only for active conversation) */}
                            {conversationId === conv.conversation_id && messages.length > 0 && (
                              <button
                                onClick={(e) => { e.stopPropagation(); exportConversation(conv); }}
                                className="p-1 text-slate-600 hover:text-green-400"
                                title="Export conversation"
                              >
                                <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4" />
                                </svg>
                              </button>
                            )}
                            {/* Delete button */}
                            <button
                              onClick={(e) => deleteConversation(conv.conversation_id, e)}
                              className="p-1 text-slate-600 hover:text-red-400"
                              title="Delete conversation"
                            >
                              <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                              </svg>
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                  
                  {loadingConversation && (
                    <div className="absolute inset-0 bg-slate-900/80 flex items-center justify-center rounded-lg">
                      <div className="flex items-center gap-2 text-sm text-blue-400">
                        <div className="animate-spin rounded-full h-4 w-4 border-t-2 border-b-2 border-blue-400"></div>
                        Loading conversation...
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Messages Area */}
            <div className="flex-1 overflow-y-auto p-4 space-y-4">
              {messages.length === 0 && indexedCount > 0 && (
                <div className="text-center py-12">
                  <div className="inline-flex items-center justify-center w-14 h-14 rounded-full bg-purple-500/20 mb-4">
                    <svg className="w-7 h-7 text-purple-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M8 10h.01M12 10h.01M16 10h.01M9 16H5a2 2 0 01-2-2V6a2 2 0 012-2h14a2 2 0 012 2v8a2 2 0 01-2 2h-5l-5 5v-5z" />
                    </svg>
                  </div>
                  <h3 className="text-lg font-medium text-white mb-2">Ready to analyze</h3>
                  <p className="text-slate-400 text-sm max-w-md mx-auto">
                    Ask questions about your documents and get AI-powered insights with citations.
                  </p>
                  <div className="mt-6 flex flex-wrap justify-center gap-2">
                    {['What are the main themes?', 'Summarize key findings', 'Compare positions'].map((q) => (
                      <button
                        key={q}
                        onClick={() => setQuery(q)}
                        className="px-3 py-1.5 text-sm bg-purple-500/20 text-purple-300 rounded-full hover:bg-purple-500/30 transition border border-purple-500/30"
                      >
                        {q}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {messages.length === 0 && indexedCount === 0 && (
                <div className="text-center py-12 text-slate-500">
                  <svg className="w-12 h-12 mx-auto mb-3 text-slate-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
                  </svg>
                  <p className="font-medium text-slate-400">No indexed documents</p>
                  <p className="text-sm mt-1 text-slate-500">Upload and index documents first</p>
                </div>
              )}

              {messages.map((msg, idx) => (
                <div
                  key={idx}
                  className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
                >
                  <div
                    className={`max-w-[85%] rounded-2xl px-4 py-3 ${
                      msg.role === 'user'
                        ? 'bg-purple-600 text-white'
                        : 'bg-slate-700/80 text-slate-200'
                    }`}
                  >
                    {msg.role === 'user' ? (
                      <p className="text-sm">{msg.content}</p>
                    ) : (
                      <div className="prose prose-sm prose-invert max-w-none">
                        <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>{msg.content}</ReactMarkdown>
                      </div>
                    )}
                  </div>
                </div>
              ))}

              {/* Thinking Steps - Perplexity style */}
              {thinkingSteps.length > 0 && (
                <div className="flex justify-start">
                  <div className="max-w-[85%] bg-slate-700/50 rounded-2xl px-5 py-4 border border-purple-500/30">
                    <div className="space-y-2">
                      {thinkingSteps.map((step, stepIndex) => (
                        <div key={stepIndex} className="flex items-start gap-3">
                          {/* Connecting line */}
                          <div className="flex flex-col items-center">
                            <div className={`w-2 h-2 rounded-full mt-1.5 ${
                              stepIndex === thinkingSteps.length - 1 ? 'bg-purple-400 animate-pulse' : 'bg-purple-500/50'
                            }`}></div>
                            {stepIndex < thinkingSteps.length - 1 && (
                              <div className="w-0.5 h-6 bg-purple-500/30 mt-1"></div>
                            )}
                          </div>
                          <div className="flex-1 pt-0.5">
                            <p className="text-sm text-slate-300">{step}</p>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}

              <div ref={chatEndRef} />
            </div>

            {/* Input Area - Responsive */}
            <div className="p-2 md:p-4 border-t border-slate-700 flex-shrink-0">
              <form onSubmit={runQuery} className="flex gap-2 md:gap-3">
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder={indexedCount > 0 ? "Ask about your docs..." : "Index docs first..."}
                  className="flex-1 px-3 md:px-4 py-2.5 md:py-3 bg-slate-900 border border-slate-600 rounded-xl text-sm md:text-base text-white placeholder-slate-500 focus:ring-2 focus:ring-purple-500 focus:border-transparent disabled:opacity-50"
                  disabled={querying || indexedCount === 0}
                />
                {querying ? (
                  <button
                    type="button"
                    onClick={cancelQuery}
                    className="px-3 md:px-5 py-2.5 md:py-3 bg-red-600 hover:bg-red-500 text-white rounded-xl transition flex items-center justify-center"
                    title="Cancel query"
                  >
                    <svg className="w-4 h-4 md:w-5 md:h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                    </svg>
                  </button>
                ) : (
                  <button
                    type="submit"
                    disabled={!query.trim() || indexedCount === 0}
                    className="px-3 md:px-5 py-2.5 md:py-3 bg-purple-600 hover:bg-purple-500 text-white rounded-xl transition disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center"
                  >
                    <svg className="w-4 h-4 md:w-5 md:h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M14 5l7 7m0 0l-7 7m7-7H3" />
                    </svg>
                  </button>
                )}
              </form>
            </div>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-900 via-purple-900/20 to-slate-900 p-4">
      <div className="max-w-7xl mx-auto">
        {/* Error Display */}
        {error && (
          <div className="mb-4 p-4 bg-red-500/20 border border-red-500/50 rounded-lg flex items-center gap-3">
            <svg className="w-5 h-5 text-red-400 flex-shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
            <span className="text-red-300 text-sm">{error}</span>
            <button onClick={() => setError('')} className="ml-auto text-red-400 hover:text-red-300">
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>
          </div>
        )}

        {/* Main Content */}
        {view === 'list' && renderProjectList()}
        {view === 'project' && renderProjectDetail()}
      </div>
    </div>
  );
}

export default DocumentAnalysis;
