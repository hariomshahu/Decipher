import { useState, useEffect, useRef } from 'react';

const API_BASE_URL = import.meta.env.VITE_API_URL || '';

function Decfinder() {
  const [documents, setDocuments] = useState([]);
  const [loading, setLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [pagination, setPagination] = useState({
    page: 1,
    per_page: 20,
    total: 0,
    total_pages: 0
  });
  const [searchMode, setSearchMode] = useState(false);
  const [extractedFilters, setExtractedFilters] = useState({});
  
  // Cache for prefetched pages
  const pageCache = useRef(new Map());
  const prefetchAbortControllers = useRef(new Map());

  useEffect(() => {
    loadDocuments(1);
  }, []);

  // Generate cache key based on current state
  const getCacheKey = (page, useSearch) => {
    const queryStr = useSearch ? searchQuery : '';
    return `${useSearch ? 'search' : 'list'}_${page}_${queryStr}`;
  };

  // Prefetch next 2-3 pages in background
  const prefetchPages = (currentPage, totalPages, useSearch) => {
    // Cancel any existing prefetch requests
    prefetchAbortControllers.current.forEach(controller => controller.abort());
    prefetchAbortControllers.current.clear();

    // Prefetch next 2-3 pages
    const pagesToPrefetch = [];
    for (let i = 1; i <= 3; i++) {
      const nextPage = currentPage + i;
      if (nextPage <= totalPages) {
        pagesToPrefetch.push(nextPage);
      }
    }

    pagesToPrefetch.forEach(pageNum => {
      const cacheKey = getCacheKey(pageNum, useSearch);
      
      // Skip if already cached
      if (pageCache.current.has(cacheKey)) {
        return;
      }

      // Create abort controller for this prefetch
      const abortController = new AbortController();
      prefetchAbortControllers.current.set(pageNum, abortController);

      // Prefetch in background
      (async () => {
        try {
          let response;
          if (useSearch && searchQuery.trim()) {
            response = await fetch(`${API_BASE_URL}/api/decfinder/search`, {
              method: 'POST',
              headers: {
                'Content-Type': 'application/json',
              },
              body: JSON.stringify({
                query: searchQuery,
                filters: {},
                page: pageNum,
                per_page: pagination.per_page
              }),
              signal: abortController.signal
            });
          } else {
            const params = new URLSearchParams({
              page: pageNum.toString(),
              per_page: pagination.per_page.toString()
            });
            response = await fetch(`${API_BASE_URL}/api/decfinder/list?${params}`, {
              signal: abortController.signal
            });
          }

          const data = await response.json();
          if (data.success) {
            // Store in cache
            pageCache.current.set(cacheKey, {
              documents: data.documents,
              pagination: data.pagination,
              extractedFilters: data.extracted_filters || {}
            });
          }
        } catch (error) {
          // Ignore abort errors and other prefetch errors
          if (error.name !== 'AbortError') {
            console.log(`Prefetch error for page ${pageNum}:`, error);
          }
        } finally {
          prefetchAbortControllers.current.delete(pageNum);
        }
      })();
    });
  };

  const loadDocuments = async (page = 1, useSearch = false, skipCache = false) => {
    const cacheKey = getCacheKey(page, useSearch);
    
    // Check cache first (unless skipCache is true)
    if (!skipCache && pageCache.current.has(cacheKey)) {
      const cached = pageCache.current.get(cacheKey);
      setDocuments(cached.documents);
      setPagination(cached.pagination);
      if (cached.extractedFilters) {
        setExtractedFilters(cached.extractedFilters);
      }
      setLoading(false);
      
      // Prefetch next pages after using cache
      prefetchPages(page, cached.pagination.total_pages, useSearch);
      return;
    }

    setLoading(true);
    try {
      let response;
      if (useSearch && searchQuery.trim()) {
        // Search mode - AI-powered search
        response = await fetch(`${API_BASE_URL}/api/decfinder/search`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            query: searchQuery,
            filters: {},
            page: page,
            per_page: pagination.per_page
          })
        });
      } else {
        // List mode - no filters
        const params = new URLSearchParams({
          page: page.toString(),
          per_page: pagination.per_page.toString()
        });
        response = await fetch(`${API_BASE_URL}/api/decfinder/list?${params}`);
      }

      const data = await response.json();
      if (data.success) {
        // Store in cache
        pageCache.current.set(cacheKey, {
          documents: data.documents,
          pagination: data.pagination,
          extractedFilters: data.extracted_filters || {}
        });

        setDocuments(data.documents);
        setPagination(data.pagination);
        if (data.extracted_filters) {
          setExtractedFilters(data.extracted_filters);
        }

        // Prefetch next 2-3 pages in background
        prefetchPages(page, data.pagination.total_pages, useSearch);
      } else {
        console.error('Error:', data.error);
      }
    } catch (error) {
      console.error('Error loading documents:', error);
    } finally {
      setLoading(false);
    }
  };

  const handleSearch = (e) => {
    e.preventDefault();
    // Clear cache when search changes
    pageCache.current.clear();
    prefetchAbortControllers.current.forEach(controller => controller.abort());
    prefetchAbortControllers.current.clear();
    setSearchMode(true);
    loadDocuments(1, true, true);
  };

  const clearSearch = () => {
    // Clear cache
    pageCache.current.clear();
    prefetchAbortControllers.current.forEach(controller => controller.abort());
    prefetchAbortControllers.current.clear();
    setSearchQuery('');
    setSearchMode(false);
    setExtractedFilters({});
    loadDocuments(1, false, true);
  };

  const handlePageChange = (newPage) => {
    loadDocuments(newPage, searchMode);
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-white to-[#00A17D]/20 p-4 md:p-6">
      <div className="max-w-6xl mx-auto">
        {/* Header with Search */}
        <div className="bg-gradient-to-r from-white to-[#00A17D]/10 rounded-lg shadow-md p-4 md:p-6 mb-6">
          <div className="text-center mb-6">
            <h1 className="text-2xl md:text-3xl font-bold text-[#00A17D] mb-2 font-primary">Decfinder</h1>
            <p className="text-sm md:text-base text-[#3B3838] font-secondary">Discover and search USAID documents with AI-powered search</p>
          </div>
          
          {/* AI Search Bar */}
          <form onSubmit={handleSearch} className="max-w-2xl mx-auto">
            <div className="flex gap-2">
              <div className="flex-1 relative">
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search documents using natural language... (e.g., 'health projects in Kenya 2020')"
                  className="w-full px-4 py-3 pr-10 border border-[#00A17D]/30 rounded-xl focus:ring-2 focus:ring-[#00A17D] focus:border-[#00A17D] text-sm font-secondary shadow-sm"
                />
                {searchQuery && (
                  <button
                    type="button"
                    onClick={clearSearch}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"
                  >
                    <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
                    </svg>
                  </button>
                )}
              </div>
              <button
                type="submit"
                className="px-6 py-3 bg-gradient-to-r from-[#00A17D] to-[#00A17D]/90 text-white rounded-xl hover:from-[#00A17D]/90 hover:to-[#00A17D] transition-colors font-medium font-primary shadow-sm flex items-center gap-2"
              >
                <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
                </svg>
                <span className="hidden sm:inline">Search</span>
              </button>
            </div>
          </form>

        </div>

        {/* Results */}
        <div className="bg-white rounded-lg shadow-md p-4 md:p-6">
          <div className="flex flex-col md:flex-row md:justify-between md:items-center gap-2 mb-4">
            <h2 className="text-lg md:text-xl font-semibold text-[#00A17D] font-primary">
              {searchMode ? 'Search Results' : 'All Documents'}
            </h2>
            <p className="text-xs md:text-sm text-[#575A88] font-secondary">
              Showing {documents.length} of {pagination.total.toLocaleString()} documents
            </p>
          </div>

          {loading ? (
            <div className="text-center py-12">
              <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-[#00A17D] mx-auto"></div>
              <p className="mt-4 text-[#3B3838] font-secondary">Loading documents...</p>
            </div>
          ) : documents.length === 0 ? (
            <div className="text-center py-12">
              <svg className="w-16 h-16 text-gray-300 mx-auto mb-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
              </svg>
              <p className="text-[#3B3838] font-secondary">No documents found. Try a different search.</p>
            </div>
          ) : (
            <>
              <div className="space-y-4">
                {documents.map((doc, index) => (
                  <div key={doc.id || index} className="border border-[#00A17D]/20 rounded-lg p-4 hover:shadow-md transition-shadow bg-white">
                    <div className="flex flex-col md:flex-row md:justify-between md:items-start gap-3">
                      <div className="flex-1">
                        <h3 className="text-base md:text-lg font-semibold text-[#00A17D] mb-2 font-primary">{doc.title}</h3>
                        {doc.summary && (
                          <p className="text-xs md:text-sm text-[#3B3838] mb-3 font-secondary line-clamp-3 md:line-clamp-none">{doc.summary}</p>
                        )}
                        <div className="flex flex-wrap gap-1.5 md:gap-2 text-xs">
                          {doc.region && doc.region !== 'unknown' && (
                            <span className="px-2 py-1 bg-blue-100 text-blue-700 rounded">
                              {doc.region}
                            </span>
                          )}
                          {doc.countries && doc.countries.length > 0 && (() => {
                            const validCountries = doc.countries.filter(c => c && c !== 'unknown');
                            return validCountries.length > 0 ? (
                              <span className="px-2 py-1 bg-green-100 text-green-700 rounded">
                                {validCountries.slice(0, 2).join(', ')}{validCountries.length > 2 ? '...' : ''}
                              </span>
                            ) : null;
                          })()}
                          {doc.sectors && doc.sectors.length > 0 && (() => {
                            const validSectors = doc.sectors.filter(s => s && s !== 'unknown');
                            return validSectors.length > 0 ? (
                              <span className="px-2 py-1 bg-yellow-100 text-yellow-700 rounded">
                                {validSectors[0]}{validSectors.length > 1 ? '...' : ''}
                              </span>
                            ) : null;
                          })()}
                          {doc.fiscal_year && doc.fiscal_year.length > 0 && (() => {
                            const validFiscalYears = doc.fiscal_year.filter(fy => fy && fy !== 'unknown');
                            return validFiscalYears.length > 0 ? (
                              <span className="px-2 py-1 bg-purple-100 text-purple-700 rounded">
                                FY {validFiscalYears.join(', ')}
                              </span>
                            ) : null;
                          })()}
                          {doc.document_date && (
                            <span className="px-2 py-1 bg-gray-100 text-gray-700 rounded hidden md:inline">
                              {doc.document_date}
                            </span>
                          )}
                        </div>
                      </div>
                      {doc.url && (
                        <a
                          href={doc.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="w-full md:w-auto md:ml-4 px-4 py-2 bg-gradient-to-r from-[#00A17D] to-[#00A17D]/90 text-white rounded-lg hover:from-[#00A17D]/90 hover:to-[#00A17D] transition-colors whitespace-nowrap font-primary text-center text-sm"
                        >
                          View Document
                        </a>
                      )}
                    </div>
                  </div>
                ))}
              </div>

              {/* Pagination */}
              {pagination.total_pages > 1 && (() => {
                const currentPage = pagination.page;
                const totalPages = pagination.total_pages;
                const startItem = (currentPage - 1) * pagination.per_page + 1;
                const endItem = Math.min(currentPage * pagination.per_page, pagination.total);
                
                return (
                  <div className="mt-6 flex flex-col items-center gap-3 md:gap-4">
                    <div className="flex justify-center items-center gap-2">
                      <button
                        onClick={() => handlePageChange(pagination.page - 1)}
                        disabled={pagination.page === 1}
                        className="px-3 md:px-4 py-2 border border-[#00A17D]/30 rounded-lg disabled:opacity-50 disabled:cursor-not-allowed hover:bg-[#00A17D]/10 transition-colors font-secondary text-sm md:text-base"
                      >
                        <span className="hidden md:inline">Previous</span>
                        <span className="md:hidden">Prev</span>
                      </button>
                      
                      {/* Page number display */}
                      <div className="flex items-center gap-2 px-4">
                        {totalPages <= 7 ? (
                          <div className="flex gap-1">
                            {Array.from({ length: totalPages }, (_, i) => i + 1).map((pageNum) => (
                              <button
                                key={pageNum}
                                onClick={() => handlePageChange(pageNum)}
                                className={`px-3 py-1 rounded ${
                                  pageNum === currentPage
                                    ? 'bg-gradient-to-r from-[#00A17D] to-[#00A17D]/90 text-white'
                                    : 'border border-[#00A17D]/30 hover:bg-[#00A17D]/10'
                                } transition-colors`}
                              >
                                {pageNum}
                              </button>
                            ))}
                          </div>
                        ) : (
                          (() => {
                            const pages = [];
                            pages.push(1);
                            
                            let start = Math.max(2, currentPage - 2);
                            let end = Math.min(totalPages - 1, currentPage + 2);
                            
                            if (currentPage <= 3) {
                              end = Math.min(5, totalPages - 1);
                            }
                            
                            if (currentPage >= totalPages - 2) {
                              start = Math.max(2, totalPages - 4);
                            }
                            
                            if (start > 2) {
                              pages.push('...');
                            }
                            
                            for (let i = start; i <= end; i++) {
                              pages.push(i);
                            }
                            
                            if (end < totalPages - 1) {
                              pages.push('...');
                            }
                            
                            if (totalPages > 1) {
                              pages.push(totalPages);
                            }
                            
                            return (
                              <div className="flex gap-1 items-center">
                                {pages.map((pageNum, idx) => {
                                  if (pageNum === '...') {
                                    return (
                                      <span key={`ellipsis-${idx}`} className="px-2 text-[#575A88]">
                                        ...
                                      </span>
                                    );
                                  }
                                  return (
                                    <button
                                      key={pageNum}
                                      onClick={() => handlePageChange(pageNum)}
                                      className={`px-3 py-1 rounded ${
                                        pageNum === currentPage
                                          ? 'bg-gradient-to-r from-[#00A17D] to-[#00A17D]/90 text-white'
                                          : 'border border-[#00A17D]/30 hover:bg-[#00A17D]/10'
                                      } transition-colors`}
                                    >
                                      {pageNum}
                                    </button>
                                  );
                                })}
                              </div>
                            );
                          })()
                        )}
                      </div>
                      
                      <button
                        onClick={() => handlePageChange(pagination.page + 1)}
                        disabled={pagination.page >= pagination.total_pages}
                        className="px-4 py-2 border border-[#00A17D]/30 rounded-lg disabled:opacity-50 disabled:cursor-not-allowed hover:bg-[#00A17D]/10 transition-colors font-secondary"
                      >
                        Next
                      </button>
                    </div>
                    
                    <p className="text-sm text-[#575A88] font-secondary">
                      Showing {startItem}-{endItem} of {pagination.total.toLocaleString()} documents
                    </p>
                  </div>
                );
              })()}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

export default Decfinder;
