import { useState, useEffect } from 'react';
import { listFolders, queryMissingInfoStreaming } from '../services/api';

function ProposalNavigator() {
  const [currentPath, setCurrentPath] = useState('');
  const [folders, setFolders] = useState([]);
  const [files, setFiles] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  
  // Query state
  const [query, setQuery] = useState('');
  const [querying, setQuerying] = useState(false);
  const [queryResults, setQueryResults] = useState(null);
  const [queryError, setQueryError] = useState(null);
  const [usePineconeSearch, setUsePineconeSearch] = useState(false);
  const [searchProgress, setSearchProgress] = useState({ processed: 0, total: 0, percentage: 0 });

  // Load folders on mount and when path changes
  useEffect(() => {
    loadFolders();
  }, [currentPath]);

  const loadFolders = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await listFolders(currentPath);
      if (data.success) {
        setFolders(data.folders || []);
        setFiles(data.files || []);
        // Log debug info in console
        if (data.bucket) {
          console.log(`📁 Loaded from bucket: ${data.bucket}, region: ${data.region || 'unknown'}`);
        }
      } else {
        const errorMsg = data.error || 'Failed to load folders';
        const details = [];
        if (data.bucket) details.push(`Bucket: ${data.bucket}`);
        if (data.region) details.push(`Region: ${data.region}`);
        if (data.error_code) details.push(`Error Code: ${data.error_code}`);
        const fullError = details.length > 0 
          ? `${errorMsg}\n\n${details.join('\n')}`
          : errorMsg;
        setError(fullError);
        console.error('Folder loading error:', data);
      }
    } catch (err) {
      const errorMsg = err.message || 'Failed to load folders';
      setError(`${errorMsg}\n\nPlease check:\n- AWS credentials are configured\n- Bucket name is correct\n- Region is eu-north-1`);
      console.error('Folder loading exception:', err);
    } finally {
      setLoading(false);
    }
  };

  const navigateToFolder = (folderPath) => {
    setCurrentPath(folderPath);
    setQueryResults(null);
    setQueryError(null);
  };

  const navigateUp = () => {
    if (currentPath) {
      const parts = currentPath.split('/');
      parts.pop();
      setCurrentPath(parts.join('/'));
      setQueryResults(null);
      setQueryError(null);
    }
  };

  const navigateToRoot = () => {
    setCurrentPath('');
    setQueryResults(null);
    setQueryError(null);
  };

  const handleQuery = async () => {
    if (!query.trim()) {
      setQueryError('Please enter a query');
      return;
    }

    setQuerying(true);
    setQueryError(null);
    setQueryResults(null);
    setSearchProgress({ processed: 0, total: 0, percentage: 0 });

    try {
      // Always use Direct Search with streaming (Embedding-Based)
      await queryMissingInfoStreaming(currentPath, query, (data) => {
        if (data.type === 'progress') {
          setSearchProgress({
            processed: data.processed,
            total: data.total,
            percentage: data.percentage
          });
        } else if (data.type === 'complete') {
          if (data.success) {
            setQueryResults(data);
          } else {
            setQueryError(data.error || 'Query failed');
          }
          setQuerying(false);
        }
      });
    } catch (err) {
      setQueryError(err.message || 'Query failed');
      setQuerying(false);
    }
  };

  const formatFileSize = (bytes) => {
    if (bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return Math.round(bytes / Math.pow(k, i) * 100) / 100 + ' ' + sizes[i];
  };

  const formatDate = (dateString) => {
    if (!dateString) return 'N/A';
    try {
      return new Date(dateString).toLocaleDateString();
    } catch {
      return dateString;
    }
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-white to-[#00A17D]/5 p-6">
      <div className="max-w-7xl mx-auto">
        {/* Header */}
        <div className="bg-white rounded-lg shadow-lg p-6 mb-6">
          <h1 className="text-3xl font-bold text-[#00A17D] mb-2">
            📁 Folder Search
          </h1>
          <p className="text-gray-600">
            Navigate through nested folders in i4di-proposals and find documents missing specific information
          </p>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* Left Panel: Folder Navigation */}
          <div className="bg-white rounded-lg shadow-lg p-6">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-xl font-semibold text-[#00A17D]">Folder Navigation</h2>
              {currentPath && (
                <button
                  onClick={navigateToRoot}
                  className="text-sm text-[#00A17D] hover:text-[#00A17D]/80 underline"
                >
                  Back to Root
                </button>
              )}
            </div>

            {/* Breadcrumb */}
            <div className="mb-4 flex items-center space-x-2 text-sm text-gray-600">
              <button
                onClick={navigateToRoot}
                className="hover:text-[#00A17D]"
              >
                i4di-proposals
              </button>
              {currentPath && currentPath.split('/').map((part, index, arr) => {
                const path = arr.slice(0, index + 1).join('/');
                return (
                  <span key={index}>
                    <span className="mx-1">/</span>
                    <button
                      onClick={() => navigateToFolder(path)}
                      className="hover:text-[#00A17D]"
                    >
                      {part}
                    </button>
                  </span>
                );
              })}
            </div>

            {/* Up button */}
            {currentPath && (
              <button
                onClick={navigateUp}
                className="mb-4 px-4 py-2 bg-gray-100 hover:bg-gray-200 rounded-lg text-sm text-gray-700"
              >
                ↑ Up
              </button>
            )}

            {/* Loading */}
            {loading && (
              <div className="text-center py-8 text-gray-500">
                Loading folders...
              </div>
            )}

            {/* Error */}
            {error && (
              <div className="bg-red-50 border border-red-200 rounded-lg p-4 mb-4">
                <p className="text-red-800 font-semibold mb-2">Error Loading Folders</p>
                <pre className="text-red-700 text-sm whitespace-pre-wrap font-mono">{error}</pre>
                <p className="text-red-600 text-sm mt-2">
                  💡 Tip: Check backend logs for detailed error information
                </p>
              </div>
            )}

            {/* Folders */}
            {!loading && !error && (
              <>
                {folders.length > 0 && (
                  <div className="mb-6">
                    <h3 className="text-sm font-semibold text-gray-700 mb-2">Folders</h3>
                    <div className="space-y-2">
                      {folders.map((folder, index) => (
                        <button
                          key={index}
                          onClick={() => navigateToFolder(folder.path)}
                          className="w-full text-left px-4 py-3 bg-[#00A17D]/10 hover:bg-[#00A17D]/20 rounded-lg flex items-center space-x-3 transition-colors"
                        >
                          <span className="text-2xl">📁</span>
                          <span className="flex-1 font-medium text-gray-800">{folder.name}</span>
                          <span className="text-gray-500">→</span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {/* Files */}
                {files.length > 0 && (
                  <div>
                    <h3 className="text-sm font-semibold text-gray-700 mb-2">Files ({files.length})</h3>
                    <div className="space-y-2 max-h-96 overflow-y-auto">
                      {files.map((file, index) => (
                        <div
                          key={index}
                          className="px-4 py-2 bg-gray-50 rounded-lg flex items-center space-x-3"
                        >
                          <span className="text-xl">📄</span>
                          <div className="flex-1 min-w-0">
                            <p className="text-sm font-medium text-gray-800 truncate">{file.name}</p>
                            <p className="text-xs text-gray-500">
                              {formatFileSize(file.size)} • {formatDate(file.last_modified)}
                            </p>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {folders.length === 0 && files.length === 0 && (
                  <div className="text-center py-8 text-gray-500">
                    This folder is empty
                  </div>
                )}
              </>
            )}
          </div>

          {/* Right Panel: Query Interface */}
          <div className="bg-white rounded-lg shadow-lg p-6">
            <h2 className="text-xl font-semibold text-[#00A17D] mb-4">
              Find Documents Missing Information
            </h2>

            <div className="mb-4">
              <label className="block text-sm font-medium text-gray-700 mb-2">
                Current Folder Path
              </label>
              <div className="px-4 py-2 bg-gray-50 rounded-lg text-sm text-gray-600 font-mono">
                {currentPath || 'i4di-proposals (root)'}
              </div>
            </div>

            <div className="mb-4">
              <label className="block text-sm font-medium text-gray-700 mb-2">
                Information to Search For
              </label>
              <textarea
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="e.g., budget information, project timeline, risk assessment"
                rows={6}
                className="w-full px-4 py-3 border border-gray-300 rounded-lg focus:ring-2 focus:ring-[#00A17D] focus:border-transparent resize-y min-h-[120px]"
              />
              <p className="mt-1 text-xs text-gray-500">
                This will find documents in the current folder that do NOT contain this information
              </p>
            </div>

            {/* Progress Bar */}
            {querying && searchProgress.total > 0 && (
              <div className="mb-4">
                <div className="flex items-center justify-between mb-2">
                  <span className="text-sm font-medium text-gray-700">
                    Processing files...
                  </span>
                  <span className="text-sm text-gray-500">
                    {searchProgress.processed} / {searchProgress.total} ({searchProgress.percentage}%)
                  </span>
                </div>
                <div className="w-full bg-gray-200 rounded-full h-2.5">
                  <div
                    className="bg-[#00A17D] h-2.5 rounded-full transition-all duration-300"
                    style={{ width: `${searchProgress.percentage}%` }}
                  ></div>
                </div>
              </div>
            )}

            <button
              onClick={handleQuery}
              disabled={querying || !query.trim()}
              className="w-full px-4 py-2 bg-[#00A17D] text-white rounded-lg hover:bg-[#00A17D]/90 disabled:bg-gray-300 disabled:cursor-not-allowed transition-colors"
            >
              {querying ? 'Searching...' : 'Find Missing Documents'}
            </button>

            {/* Query Error */}
            {queryError && (
              <div className="mt-4 bg-red-50 border border-red-200 rounded-lg p-4">
                <p className="text-red-800">{queryError}</p>
              </div>
            )}

            {/* Query Results */}
            {queryResults && (
              <div className="mt-6">
                <div className="mb-4 p-4 bg-blue-50 border border-blue-200 rounded-lg">
                  <p className="text-sm text-blue-800">
                    <strong>Query:</strong> "{queryResults.query}"
                  </p>
                  <p className="text-sm text-blue-700 mt-1">
                    Found <strong>{queryResults.total_documents_without_info || queryResults.documents_without_info?.length || 0}</strong> documents without this information
                    {queryResults.has_more && (
                      <span className="text-blue-600"> (showing {queryResults.showing_count || queryResults.documents_without_info?.length || 0})</span>
                    )}
                    {' '}out of <strong>{queryResults.total_documents_in_folder || 0}</strong> total documents in folder
                  </p>
                  {queryResults.total_documents_with_info > 0 && (
                    <p className="text-sm text-blue-600 mt-1">
                      <strong>{queryResults.total_documents_with_info}</strong> documents contain this information
                    </p>
                  )}
                </div>

                {queryResults.documents_without_info && queryResults.documents_without_info.length > 0 ? (
                  <div>
                    <h3 className="text-sm font-semibold text-gray-700 mb-2">
                      Documents Missing Information ({queryResults.showing_count || queryResults.documents_without_info.length}
                      {queryResults.has_more && ` of ${queryResults.total_documents_without_info}`})
                    </h3>
                    {queryResults.has_more && (
                      <p className="text-xs text-yellow-600 mb-2">
                        ⚠️ Showing first {queryResults.showing_count} results. Total: {queryResults.total_documents_without_info} documents missing this information.
                      </p>
                    )}
                    <div className="space-y-2 max-h-[600px] overflow-y-auto">
                      {queryResults.documents_without_info.map((doc, index) => (
                        <div
                          key={index}
                          className="px-4 py-3 bg-yellow-50 border border-yellow-200 rounded-lg"
                        >
                          <div className="flex items-start space-x-3">
                            <span className="text-xl">⚠️</span>
                            <div className="flex-1 min-w-0">
                              <p className="text-sm font-medium text-gray-800 truncate">{doc.name}</p>
                              <p className="text-xs text-gray-500 mt-1 font-mono truncate">{doc.s3_key}</p>
                              {doc.size > 0 && (
                                <p className="text-xs text-gray-500 mt-1">
                                  {formatFileSize(doc.size)} • {formatDate(doc.last_modified)}
                                </p>
                              )}
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : (
                  <div className="text-center py-8 text-gray-500">
                    <p>All documents in this folder contain the searched information.</p>
                    <p className="text-sm mt-2">Or no documents found in the folder.</p>
                  </div>
                )}

                {queryResults.documents_with_info && queryResults.documents_with_info.length > 0 && (
                  <div className="mt-6">
                    <h3 className="text-sm font-semibold text-gray-700 mb-2">
                      Documents WITH Information ({queryResults.total_documents_with_info || queryResults.documents_with_info.length})
                    </h3>
                    <p className="text-xs text-gray-500 mb-2">These documents contain the searched information</p>
                    <div className="space-y-2 max-h-[400px] overflow-y-auto">
                      {queryResults.documents_with_info.map((doc, index) => (
                        <div
                          key={index}
                          className="px-4 py-3 bg-green-50 border border-green-200 rounded-lg"
                        >
                          <div className="flex items-start space-x-3">
                            <span className="text-xl">✅</span>
                            <div className="flex-1 min-w-0">
                              <p className="text-sm font-medium text-gray-800 truncate">{doc.name || doc.s3_key?.split('/').pop()}</p>
                              {doc.s3_key && (
                                <p className="text-xs text-gray-500 mt-1 font-mono truncate">{doc.s3_key}</p>
                              )}
                              {doc.size > 0 && (
                                <p className="text-xs text-gray-500 mt-1">
                                  {formatFileSize(doc.size)} • {formatDate(doc.last_modified)}
                                </p>
                              )}
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

export default ProposalNavigator;





















