import { useState, useEffect, useRef } from 'react';
import { useAuth } from '../../context/AuthContext';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

const API_BASE_URL = import.meta.env.VITE_API_URL || '';

// Dark theme markdown components
const markdownComponents = {
  h1: ({ children }) => <h1 className="text-2xl font-bold text-emerald-300 mt-6 mb-4">{children}</h1>,
  h2: ({ children }) => <h2 className="text-xl font-bold text-emerald-400 mt-5 mb-3 pb-2 border-b border-emerald-500/30">{children}</h2>,
  h3: ({ children }) => <h3 className="text-lg font-semibold text-emerald-400 mt-4 mb-2">{children}</h3>,
  p: ({ children }) => <p className="mb-3 text-slate-300 leading-relaxed">{children}</p>,
  ul: ({ children }) => <ul className="list-disc list-inside space-y-1 my-3 ml-4">{children}</ul>,
  ol: ({ children }) => <ol className="list-decimal list-inside space-y-1 my-3 ml-4">{children}</ol>,
  li: ({ children }) => <li className="text-slate-300">{children}</li>,
  strong: ({ children }) => <strong className="font-semibold text-white">{children}</strong>,
  table: ({ children }) => <div className="overflow-x-auto my-4"><table className="min-w-full border-collapse border border-emerald-500/30">{children}</table></div>,
  thead: ({ children }) => <thead className="bg-emerald-500/10">{children}</thead>,
  th: ({ children }) => <th className="border border-emerald-500/30 px-3 py-2 text-left font-semibold text-emerald-300">{children}</th>,
  td: ({ children }) => <td className="border border-emerald-500/30 px-3 py-2 text-slate-300">{children}</td>,
};

function EvidenceTracing() {
  const { getAuthToken } = useAuth();
  
  // View state
  const [view, setView] = useState('list'); // 'list', 'project'
  const [activeTab, setActiveTab] = useState('workspace');
  
  // Project state
  const [projects, setProjects] = useState([]);
  const [currentProject, setCurrentProject] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  
  // New project form
  const [showNewProject, setShowNewProject] = useState(false);
  const [newProjectName, setNewProjectName] = useState('');
  const [newProjectDesc, setNewProjectDesc] = useState('');
  const [newProjectEQs, setNewProjectEQs] = useState('');
  const [creating, setCreating] = useState(false);
  
  // Collection state
  const [showNewCollection, setShowNewCollection] = useState(false);
  const [newCollectionName, setNewCollectionName] = useState('');
  const [newCollectionType, setNewCollectionType] = useState('fora');
  const [creatingCollection, setCreatingCollection] = useState(false);
  
  // Upload state
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState('');
  const [selectedCollection, setSelectedCollection] = useState(null);
  const fileInputRef = useRef(null);
  
  // Analysis state
  const [analyzing, setAnalyzing] = useState(false);
  const [analysisProgress, setAnalysisProgress] = useState([]);
  const [analysisType, setAnalysisType] = useState('');
  
  // Results state
  const [traceMatrix, setTraceMatrix] = useState(null);
  const [comparisonData, setComparisonData] = useState(null);
  
  // Guide state
  const [showGuide, setShowGuide] = useState(false);
  
  const tabs = [
    { id: 'workspace', label: 'Documents', icon: '' },
    { id: 'narratives', label: 'Narratives', icon: '' },
    { id: 'traces', label: 'Traces', icon: '' },
    { id: 'actors', label: 'Actors', icon: '' },
    { id: 'patterns', label: 'Patterns', icon: '' },
    { id: 'gaps', label: 'Gaps', icon: '' },
    { id: 'comparison', label: 'Comparison', icon: '' },
    { id: 'guide', label: 'Guide', icon: '?' },
  ];
  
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

  const loadProjects = async () => {
    setLoading(true);
    setError('');
    try {
      const headers = await getHeaders();
      const response = await fetch(`${API_BASE_URL}/api/evidence/projects`, { headers });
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
      const eqs = newProjectEQs.split('\n').filter(eq => eq.trim());
      
      const response = await fetch(`${API_BASE_URL}/api/evidence/projects`, {
        method: 'POST',
        headers,
        body: JSON.stringify({
          name: newProjectName.trim(),
          description: newProjectDesc.trim(),
          evaluation_questions: eqs
        })
      });
      
      if (!response.ok) throw new Error('Failed to create project');
      const data = await response.json();
      
      setProjects(prev => [data.project, ...prev]);
      setNewProjectName('');
      setNewProjectDesc('');
      setNewProjectEQs('');
      setShowNewProject(false);
      openProject(data.project);
    } catch (err) {
      setError(err.message);
    } finally {
      setCreating(false);
    }
  };

  const openProject = async (project, preserveTab = false) => {
    setLoading(true);
    setError('');
    try {
      const headers = await getHeaders();
      const response = await fetch(`${API_BASE_URL}/api/evidence/projects/${project.project_id}`, { headers });
      if (!response.ok) throw new Error('Failed to load project');
      const data = await response.json();
      setCurrentProject(data.project);
      setView('project');
      if (!preserveTab) {
        setActiveTab('workspace');
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const deleteProject = async (projectId) => {
    if (!confirm('Delete this project and all its data? This cannot be undone.')) return;
    
    try {
      const headers = await getHeaders();
      await fetch(`${API_BASE_URL}/api/evidence/projects/${projectId}`, {
        method: 'DELETE',
        headers
      });
      setProjects(prev => prev.filter(p => p.project_id !== projectId));
      if (currentProject?.project_id === projectId) {
        setCurrentProject(null);
        setView('list');
      }
    } catch (err) {
      setError(err.message);
    }
  };

  const createCollection = async (e) => {
    e.preventDefault();
    if (!newCollectionName.trim() || !currentProject) return;
    
    setCreatingCollection(true);
    try {
      const headers = await getHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/evidence/projects/${currentProject.project_id}/collections`,
        {
          method: 'POST',
          headers,
          body: JSON.stringify({
            name: newCollectionName.trim(),
            collection_type: newCollectionType
          })
        }
      );
      
      if (!response.ok) throw new Error('Failed to create collection');
      
      await openProject(currentProject);
      setNewCollectionName('');
      setShowNewCollection(false);
    } catch (err) {
      setError(err.message);
    } finally {
      setCreatingCollection(false);
    }
  };

  const handleFileUpload = async (e, collectionId) => {
    const files = e.target.files;
    if (!files || files.length === 0 || !currentProject) return;
    
    setUploading(true);
    setError('');
    
    const totalFiles = files.length;
    let uploaded = 0;
    
    try {
      for (const file of files) {
        setUploadProgress(`Uploading ${file.name} (${uploaded + 1}/${totalFiles})...`);
        
        const formData = new FormData();
        formData.append('files', file);
        
        const response = await fetch(
          `${API_BASE_URL}/api/evidence/projects/${currentProject.project_id}/collections/${collectionId}/upload`,
          {
            method: 'POST',
            body: formData
          }
        );
        
        if (!response.ok) {
          const errorText = await response.text();
          console.error('Upload error:', response.status, errorText);
          throw new Error(`Upload failed for ${file.name}: ${response.status}`);
        }
        
        uploaded++;
        setUploadProgress(`Uploaded ${file.name} ✓ (${uploaded}/${totalFiles})`);
      }
      
      setUploadProgress(`All ${totalFiles} files uploaded successfully!`);
      await openProject(currentProject);
      
      setTimeout(() => setUploadProgress(''), 2000);
    } catch (err) {
      console.error('Upload exception:', err);
      setError(err.message);
      setUploadProgress('');
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };
  
  const deleteDocument = async (collectionId, docId, filename) => {
    if (!confirm(`Delete "${filename}"? This will also remove it from the search index.`)) return;
    
    try {
      const response = await fetch(
        `${API_BASE_URL}/api/evidence/projects/${currentProject.project_id}/collections/${collectionId}/documents/${docId}`,
        { method: 'DELETE' }
      );
      
      if (!response.ok) throw new Error('Delete failed');
      
      await openProject(currentProject);
    } catch (err) {
      setError(err.message);
    }
  };

  const indexCollection = async (collectionId) => {
    if (!currentProject) return;
    
    setAnalyzing(true);
    setAnalysisType('indexing');
    setAnalysisProgress([]);
    
    try {
      const headers = await getHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/evidence/projects/${currentProject.project_id}/collections/${collectionId}/index`,
        { method: 'POST', headers }
      );
      
      await processSSE(response);
      await openProject(currentProject);
    } catch (err) {
      setError(err.message);
    } finally {
      setAnalyzing(false);
      setAnalysisType('');
    }
  };

  const extractNarratives = async () => {
    if (!currentProject) return;
    
    setAnalyzing(true);
    setAnalysisType('extracting');
    setAnalysisProgress([]);
    
    try {
      const headers = await getHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/evidence/projects/${currentProject.project_id}/extract-narratives`,
        {
          method: 'POST',
          headers,
          body: JSON.stringify({ context: currentProject.description })
        }
      );
      
      await processSSE(response);
      await openProject(currentProject, true);
      setActiveTab('narratives');
    } catch (err) {
      setError(err.message);
    } finally {
      setAnalyzing(false);
      setAnalysisType('');
    }
  };

  const runTrace = async () => {
    if (!currentProject) return;
    
    setAnalyzing(true);
    setAnalysisType('tracing');
    setAnalysisProgress([]);
    
    try {
      const headers = await getHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/evidence/projects/${currentProject.project_id}/trace`,
        {
          method: 'POST',
          headers,
          body: JSON.stringify({ verify_with_llm: true })
        }
      );
      
      const result = await processSSE(response);
      if (result?.trace_matrix) {
        setTraceMatrix(result.trace_matrix);
      }
      await openProject(currentProject, true);
      setActiveTab('traces');
    } catch (err) {
      setError(err.message);
    } finally {
      setAnalyzing(false);
      setAnalysisType('');
    }
  };

  const analyzeActors = async () => {
    if (!currentProject) return;
    
    setAnalyzing(true);
    setAnalysisType('actors');
    setAnalysisProgress([]);
    
    try {
      const headers = await getHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/evidence/projects/${currentProject.project_id}/actors`,
        {
          method: 'POST',
          headers,
          body: JSON.stringify({ context: currentProject.description })
        }
      );
      
      await processSSE(response);
      await openProject(currentProject, true);
      setActiveTab('actors');
    } catch (err) {
      setError(err.message);
    } finally {
      setAnalyzing(false);
      setAnalysisType('');
    }
  };

  const detectPatterns = async () => {
    if (!currentProject) return;
    
    setAnalyzing(true);
    setAnalysisType('patterns');
    setAnalysisProgress([]);
    
    try {
      const headers = await getHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/evidence/projects/${currentProject.project_id}/patterns`,
        {
          method: 'POST',
          headers,
          body: JSON.stringify({ context: currentProject.description })
        }
      );
      
      await processSSE(response);
      await openProject(currentProject, true);
      setActiveTab('patterns');
    } catch (err) {
      setError(err.message);
    } finally {
      setAnalyzing(false);
      setAnalysisType('');
    }
  };

  const analyzeGaps = async () => {
    if (!currentProject) return;
    
    setAnalyzing(true);
    setAnalysisType('gaps');
    setAnalysisProgress([]);
    
    try {
      const headers = await getHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/evidence/projects/${currentProject.project_id}/gaps`,
        {
          method: 'POST',
          headers,
          body: JSON.stringify({ context: currentProject.description })
        }
      );
      
      await processSSE(response);
      await openProject(currentProject, true);
      setActiveTab('gaps');
    } catch (err) {
      setError(err.message);
    } finally {
      setAnalyzing(false);
      setAnalysisType('');
    }
  };

  const generateComparison = async () => {
    if (!currentProject) return;
    
    setAnalyzing(true);
    setAnalysisType('comparison');
    setAnalysisProgress([]);
    
    try {
      const headers = await getHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/evidence/projects/${currentProject.project_id}/comparison`,
        {
          method: 'POST',
          headers,
          body: JSON.stringify({ context: currentProject.description })
        }
      );
      
      const result = await processSSE(response);
      if (result) {
        setComparisonData(result);
      }
      setActiveTab('comparison');
    } catch (err) {
      setError(err.message);
    } finally {
      setAnalyzing(false);
      setAnalysisType('');
    }
  };

  const processSSE = async (response) => {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let result = null;
    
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
          
          if (event.type === 'error') {
            throw new Error(event.error);
          }
          
          if (event.type === 'complete') {
            result = event;
          }
          
          // Build detailed progress message
          let message = null;
          
          if (event.type === 'start') {
            message = event.message;
          } else if (event.type === 'phase') {
            message = `--- ${event.message} ---`;
          } else if (event.type === 'phase_complete') {
            message = `[Phase ${event.phase} Complete] ${event.message}`;
          } else if (event.type === 'processing') {
            const stepLabels = {
              'downloading': 'Downloading',
              'extracting_text': 'Extracting text',
              'generating_context': 'Generating context',
              'chunking': 'Chunking',
              'uploading_to_index': 'Uploading to index'
            };
            const stepLabel = stepLabels[event.step] || event.step || '';
            const phasePrefix = event.phase ? `[P${event.phase}] ` : '';
            message = `${phasePrefix}[${event.current}/${event.total}] ${event.document}${stepLabel ? ': ' + stepLabel : ''}`;
          } else if (event.type === 'chunk_progress') {
            message = `  └─ ${event.document}: Embedding chunk ${event.chunk_current}/${event.chunk_total}`;
          } else if (event.type === 'indexed') {
            message = `[Done] ${event.document}: ${event.chunks} chunks indexed`;
          } else if (event.type === 'entities_found') {
            message = `  └─ Found ${event.count} candidates in ${event.document}`;
          } else if (event.type === 'consolidating') {
            message = event.message;
          } else if (event.type === 'warning') {
            message = `[Warning] ${event.document}: ${event.message}`;
          } else {
            message = event.message || event.step || event.document || 
              (event.type === 'progress' ? `Processing ${event.current}/${event.total}` : null);
          }
          
          if (message) {
            setAnalysisProgress(prev => [...prev.slice(-14), message]);
          }
        } catch (parseErr) {
          if (parseErr.message !== 'error') {
            console.error('Parse error:', parseErr);
          }
        }
      }
    }
    
    return result;
  };

  const exportData = async (exportType, format = 'json') => {
    if (!currentProject) return;
    
    try {
      const headers = await getHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/evidence/projects/${currentProject.project_id}/export`,
        {
          method: 'POST',
          headers,
          body: JSON.stringify({ export_type: exportType, format })
        }
      );
      
      const data = await response.json();
      
      if (data.content) {
        const blob = new Blob([data.content], { type: data.content_type || 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = data.filename || `export.${format}`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
      }
    } catch (err) {
      setError(err.message);
    }
  };

  // Render project list
  const renderProjectList = () => (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-bold text-white">Evidence Tracing</h1>
          <p className="text-slate-400 mt-1">Track evidence narratives across multilateral fora</p>
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={() => setShowGuide(true)}
            className="flex items-center gap-2 px-4 py-2 bg-slate-700 hover:bg-slate-600 text-white rounded-lg transition"
            title="User Guide"
          >
            <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M8.228 9c.549-1.165 2.03-2 3.772-2 2.21 0 4 1.343 4 3 0 1.4-1.278 2.575-3.006 2.907-.542.104-.994.54-.994 1.093m0 3h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
            Help
          </button>
          <button
            onClick={() => setShowNewProject(true)}
            className="flex items-center gap-2 px-4 py-2 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg transition shadow-lg shadow-emerald-500/25"
          >
            <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 4v16m8-8H4" />
            </svg>
            New Project
          </button>
        </div>
      </div>

      {/* New Project Modal */}
      {showNewProject && (
        <div className="fixed inset-0 bg-black/70 flex items-center justify-center z-50 p-4">
          <div className="bg-slate-800 rounded-2xl shadow-2xl max-w-lg w-full p-6 border border-slate-700 max-h-[90vh] overflow-y-auto">
            <h2 className="text-xl font-bold text-white mb-4">Create Evidence Tracing Project</h2>
            <form onSubmit={createProject} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-slate-300 mb-1">Project Name</label>
                <input
                  type="text"
                  value={newProjectName}
                  onChange={(e) => setNewProjectName(e.target.value)}
                  placeholder="e.g., RF Climate Health Analysis"
                  className="w-full px-4 py-2 bg-slate-900 border border-slate-600 rounded-lg text-white placeholder-slate-500 focus:ring-2 focus:ring-emerald-500"
                  autoFocus
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-300 mb-1">Description</label>
                <textarea
                  value={newProjectDesc}
                  onChange={(e) => setNewProjectDesc(e.target.value)}
                  placeholder="Describe the analysis context..."
                  rows={3}
                  className="w-full px-4 py-2 bg-slate-900 border border-slate-600 rounded-lg text-white placeholder-slate-500 focus:ring-2 focus:ring-emerald-500 resize-none"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-300 mb-1">Evaluation Questions (one per line)</label>
                <textarea
                  value={newProjectEQs}
                  onChange={(e) => setNewProjectEQs(e.target.value)}
                  placeholder="EQ1: How have evidence narratives been adopted?&#10;EQ2: What patterns exist across fora?"
                  rows={4}
                  className="w-full px-4 py-2 bg-slate-900 border border-slate-600 rounded-lg text-white placeholder-slate-500 focus:ring-2 focus:ring-emerald-500 resize-none font-mono text-sm"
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
                  className="flex-1 px-4 py-2 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg transition disabled:opacity-50"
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
          <div className="animate-spin rounded-full h-10 w-10 border-t-2 border-b-2 border-emerald-500"></div>
        </div>
      ) : projects.length === 0 ? (
        <div className="text-center py-12 bg-slate-800/50 backdrop-blur-sm rounded-2xl border border-slate-700">
          <div className="inline-flex items-center justify-center w-16 h-16 rounded-full bg-emerald-500/20 mb-4">
            <svg className="w-8 h-8 text-emerald-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
            </svg>
          </div>
          <h3 className="text-lg font-semibold text-white mb-2">No projects yet</h3>
          <p className="text-slate-400 mb-4">Create your first evidence tracing project</p>
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {projects.map((project) => (
            <div
              key={project.project_id}
              className="bg-slate-800/50 backdrop-blur-sm rounded-xl border border-slate-700 p-5 hover:border-emerald-500/50 hover:shadow-lg hover:shadow-emerald-500/10 transition cursor-pointer group"
              onClick={() => openProject(project)}
            >
              <div className="flex items-start justify-between mb-3">
                <div className="w-10 h-10 rounded-lg bg-emerald-500/20 flex items-center justify-center">
                  <svg className="w-5 h-5 text-emerald-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z" />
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
                <span>{project.collection_count || 0} collections</span>
                <span>{project.narrative_count || 0} narratives</span>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );

  // Render project detail
  const renderProjectDetail = () => {
    if (!currentProject) return null;
    
    const collections = currentProject.collections || [];
    const narratives = currentProject.narratives || [];
    const actors = currentProject.actors || [];
    const patterns = currentProject.patterns || [];
    const gaps = currentProject.gaps || [];
    
    const sourceCollection = collections.find(c => c.collection_type === 'source');
    const targetCollections = collections.filter(c => c.collection_type !== 'source');
    
    return (
      <div className="h-[calc(100vh-6rem)] flex flex-col">
        {/* Header */}
        <div className="flex items-center gap-4 mb-4 flex-shrink-0">
          <button
            onClick={() => { setView('list'); setCurrentProject(null); }}
            className="p-2 hover:bg-slate-700/50 rounded-lg transition"
          >
            <svg className="w-5 h-5 text-slate-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M15 19l-7-7 7-7" />
            </svg>
          </button>
          <div className="flex-1 min-w-0">
            <h1 className="text-xl font-bold text-white truncate">{currentProject.name}</h1>
            <p className="text-slate-400 text-sm truncate">{currentProject.description}</p>
          </div>
          <button
            onClick={() => exportData('report')}
            className="px-3 py-1.5 text-sm bg-slate-700 hover:bg-slate-600 text-white rounded-lg transition"
          >
            Export Report
          </button>
        </div>

        {/* Tab Navigation */}
        <div className="flex gap-1 overflow-x-auto pb-2 mb-4 flex-shrink-0">
          {tabs.map(tab => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`px-4 py-2 rounded-lg text-sm font-medium transition whitespace-nowrap ${
                activeTab === tab.id
                  ? 'bg-emerald-600 text-white'
                  : 'bg-slate-800/50 text-slate-400 hover:bg-slate-700'
              }`}
            >
              <span className="mr-2">{tab.icon}</span>
              {tab.label}
            </button>
          ))}
        </div>

        {/* Upload Progress */}
        {uploadProgress && (
          <div className="mb-4 p-3 bg-blue-500/10 border border-blue-500/30 rounded-lg flex-shrink-0">
            <div className="flex items-center gap-3">
              {uploading && (
                <div className="animate-spin rounded-full h-4 w-4 border-t-2 border-b-2 border-blue-400"></div>
              )}
              <span className={`text-sm ${uploadProgress.includes('✓') || uploadProgress.includes('successfully') ? 'text-emerald-300' : 'text-blue-300'}`}>
                {uploadProgress}
              </span>
            </div>
          </div>
        )}

        {/* Analysis Progress */}
        {analyzing && (
          <div className="mb-4 p-4 bg-emerald-500/10 border border-emerald-500/30 rounded-lg flex-shrink-0">
            <div className="flex items-center gap-3 mb-2">
              <div className="animate-spin rounded-full h-5 w-5 border-t-2 border-b-2 border-emerald-400"></div>
              <span className="text-emerald-300 font-medium capitalize">{analysisType}...</span>
            </div>
            <div className="space-y-1 text-sm text-slate-400 max-h-32 overflow-y-auto font-mono">
              {analysisProgress.map((msg, i) => (
                <div key={i} className={msg.startsWith('[Done]') ? 'text-emerald-400' : msg.startsWith('[Warning]') ? 'text-amber-400' : ''}>{msg}</div>
              ))}
            </div>
          </div>
        )}

        {/* Tab Content */}
        <div className="flex-1 overflow-y-auto bg-slate-800/50 rounded-xl border border-slate-700 p-4">
          {activeTab === 'workspace' && (
            <div className="space-y-6">
              {/* Source Collection */}
              <div>
                <h3 className="text-lg font-semibold text-white mb-3">Source Documents (Key Messages)</h3>
                {sourceCollection ? (
                  <div className="bg-slate-900/50 rounded-lg p-4 border border-emerald-500/30">
                    <div className="flex items-center justify-between mb-3">
                      <span className="font-medium text-emerald-300">{sourceCollection.name}</span>
                      <div className="flex gap-2">
                        <label className="px-3 py-1.5 text-xs bg-emerald-600 hover:bg-emerald-500 text-white rounded cursor-pointer transition">
                          Upload
                          <input
                            type="file"
                            multiple
                            accept=".pdf,.docx,.txt"
                            className="hidden"
                            onChange={(e) => handleFileUpload(e, sourceCollection.collection_id)}
                          />
                        </label>
                        {sourceCollection.documents?.some(d => !d.indexed) && (
                          <button
                            onClick={() => indexCollection(sourceCollection.collection_id)}
                            disabled={analyzing}
                            className="px-3 py-1.5 text-xs bg-amber-600 hover:bg-amber-500 text-white rounded transition disabled:opacity-50"
                          >
                            Index
                          </button>
                        )}
                      </div>
                    </div>
                    <div className="space-y-2 max-h-60 overflow-y-auto">
                      {sourceCollection.documents?.map(doc => (
                        <div key={doc.doc_id} className="flex items-center justify-between gap-2 text-sm bg-slate-800/50 rounded px-2 py-1.5 group">
                          <div className="flex items-center gap-2 min-w-0 flex-1">
                            <span className={`w-2 h-2 rounded-full flex-shrink-0 ${doc.indexed ? 'bg-emerald-400' : 'bg-amber-400'}`}></span>
                            <span className="text-slate-300 truncate" title={doc.filename}>{doc.filename}</span>
                          </div>
                          <div className="flex items-center gap-2 flex-shrink-0">
                            {doc.indexed && (
                              <span className="text-emerald-400 text-xs">{doc.chunk_count || 0} chunks</span>
                            )}
                            {doc.page_count > 0 && (
                              <span className="text-slate-500 text-xs">{doc.page_count} pages</span>
                            )}
                            <button
                              onClick={() => deleteDocument(sourceCollection.collection_id, doc.doc_id, doc.filename)}
                              className="text-red-400 hover:text-red-300 opacity-0 group-hover:opacity-100 transition p-1"
                              title="Delete document"
                            >
                              <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                              </svg>
                            </button>
                          </div>
                        </div>
                      ))}
                      {!sourceCollection.documents?.length && (
                        <p className="text-slate-500 text-sm">No documents uploaded yet</p>
                      )}
                    </div>
                    {sourceCollection.documents?.every(d => d.indexed) && sourceCollection.documents?.length > 0 && (
                      <button
                        onClick={extractNarratives}
                        disabled={analyzing}
                        className="mt-4 w-full px-4 py-2 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg transition disabled:opacity-50"
                      >
                        Extract Narratives
                      </button>
                    )}
                  </div>
                ) : (
                  <button
                    onClick={() => { setShowNewCollection(true); setNewCollectionType('source'); }}
                    className="w-full p-4 border-2 border-dashed border-emerald-500/30 rounded-lg text-emerald-400 hover:border-emerald-500/50 transition"
                  >
                    + Create Source Collection
                  </button>
                )}
              </div>

              {/* Target Collections */}
              <div>
                <div className="flex items-center justify-between mb-3">
                  <h3 className="text-lg font-semibold text-white">Target Collections (Fora/Countries)</h3>
                  <button
                    onClick={() => { setShowNewCollection(true); setNewCollectionType('fora'); }}
                    className="px-3 py-1.5 text-sm bg-slate-700 hover:bg-slate-600 text-white rounded-lg transition"
                  >
                    + Add Collection
                  </button>
                </div>
                <div className="grid gap-4 md:grid-cols-2">
                  {targetCollections.map(col => (
                    <div key={col.collection_id} className="bg-slate-900/50 rounded-lg p-4 border border-slate-600">
                      <div className="flex items-center justify-between mb-2">
                        <span className="font-medium text-white">{col.name}</span>
                        <span className="text-xs px-2 py-0.5 rounded bg-slate-700 text-slate-300 capitalize">{col.collection_type}</span>
                      </div>
                      <div className="flex items-center gap-2 mb-3">
                        <label className="px-2 py-1 text-xs bg-emerald-600 hover:bg-emerald-500 text-white rounded cursor-pointer transition">
                          Upload
                          <input
                            type="file"
                            multiple
                            accept=".pdf,.docx,.txt"
                            className="hidden"
                            onChange={(e) => handleFileUpload(e, col.collection_id)}
                          />
                        </label>
                        {col.documents?.some(d => !d.indexed) && (
                          <button
                            onClick={() => indexCollection(col.collection_id)}
                            disabled={analyzing}
                            className="px-2 py-1 text-xs bg-amber-600 hover:bg-amber-500 text-white rounded transition disabled:opacity-50"
                          >
                            Index
                          </button>
                        )}
                      </div>
                      
                      {/* Document list */}
                      <div className="space-y-1 max-h-40 overflow-y-auto mb-2">
                        {col.documents?.map(doc => (
                          <div key={doc.doc_id} className="flex items-center justify-between gap-2 text-xs bg-slate-800/50 rounded px-2 py-1 group">
                            <div className="flex items-center gap-1.5 min-w-0 flex-1">
                              <span className={`w-1.5 h-1.5 rounded-full flex-shrink-0 ${doc.indexed ? 'bg-emerald-400' : 'bg-amber-400'}`}></span>
                              <span className="text-slate-300 truncate" title={doc.filename}>{doc.filename}</span>
                            </div>
                            <div className="flex items-center gap-1.5 flex-shrink-0">
                              {doc.indexed && (
                                <span className="text-emerald-400">{doc.chunk_count || 0}c</span>
                              )}
                              <button
                                onClick={() => deleteDocument(col.collection_id, doc.doc_id, doc.filename)}
                                className="text-red-400 hover:text-red-300 opacity-0 group-hover:opacity-100 transition"
                                title="Delete"
                              >
                                ×
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                      
                      <div className="text-xs text-slate-400">
                        {col.documents?.length || 0} documents
                        {col.documents?.filter(d => d.indexed).length > 0 && (
                          <span className="text-emerald-400 ml-2">
                            ({col.documents.filter(d => d.indexed).length} indexed)
                          </span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
                {narratives.length > 0 && targetCollections.some(c => c.documents?.some(d => d.indexed)) && (
                  <button
                    onClick={runTrace}
                    disabled={analyzing}
                    className="mt-4 w-full px-4 py-2 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg transition disabled:opacity-50"
                  >
                    Run Narrative Tracing
                  </button>
                )}
              </div>

              {/* Analysis Actions */}
              {narratives.length > 0 && (
                <div>
                  <h3 className="text-lg font-semibold text-white mb-3">Analysis Actions</h3>
                  <div className="grid gap-3 md:grid-cols-4">
                    <button
                      onClick={analyzeActors}
                      disabled={analyzing}
                      className="px-4 py-3 bg-slate-700 hover:bg-slate-600 text-white rounded-lg transition disabled:opacity-50"
                    >
                      Map Actors
                    </button>
                    <button
                      onClick={detectPatterns}
                      disabled={analyzing}
                      className="px-4 py-3 bg-slate-700 hover:bg-slate-600 text-white rounded-lg transition disabled:opacity-50"
                    >
                      Detect Patterns
                    </button>
                    <button
                      onClick={analyzeGaps}
                      disabled={analyzing}
                      className="px-4 py-3 bg-slate-700 hover:bg-slate-600 text-white rounded-lg transition disabled:opacity-50"
                    >
                      Analyze Gaps
                    </button>
                    <button
                      onClick={generateComparison}
                      disabled={analyzing}
                      className="px-4 py-3 bg-slate-700 hover:bg-slate-600 text-white rounded-lg transition disabled:opacity-50"
                    >
                      Generate Comparison
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          {activeTab === 'narratives' && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-4">
                  <h3 className="text-lg font-semibold text-white">Extracted Narratives ({narratives.length})</h3>
                  {narratives.length > 0 && (
                    <div className="flex items-center gap-2 text-sm">
                      <span className="text-emerald-400">
                        {narratives.filter(n => n.verified).length} verified
                      </span>
                      <span className="text-slate-500">|</span>
                      <span className="text-amber-400">
                        {narratives.filter(n => !n.verified && n.verification_status !== 'pending').length} unverified
                      </span>
                    </div>
                  )}
                </div>
                <button
                  onClick={() => exportData('narratives', 'csv')}
                  className="px-3 py-1.5 text-sm bg-slate-700 hover:bg-slate-600 text-white rounded-lg transition"
                >
                  Export CSV
                </button>
              </div>
              {narratives.length === 0 ? (
                <p className="text-slate-400">No narratives extracted yet. Upload source documents and run extraction.</p>
              ) : (
                <div className="space-y-4">
                  {narratives.map((n, i) => (
                    <div key={n.narrative_id || i} className={`bg-slate-900/50 rounded-lg p-4 border ${
                      n.verified ? 'border-emerald-500/30' : 
                      n.verification_status === 'unverified' ? 'border-amber-500/30' : 
                      'border-slate-600'
                    }`}>
                      <div className="flex items-start justify-between gap-4">
                        <div className="flex-1">
                          <div className="flex items-center gap-2 mb-2 flex-wrap">
                            <span className="text-emerald-400 font-mono text-sm">{n.narrative_id}</span>
                            
                            {/* Verification Badge */}
                            {n.verified ? (
                              <span className="text-xs px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 flex items-center gap-1">
                                <svg className="w-3 h-3" fill="currentColor" viewBox="0 0 20 20">
                                  <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clipRule="evenodd" />
                                </svg>
                                Verified
                              </span>
                            ) : n.verification_status === 'unverified' ? (
                              <span className="text-xs px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 flex items-center gap-1">
                                <svg className="w-3 h-3" fill="currentColor" viewBox="0 0 20 20">
                                  <path fillRule="evenodd" d="M8.257 3.099c.765-1.36 2.722-1.36 3.486 0l5.58 9.92c.75 1.334-.213 2.98-1.742 2.98H4.42c-1.53 0-2.493-1.646-1.743-2.98l5.58-9.92zM11 13a1 1 0 11-2 0 1 1 0 012 0zm-1-8a1 1 0 00-1 1v3a1 1 0 002 0V6a1 1 0 00-1-1z" clipRule="evenodd" />
                                </svg>
                                Unverified
                              </span>
                            ) : null}
                            
                            {/* Confidence Score */}
                            {typeof n.confidence_score === 'number' && (
                              <span className={`text-xs px-2 py-0.5 rounded ${
                                n.confidence_score >= 0.8 ? 'bg-emerald-500/20 text-emerald-300' :
                                n.confidence_score >= 0.5 ? 'bg-amber-500/20 text-amber-300' :
                                'bg-red-500/20 text-red-300'
                              }`}>
                                {Math.round(n.confidence_score * 100)}% confidence
                              </span>
                            )}
                            
                            {/* Legacy confidence label */}
                            {!n.confidence_score && n.confidence && (
                              <span className={`text-xs px-2 py-0.5 rounded ${
                                n.confidence === 'high' ? 'bg-emerald-500/20 text-emerald-300' :
                                n.confidence === 'medium' ? 'bg-amber-500/20 text-amber-300' :
                                'bg-slate-500/20 text-slate-300'
                              }`}>{n.confidence}</span>
                            )}
                          </div>
                          
                          <p className="text-white mb-3">{n.text}</p>
                          
                          {/* Source Quote with Citation */}
                          {n.source_quote && (
                            <div className={`mb-3 p-3 rounded-lg ${
                              n.verified ? 'bg-emerald-500/10 border border-emerald-500/20' : 
                              'bg-slate-800/50 border border-slate-600'
                            }`}>
                              <p className="text-sm text-slate-300 italic">
                                "{n.source_quote}"
                              </p>
                              <div className="flex items-center gap-2 mt-2 text-xs text-slate-500">
                                <span>Source: {n.source_doc_name || 'Unknown'}</span>
                                {n.quote_location && <span>| {n.quote_location}</span>}
                                {typeof n.quote_match_score === 'number' && n.quote_match_score > 0 && (
                                  <span className={n.quote_match_score >= 0.8 ? 'text-emerald-400' : 'text-amber-400'}>
                                    | Match: {Math.round(n.quote_match_score * 100)}%
                                  </span>
                                )}
                              </div>
                            </div>
                          )}
                          
                          {/* Verification Notes */}
                          {n.verification_notes && n.verification_status === 'unverified' && (
                            <p className="text-xs text-amber-400/80 mb-3 bg-amber-500/10 p-2 rounded">
                              Note: {n.verification_notes}
                            </p>
                          )}
                          
                          <div className="flex flex-wrap gap-2">
                            {n.themes?.map((theme, ti) => (
                              <span key={ti} className="text-xs px-2 py-1 rounded-full bg-emerald-500/20 text-emerald-300">
                                {theme}
                              </span>
                            ))}
                          </div>
                        </div>
                        <div className="text-right text-sm text-slate-500">
                          {n.traces?.length || 0} traces
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {activeTab === 'traces' && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="text-lg font-semibold text-white">Trace Results</h3>
                <button
                  onClick={() => exportData('traces', 'csv')}
                  className="px-3 py-1.5 text-sm bg-slate-700 hover:bg-slate-600 text-white rounded-lg transition"
                >
                  Export CSV
                </button>
              </div>
              {narratives.filter(n => n.traces?.length > 0).length === 0 ? (
                <p className="text-slate-400">No traces found yet. Run narrative tracing to see results.</p>
              ) : (
                <div className="space-y-6">
                  {narratives.filter(n => n.traces?.length > 0).map(n => (
                    <div key={n.narrative_id} className="bg-slate-900/50 rounded-lg p-4 border border-slate-600">
                      <div className="mb-3">
                        <span className="text-emerald-400 font-mono text-sm">{n.narrative_id}</span>
                        <p className="text-white text-sm mt-1">{n.text.substring(0, 150)}...</p>
                      </div>
                      <div className="space-y-2">
                        {n.traces?.map((trace, ti) => (
                          <div key={ti} className="flex items-start gap-3 p-2 bg-slate-800/50 rounded">
                            <span className={`text-xs px-2 py-0.5 rounded whitespace-nowrap ${
                              trace.match_type === 'exact' ? 'bg-emerald-500/20 text-emerald-300' :
                              trace.match_type === 'paraphrase' ? 'bg-blue-500/20 text-blue-300' :
                              trace.match_type === 'theme_reference' ? 'bg-amber-500/20 text-amber-300' :
                              'bg-slate-500/20 text-slate-300'
                            }`}>{trace.match_type}</span>
                            <div className="flex-1 min-w-0">
                              <p className="text-sm text-slate-300 font-medium">{trace.target_doc_name}</p>
                              <p className="text-xs text-slate-500">{trace.collection_name}</p>
                              <p className="text-sm text-slate-400 mt-1 line-clamp-2">{trace.match_text}</p>
                            </div>
                            <span className="text-sm text-slate-500">{(trace.similarity_score * 100).toFixed(0)}%</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {activeTab === 'actors' && (
            <div className="space-y-4">
              <h3 className="text-lg font-semibold text-white">Actor Network ({actors.length} actors)</h3>
              {actors.length === 0 ? (
                <p className="text-slate-400">No actors mapped yet. Run actor analysis from the Workspace tab.</p>
              ) : (
                <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
                  {actors.slice(0, 20).map((actor, i) => (
                    <div key={actor.actor_id || i} className="bg-slate-900/50 rounded-lg p-4 border border-slate-600">
                      <div className="flex items-center gap-2 mb-2">
                        <span className="w-2 h-2 rounded-full bg-emerald-400"></span>
                        <span className="font-medium text-white">{actor.name}</span>
                      </div>
                      <span className="text-xs px-2 py-0.5 rounded bg-slate-700 text-slate-300 capitalize">{actor.actor_type}</span>
                      <div className="mt-2 text-sm text-slate-400">
                        {actor.mentions} mentions • {actor.documents?.length || 0} docs
                      </div>
                      {actor.roles?.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1">
                          {actor.roles.slice(0, 3).map((role, ri) => (
                            <span key={ri} className="text-xs px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-300">{role}</span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {activeTab === 'patterns' && (
            <div className="space-y-4">
              <h3 className="text-lg font-semibold text-white">Detected Patterns ({patterns.length})</h3>
              {patterns.length === 0 ? (
                <p className="text-slate-400">No patterns detected yet. Run pattern detection from the Workspace tab.</p>
              ) : (
                <div className="space-y-4">
                  {patterns.map((pattern, i) => (
                    <div key={pattern.pattern_id || i} className="bg-slate-900/50 rounded-lg p-4 border border-slate-600">
                      <div className="flex items-center gap-2 mb-2">
                        <span className={`text-xs px-2 py-0.5 rounded ${
                          pattern.pattern_type === 'consistent' ? 'bg-emerald-500/20 text-emerald-300' :
                          pattern.pattern_type === 'emerging' ? 'bg-blue-500/20 text-blue-300' :
                          pattern.pattern_type === 'declining' ? 'bg-red-500/20 text-red-300' :
                          pattern.pattern_type === 'contested' ? 'bg-amber-500/20 text-amber-300' :
                          'bg-slate-500/20 text-slate-300'
                        }`}>{pattern.pattern_type}</span>
                        <span className="font-medium text-white">{pattern.name}</span>
                      </div>
                      <p className="text-slate-300 text-sm">{pattern.description}</p>
                      {pattern.significance && (
                        <p className="text-slate-400 text-sm mt-2 italic">{pattern.significance}</p>
                      )}
                      {pattern.groups?.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1">
                          {pattern.groups.map((group, gi) => (
                            <span key={gi} className="text-xs px-2 py-0.5 rounded bg-slate-700 text-slate-300">{group}</span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {activeTab === 'gaps' && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="text-lg font-semibold text-white">Identified Gaps ({gaps.length})</h3>
                {gaps.length > 0 && (
                  <div className="flex items-center gap-2 text-sm">
                    <span className="text-emerald-400">
                      {gaps.filter(g => g.search_conducted).length} verified through search
                    </span>
                  </div>
                )}
              </div>
              {gaps.length === 0 ? (
                <p className="text-slate-400">No gaps analyzed yet. Run gap analysis from the Workspace tab.</p>
              ) : (
                <div className="space-y-4">
                  {gaps.map((gap, i) => (
                    <div key={gap.gap_id || i} className={`bg-slate-900/50 rounded-lg p-4 border ${
                      gap.search_conducted ? 'border-emerald-500/30' : 'border-slate-600'
                    }`}>
                      <div className="flex items-center gap-2 mb-2 flex-wrap">
                        <span className={`text-xs px-2 py-0.5 rounded ${
                          gap.importance === 'critical' ? 'bg-red-500/20 text-red-300' :
                          gap.importance === 'important' ? 'bg-amber-500/20 text-amber-300' :
                          'bg-slate-500/20 text-slate-300'
                        }`}>{gap.importance}</span>
                        <span className={`text-xs px-2 py-0.5 rounded bg-slate-700 text-slate-300`}>{gap.gap_type}</span>
                        {gap.eq_reference && (
                          <span className="text-xs px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300">{gap.eq_reference}</span>
                        )}
                        
                        {/* Verification Badge */}
                        {gap.search_conducted && (
                          <span className="text-xs px-2 py-0.5 rounded bg-blue-500/20 text-blue-300 flex items-center gap-1">
                            <svg className="w-3 h-3" fill="currentColor" viewBox="0 0 20 20">
                              <path fillRule="evenodd" d="M8 4a4 4 0 100 8 4 4 0 000-8zM2 8a6 6 0 1110.89 3.476l4.817 4.817a1 1 0 01-1.414 1.414l-4.816-4.816A6 6 0 012 8z" clipRule="evenodd" />
                            </svg>
                            Verified
                          </span>
                        )}
                        
                        {/* Confidence Score */}
                        {typeof gap.confidence_score === 'number' && (
                          <span className={`text-xs px-2 py-0.5 rounded ${
                            gap.confidence_score >= 0.7 ? 'bg-emerald-500/20 text-emerald-300' :
                            gap.confidence_score >= 0.4 ? 'bg-amber-500/20 text-amber-300' :
                            'bg-slate-500/20 text-slate-300'
                          }`}>
                            {Math.round(gap.confidence_score * 100)}% confident
                          </span>
                        )}
                      </div>
                      
                      <p className="text-white">{gap.description}</p>
                      
                      {/* Search Info */}
                      {gap.search_conducted && (
                        <div className="mt-2 p-2 bg-slate-800/50 rounded text-xs text-slate-400">
                          <div className="flex items-center gap-4">
                            {gap.documents_searched > 0 && (
                              <span>Searched {gap.documents_searched} documents</span>
                            )}
                            {gap.search_terms_used?.length > 0 && (
                              <span>Terms: {gap.search_terms_used.slice(0, 3).join(', ')}</span>
                            )}
                          </div>
                        </div>
                      )}
                      
                      {/* Evidence Found (partial) */}
                      {gap.evidence_found?.length > 0 && (
                        <div className="mt-2 p-2 bg-amber-500/10 border border-amber-500/20 rounded">
                          <p className="text-xs text-amber-300 mb-1">Partial evidence found:</p>
                          <p className="text-xs text-slate-400">{gap.evidence_found[0]}...</p>
                        </div>
                      )}
                      
                      {gap.potential_sources && (Array.isArray(gap.potential_sources) ? gap.potential_sources : [gap.potential_sources]).length > 0 && (
                        <p className="text-slate-400 text-sm mt-2">
                          Potential sources: {(Array.isArray(gap.potential_sources) ? gap.potential_sources : [gap.potential_sources]).join(', ')}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {activeTab === 'comparison' && (
            <div className="space-y-4">
              <h3 className="text-lg font-semibold text-white">Fora Comparison</h3>
              {!comparisonData ? (
                <p className="text-slate-400">No comparison generated yet. Run comparison from the Workspace tab.</p>
              ) : (
                <div className="space-y-6">
                  {comparisonData.summary && (
                    <div className="prose prose-invert max-w-none">
                      <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
                        {comparisonData.summary}
                      </ReactMarkdown>
                    </div>
                  )}
                  {comparisonData.highlights?.length > 0 && (
                    <div>
                      <h4 className="font-medium text-emerald-400 mb-2">Key Highlights</h4>
                      <div className="space-y-2">
                        {comparisonData.highlights.map((h, i) => (
                          <div key={i} className="p-3 bg-slate-900/50 rounded-lg">
                            <span className={`text-xs px-2 py-0.5 rounded mr-2 ${
                              h.type === 'consensus' ? 'bg-emerald-500/20 text-emerald-300' :
                              h.type === 'divergence' ? 'bg-amber-500/20 text-amber-300' :
                              'bg-slate-500/20 text-slate-300'
                            }`}>{h.type}</span>
                            <span className="text-slate-300">{h.description}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {activeTab === 'guide' && (
            <div className="space-y-8 max-w-4xl">
              {/* Overview */}
              <section>
                <h2 className="text-2xl font-bold text-emerald-400 mb-4">Evidence Tracing User Guide</h2>
                <p className="text-slate-300 leading-relaxed">
                  Evidence Tracing helps you track how key messages and evidence narratives appear across multiple documents 
                  and multilateral fora. This tool extracts narratives with verified citations, maps actors, detects patterns, 
                  and identifies gaps in your evidence base.
                </p>
              </section>

              {/* Quick Start */}
              <section>
                <h3 className="text-xl font-semibold text-emerald-300 mb-3 flex items-center gap-2">
                  <span className="w-8 h-8 rounded-full bg-emerald-500/20 flex items-center justify-center text-sm">1</span>
                  Quick Start Workflow
                </h3>
                <div className="bg-slate-900/50 rounded-lg p-4 border border-slate-700">
                  <ol className="space-y-4 text-slate-300">
                    <li className="flex gap-3">
                      <span className="text-emerald-400 font-mono">Step 1:</span>
                      <span><strong className="text-white">Create a Project</strong> - Define your analysis scope with evaluation questions</span>
                    </li>
                    <li className="flex gap-3">
                      <span className="text-emerald-400 font-mono">Step 2:</span>
                      <span><strong className="text-white">Upload Source Documents</strong> - Add your key messages or evidence briefs to the Source Collection</span>
                    </li>
                    <li className="flex gap-3">
                      <span className="text-emerald-400 font-mono">Step 3:</span>
                      <span><strong className="text-white">Index Documents</strong> - Click "Index" to process documents for search</span>
                    </li>
                    <li className="flex gap-3">
                      <span className="text-emerald-400 font-mono">Step 4:</span>
                      <span><strong className="text-white">Extract Narratives</strong> - AI extracts key messages with verified citations</span>
                    </li>
                    <li className="flex gap-3">
                      <span className="text-emerald-400 font-mono">Step 5:</span>
                      <span><strong className="text-white">Add Target Collections</strong> - Upload fora documents (G20, COP, etc.) to trace against</span>
                    </li>
                    <li className="flex gap-3">
                      <span className="text-emerald-400 font-mono">Step 6:</span>
                      <span><strong className="text-white">Run Tracing</strong> - Find where your narratives appear in target documents</span>
                    </li>
                  </ol>
                </div>
              </section>

              {/* Understanding Verification */}
              <section>
                <h3 className="text-xl font-semibold text-emerald-300 mb-3 flex items-center gap-2">
                  <span className="w-8 h-8 rounded-full bg-emerald-500/20 flex items-center justify-center text-sm">2</span>
                  Understanding Verification & Confidence
                </h3>
                <p className="text-slate-400 mb-4">
                  Every extracted narrative is automatically verified against source documents to ensure accuracy:
                </p>
                <div className="grid gap-4 md:grid-cols-2">
                  <div className="bg-slate-900/50 rounded-lg p-4 border border-emerald-500/30">
                    <div className="flex items-center gap-2 mb-2">
                      <span className="text-xs px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 flex items-center gap-1">
                        <svg className="w-3 h-3" fill="currentColor" viewBox="0 0 20 20">
                          <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clipRule="evenodd" />
                        </svg>
                        Verified
                      </span>
                    </div>
                    <p className="text-slate-300 text-sm">The source quote was found in the original document. High reliability.</p>
                  </div>
                  <div className="bg-slate-900/50 rounded-lg p-4 border border-amber-500/30">
                    <div className="flex items-center gap-2 mb-2">
                      <span className="text-xs px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 flex items-center gap-1">
                        <svg className="w-3 h-3" fill="currentColor" viewBox="0 0 20 20">
                          <path fillRule="evenodd" d="M8.257 3.099c.765-1.36 2.722-1.36 3.486 0l5.58 9.92c.75 1.334-.213 2.98-1.742 2.98H4.42c-1.53 0-2.493-1.646-1.743-2.98l5.58-9.92zM11 13a1 1 0 11-2 0 1 1 0 012 0zm-1-8a1 1 0 00-1 1v3a1 1 0 002 0V6a1 1 0 00-1-1z" clipRule="evenodd" />
                        </svg>
                        Unverified
                      </span>
                    </div>
                    <p className="text-slate-300 text-sm">Quote not found verbatim. Review manually before citing.</p>
                  </div>
                </div>
                
                <h4 className="text-lg font-medium text-white mt-6 mb-3">Confidence Scores</h4>
                <div className="space-y-2">
                  <div className="flex items-center gap-3">
                    <span className="text-xs px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 w-32 text-center">80-100%</span>
                    <span className="text-slate-300">High confidence - Citation verified, safe to use</span>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="text-xs px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 w-32 text-center">50-79%</span>
                    <span className="text-slate-300">Medium confidence - Review recommended before citing</span>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="text-xs px-2 py-0.5 rounded bg-red-500/20 text-red-300 w-32 text-center">0-49%</span>
                    <span className="text-slate-300">Low confidence - Manual verification required</span>
                  </div>
                </div>
              </section>

              {/* Features */}
              <section>
                <h3 className="text-xl font-semibold text-emerald-300 mb-3 flex items-center gap-2">
                  <span className="w-8 h-8 rounded-full bg-emerald-500/20 flex items-center justify-center text-sm">3</span>
                  Features Explained
                </h3>
                <div className="grid gap-4">
                  {/* Narratives */}
                  <div className="bg-slate-900/50 rounded-lg p-4 border border-slate-700">
                    <h4 className="font-semibold text-white mb-2">Narratives Tab</h4>
                    <p className="text-slate-400 text-sm mb-2">
                      Extracts key messages from your source documents using AI, with each narrative including:
                    </p>
                    <ul className="text-slate-300 text-sm space-y-1 ml-4">
                      <li>• <strong>Source Quote</strong> - Exact text from the document</li>
                      <li>• <strong>Verification Status</strong> - Whether quote was found in source</li>
                      <li>• <strong>Confidence Score</strong> - Reliability percentage</li>
                      <li>• <strong>Themes</strong> - Key topics covered by the narrative</li>
                    </ul>
                  </div>
                  
                  {/* Traces */}
                  <div className="bg-slate-900/50 rounded-lg p-4 border border-slate-700">
                    <h4 className="font-semibold text-white mb-2">Traces Tab</h4>
                    <p className="text-slate-400 text-sm mb-2">
                      Shows where each narrative appears in target documents:
                    </p>
                    <ul className="text-slate-300 text-sm space-y-1 ml-4">
                      <li>• <strong className="text-emerald-300">Exact</strong> - Nearly identical wording found</li>
                      <li>• <strong className="text-blue-300">Paraphrase</strong> - Same meaning, different words</li>
                      <li>• <strong className="text-amber-300">Theme Reference</strong> - Related topic mentioned</li>
                      <li>• <strong className="text-slate-400">Indirect</strong> - Tangential connection</li>
                    </ul>
                  </div>
                  
                  {/* Actors */}
                  <div className="bg-slate-900/50 rounded-lg p-4 border border-slate-700">
                    <h4 className="font-semibold text-white mb-2">Actors Tab</h4>
                    <p className="text-slate-400 text-sm mb-2">
                      Maps organizations, government bodies, and key figures mentioned in documents:
                    </p>
                    <ul className="text-slate-300 text-sm space-y-1 ml-4">
                      <li>• Automatically resolves aliases (WHO = World Health Organization)</li>
                      <li>• Filters out generic terms (only specific, named entities)</li>
                      <li>• Shows roles, positions, and document mentions</li>
                    </ul>
                  </div>
                  
                  {/* Patterns */}
                  <div className="bg-slate-900/50 rounded-lg p-4 border border-slate-700">
                    <h4 className="font-semibold text-white mb-2">Patterns Tab</h4>
                    <p className="text-slate-400 text-sm">
                      Detects recurring themes and how messaging evolves across documents:
                      <strong className="text-emerald-300"> Consistent</strong> (widespread), 
                      <strong className="text-blue-300"> Emerging</strong> (new/growing), 
                      <strong className="text-red-300"> Declining</strong> (fading), 
                      <strong className="text-amber-300"> Contested</strong> (different framing).
                    </p>
                  </div>
                  
                  {/* Gaps */}
                  <div className="bg-slate-900/50 rounded-lg p-4 border border-slate-700">
                    <h4 className="font-semibold text-white mb-2">Gaps Tab</h4>
                    <p className="text-slate-400 text-sm mb-2">
                      Identifies missing evidence relative to your evaluation questions:
                    </p>
                    <ul className="text-slate-300 text-sm space-y-1 ml-4">
                      <li>• <strong>Grounded Analysis</strong> - Only reports gaps after searching existing evidence</li>
                      <li>• Shows search methodology used to verify gap exists</li>
                      <li>• Categorized by importance: Critical, Important, Nice-to-have</li>
                    </ul>
                  </div>
                </div>
              </section>

              {/* Tips */}
              <section>
                <h3 className="text-xl font-semibold text-emerald-300 mb-3 flex items-center gap-2">
                  <span className="w-8 h-8 rounded-full bg-emerald-500/20 flex items-center justify-center text-sm">4</span>
                  Tips for Best Results
                </h3>
                <div className="bg-slate-900/50 rounded-lg p-4 border border-slate-700">
                  <ul className="space-y-3 text-slate-300">
                    <li className="flex gap-2">
                      <span className="text-emerald-400">✓</span>
                      <span><strong className="text-white">Use clear source documents</strong> - Well-structured briefs with clear key messages work best</span>
                    </li>
                    <li className="flex gap-2">
                      <span className="text-emerald-400">✓</span>
                      <span><strong className="text-white">Add evaluation questions</strong> - They help focus the analysis and improve gap detection</span>
                    </li>
                    <li className="flex gap-2">
                      <span className="text-emerald-400">✓</span>
                      <span><strong className="text-white">Review unverified items</strong> - Low-confidence narratives may need manual verification</span>
                    </li>
                    <li className="flex gap-2">
                      <span className="text-emerald-400">✓</span>
                      <span><strong className="text-white">Use PDF files when possible</strong> - Better text extraction than scanned images</span>
                    </li>
                    <li className="flex gap-2">
                      <span className="text-emerald-400">✓</span>
                      <span><strong className="text-white">Create focused collections</strong> - Group documents by forum (G20, COP) or country for clearer analysis</span>
                    </li>
                  </ul>
                </div>
              </section>

              {/* Document Types */}
              <section>
                <h3 className="text-xl font-semibold text-emerald-300 mb-3 flex items-center gap-2">
                  <span className="w-8 h-8 rounded-full bg-emerald-500/20 flex items-center justify-center text-sm">5</span>
                  Supported Document Types
                </h3>
                <div className="flex gap-4 flex-wrap">
                  <div className="bg-slate-900/50 rounded-lg px-4 py-3 border border-slate-700 flex items-center gap-2">
                    <svg className="w-5 h-5 text-red-400" fill="currentColor" viewBox="0 0 20 20">
                      <path fillRule="evenodd" d="M4 4a2 2 0 012-2h4.586A2 2 0 0112 2.586L15.414 6A2 2 0 0116 7.414V16a2 2 0 01-2 2H6a2 2 0 01-2-2V4z" clipRule="evenodd" />
                    </svg>
                    <span className="text-slate-300">PDF</span>
                  </div>
                  <div className="bg-slate-900/50 rounded-lg px-4 py-3 border border-slate-700 flex items-center gap-2">
                    <svg className="w-5 h-5 text-blue-400" fill="currentColor" viewBox="0 0 20 20">
                      <path fillRule="evenodd" d="M4 4a2 2 0 012-2h4.586A2 2 0 0112 2.586L15.414 6A2 2 0 0116 7.414V16a2 2 0 01-2 2H6a2 2 0 01-2-2V4z" clipRule="evenodd" />
                    </svg>
                    <span className="text-slate-300">DOCX</span>
                  </div>
                  <div className="bg-slate-900/50 rounded-lg px-4 py-3 border border-slate-700 flex items-center gap-2">
                    <svg className="w-5 h-5 text-slate-400" fill="currentColor" viewBox="0 0 20 20">
                      <path fillRule="evenodd" d="M4 4a2 2 0 012-2h4.586A2 2 0 0112 2.586L15.414 6A2 2 0 0116 7.414V16a2 2 0 01-2 2H6a2 2 0 01-2-2V4z" clipRule="evenodd" />
                    </svg>
                    <span className="text-slate-300">TXT</span>
                  </div>
                </div>
              </section>

              {/* FAQ */}
              <section>
                <h3 className="text-xl font-semibold text-emerald-300 mb-3 flex items-center gap-2">
                  <span className="w-8 h-8 rounded-full bg-emerald-500/20 flex items-center justify-center text-sm">?</span>
                  Frequently Asked Questions
                </h3>
                <div className="space-y-3">
                  <details className="bg-slate-900/50 rounded-lg border border-slate-700 group">
                    <summary className="p-4 cursor-pointer text-white font-medium hover:text-emerald-300 transition">
                      What does "Unverified" mean?
                    </summary>
                    <div className="px-4 pb-4 text-slate-400 text-sm">
                      An unverified narrative means the AI extracted a claim but couldn't find the exact source quote in the original document. 
                      This can happen due to OCR errors, paraphrasing, or if the quote was modified during extraction. 
                      You should manually verify these before citing them.
                    </div>
                  </details>
                  <details className="bg-slate-900/50 rounded-lg border border-slate-700">
                    <summary className="p-4 cursor-pointer text-white font-medium hover:text-emerald-300 transition">
                      Why are some actors missing?
                    </summary>
                    <div className="px-4 pb-4 text-slate-400 text-sm">
                      The system filters out generic terms like "governments", "civil society", or "developing countries" 
                      to focus on specific, named organizations. Only entities with proper names are extracted.
                    </div>
                  </details>
                  <details className="bg-slate-900/50 rounded-lg border border-slate-700">
                    <summary className="p-4 cursor-pointer text-white font-medium hover:text-emerald-300 transition">
                      How accurate are the gap analysis results?
                    </summary>
                    <div className="px-4 pb-4 text-slate-400 text-sm">
                      Gaps are only reported after the system searches your existing evidence. If a gap shows "Verified through search", 
                      it means the system confirmed no matching evidence exists in your documents. Gaps with partial evidence found 
                      indicate limited coverage that may need strengthening.
                    </div>
                  </details>
                  <details className="bg-slate-900/50 rounded-lg border border-slate-700">
                    <summary className="p-4 cursor-pointer text-white font-medium hover:text-emerald-300 transition">
                      Can I delete and re-analyze documents?
                    </summary>
                    <div className="px-4 pb-4 text-slate-400 text-sm">
                      Yes! You can delete individual documents using the × button. This also removes them from the search index. 
                      After making changes, run the analysis again to update results.
                    </div>
                  </details>
                </div>
              </section>
            </div>
          )}
        </div>

        {/* New Collection Modal */}
        {showNewCollection && (
          <div className="fixed inset-0 bg-black/70 flex items-center justify-center z-50 p-4">
            <div className="bg-slate-800 rounded-2xl shadow-2xl max-w-md w-full p-6 border border-slate-700">
              <h2 className="text-xl font-bold text-white mb-4">Create Collection</h2>
              <form onSubmit={createCollection} className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-slate-300 mb-1">Collection Name</label>
                  <input
                    type="text"
                    value={newCollectionName}
                    onChange={(e) => setNewCollectionName(e.target.value)}
                    placeholder="e.g., G20 Documents"
                    className="w-full px-4 py-2 bg-slate-900 border border-slate-600 rounded-lg text-white placeholder-slate-500 focus:ring-2 focus:ring-emerald-500"
                    autoFocus
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-slate-300 mb-1">Collection Type</label>
                  <select
                    value={newCollectionType}
                    onChange={(e) => setNewCollectionType(e.target.value)}
                    className="w-full px-4 py-2 bg-slate-900 border border-slate-600 rounded-lg text-white focus:ring-2 focus:ring-emerald-500"
                  >
                    <option value="source">Source (Key Messages)</option>
                    <option value="fora">Multilateral Fora</option>
                    <option value="country">Country Documents</option>
                    <option value="general">General</option>
                  </select>
                </div>
                <div className="flex gap-3 pt-2">
                  <button
                    type="button"
                    onClick={() => setShowNewCollection(false)}
                    className="flex-1 px-4 py-2 border border-slate-600 text-slate-300 rounded-lg hover:bg-slate-700 transition"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={creatingCollection || !newCollectionName.trim()}
                    className="flex-1 px-4 py-2 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg transition disabled:opacity-50"
                  >
                    {creatingCollection ? 'Creating...' : 'Create'}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-900 via-emerald-900/20 to-slate-900 p-4">
      <div className="max-w-7xl mx-auto">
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

        {view === 'list' && renderProjectList()}
        {view === 'project' && renderProjectDetail()}

        {/* User Guide Modal */}
        {showGuide && (
          <div className="fixed inset-0 bg-black/80 flex items-center justify-center z-50 p-4">
            <div className="bg-slate-800 rounded-2xl shadow-2xl max-w-4xl w-full max-h-[90vh] overflow-hidden border border-slate-700 flex flex-col">
              {/* Header */}
              <div className="flex items-center justify-between p-6 border-b border-slate-700 flex-shrink-0">
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 rounded-lg bg-emerald-500/20 flex items-center justify-center">
                    <svg className="w-5 h-5 text-emerald-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 6.253v13m0-13C10.832 5.477 9.246 5 7.5 5S4.168 5.477 3 6.253v13C4.168 18.477 5.754 18 7.5 18s3.332.477 4.5 1.253m0-13C13.168 5.477 14.754 5 16.5 5c1.747 0 3.332.477 4.5 1.253v13C19.832 18.477 18.247 18 16.5 18c-1.746 0-3.332.477-4.5 1.253" />
                    </svg>
                  </div>
                  <h2 className="text-xl font-bold text-white">Evidence Tracing User Guide</h2>
                </div>
                <button
                  onClick={() => setShowGuide(false)}
                  className="p-2 hover:bg-slate-700 rounded-lg transition"
                >
                  <svg className="w-5 h-5 text-slate-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                  </svg>
                </button>
              </div>
              
              {/* Content */}
              <div className="p-6 overflow-y-auto flex-1">
                <div className="space-y-8">
                  {/* Overview */}
                  <section>
                    <p className="text-slate-300 leading-relaxed">
                      Evidence Tracing helps you track how key messages and evidence narratives appear across multiple documents 
                      and multilateral fora. This tool extracts narratives with verified citations, maps actors, detects patterns, 
                      and identifies gaps in your evidence base.
                    </p>
                  </section>

                  {/* Quick Start */}
                  <section>
                    <h3 className="text-lg font-semibold text-emerald-300 mb-3 flex items-center gap-2">
                      <span className="w-7 h-7 rounded-full bg-emerald-500/20 flex items-center justify-center text-sm">1</span>
                      Quick Start Workflow
                    </h3>
                    <div className="bg-slate-900/50 rounded-lg p-4 border border-slate-700">
                      <ol className="space-y-3 text-slate-300 text-sm">
                        <li className="flex gap-3">
                          <span className="text-emerald-400 font-mono font-bold">1.</span>
                          <span><strong className="text-white">Create Project</strong> - Click "New Project" and add evaluation questions</span>
                        </li>
                        <li className="flex gap-3">
                          <span className="text-emerald-400 font-mono font-bold">2.</span>
                          <span><strong className="text-white">Upload Source Docs</strong> - Add key messages to Source Collection</span>
                        </li>
                        <li className="flex gap-3">
                          <span className="text-emerald-400 font-mono font-bold">3.</span>
                          <span><strong className="text-white">Index</strong> - Process documents for search</span>
                        </li>
                        <li className="flex gap-3">
                          <span className="text-emerald-400 font-mono font-bold">4.</span>
                          <span><strong className="text-white">Extract Narratives</strong> - AI extracts verified key messages</span>
                        </li>
                        <li className="flex gap-3">
                          <span className="text-emerald-400 font-mono font-bold">5.</span>
                          <span><strong className="text-white">Add Targets</strong> - Upload fora docs (G20, COP, etc.)</span>
                        </li>
                        <li className="flex gap-3">
                          <span className="text-emerald-400 font-mono font-bold">6.</span>
                          <span><strong className="text-white">Trace</strong> - Find where narratives appear in targets</span>
                        </li>
                      </ol>
                    </div>
                  </section>

                  {/* Verification */}
                  <section>
                    <h3 className="text-lg font-semibold text-emerald-300 mb-3 flex items-center gap-2">
                      <span className="w-7 h-7 rounded-full bg-emerald-500/20 flex items-center justify-center text-sm">2</span>
                      Understanding Verification
                    </h3>
                    <div className="grid gap-3 md:grid-cols-2">
                      <div className="bg-slate-900/50 rounded-lg p-3 border border-emerald-500/30">
                        <div className="flex items-center gap-2 mb-2">
                          <span className="text-xs px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 flex items-center gap-1">
                            <svg className="w-3 h-3" fill="currentColor" viewBox="0 0 20 20">
                              <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clipRule="evenodd" />
                            </svg>
                            Verified
                          </span>
                        </div>
                        <p className="text-slate-300 text-sm">Quote found in source document. Safe to cite.</p>
                      </div>
                      <div className="bg-slate-900/50 rounded-lg p-3 border border-amber-500/30">
                        <div className="flex items-center gap-2 mb-2">
                          <span className="text-xs px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 flex items-center gap-1">
                            <svg className="w-3 h-3" fill="currentColor" viewBox="0 0 20 20">
                              <path fillRule="evenodd" d="M8.257 3.099c.765-1.36 2.722-1.36 3.486 0l5.58 9.92c.75 1.334-.213 2.98-1.742 2.98H4.42c-1.53 0-2.493-1.646-1.743-2.98l5.58-9.92zM11 13a1 1 0 11-2 0 1 1 0 012 0zm-1-8a1 1 0 00-1 1v3a1 1 0 002 0V6a1 1 0 00-1-1z" clipRule="evenodd" />
                            </svg>
                            Unverified
                          </span>
                        </div>
                        <p className="text-slate-300 text-sm">Quote not found. Review manually before citing.</p>
                      </div>
                    </div>
                    <div className="mt-3 space-y-1">
                      <div className="flex items-center gap-3 text-sm">
                        <span className="text-xs px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 w-24 text-center">80-100%</span>
                        <span className="text-slate-400">High confidence - Safe to use</span>
                      </div>
                      <div className="flex items-center gap-3 text-sm">
                        <span className="text-xs px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 w-24 text-center">50-79%</span>
                        <span className="text-slate-400">Medium - Review recommended</span>
                      </div>
                      <div className="flex items-center gap-3 text-sm">
                        <span className="text-xs px-2 py-0.5 rounded bg-red-500/20 text-red-300 w-24 text-center">0-49%</span>
                        <span className="text-slate-400">Low - Manual verification required</span>
                      </div>
                    </div>
                  </section>

                  {/* Features */}
                  <section>
                    <h3 className="text-lg font-semibold text-emerald-300 mb-3 flex items-center gap-2">
                      <span className="w-7 h-7 rounded-full bg-emerald-500/20 flex items-center justify-center text-sm">3</span>
                      Tab Features
                    </h3>
                    <div className="grid gap-2 text-sm">
                      <div className="bg-slate-900/50 rounded-lg p-3 border border-slate-700">
                        <span className="font-semibold text-white">Narratives</span>
                        <span className="text-slate-400"> - Key messages with verified citations</span>
                      </div>
                      <div className="bg-slate-900/50 rounded-lg p-3 border border-slate-700">
                        <span className="font-semibold text-white">Traces</span>
                        <span className="text-slate-400"> - Where narratives appear in target docs (exact, paraphrase, theme)</span>
                      </div>
                      <div className="bg-slate-900/50 rounded-lg p-3 border border-slate-700">
                        <span className="font-semibold text-white">Actors</span>
                        <span className="text-slate-400"> - Named organizations and entities (auto-deduplicated)</span>
                      </div>
                      <div className="bg-slate-900/50 rounded-lg p-3 border border-slate-700">
                        <span className="font-semibold text-white">Patterns</span>
                        <span className="text-slate-400"> - Recurring themes across documents</span>
                      </div>
                      <div className="bg-slate-900/50 rounded-lg p-3 border border-slate-700">
                        <span className="font-semibold text-white">Gaps</span>
                        <span className="text-slate-400"> - Verified missing evidence based on search</span>
                      </div>
                    </div>
                  </section>

                  {/* Tips */}
                  <section>
                    <h3 className="text-lg font-semibold text-emerald-300 mb-3 flex items-center gap-2">
                      <span className="w-7 h-7 rounded-full bg-emerald-500/20 flex items-center justify-center text-sm">4</span>
                      Tips
                    </h3>
                    <ul className="space-y-2 text-slate-300 text-sm">
                      <li className="flex gap-2">
                        <span className="text-emerald-400">✓</span>
                        <span>Use well-structured source documents with clear key messages</span>
                      </li>
                      <li className="flex gap-2">
                        <span className="text-emerald-400">✓</span>
                        <span>Add evaluation questions to improve gap detection</span>
                      </li>
                      <li className="flex gap-2">
                        <span className="text-emerald-400">✓</span>
                        <span>Review unverified items before citing</span>
                      </li>
                      <li className="flex gap-2">
                        <span className="text-emerald-400">✓</span>
                        <span>Use PDF files for better text extraction</span>
                      </li>
                    </ul>
                  </section>
                </div>
              </div>
              
              {/* Footer */}
              <div className="p-4 border-t border-slate-700 flex justify-between items-center flex-shrink-0">
                <span className="text-slate-500 text-sm">Supported formats: PDF, DOCX, TXT</span>
                <button
                  onClick={() => setShowGuide(false)}
                  className="px-4 py-2 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg transition"
                >
                  Got it!
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default EvidenceTracing;

