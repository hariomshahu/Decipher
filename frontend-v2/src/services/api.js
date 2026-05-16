const API_BASE_URL = import.meta.env.VITE_API_URL || '';

let getAuthToken = null;
let onAuthExpired = null;

export function setAuthTokenGetter(getter) {
  getAuthToken = getter;
}

export function setOnAuthExpired(callback) {
  onAuthExpired = callback;
}

function handleResponseStatus(response) {
  if (response.status === 401 && onAuthExpired) {
    onAuthExpired();
  }
  return response;
}

async function getAuthHeaders() {
  const headers = { 'Content-Type': 'application/json' };
  if (getAuthToken) {
    try {
      const token = await getAuthToken();
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }
    } catch (e) {
      console.warn('Could not get auth token:', e);
    }
  }
  return headers;
}

export async function uploadFile(file, onProgress) {
  const formData = new FormData();
  formData.append('file', file);

  let authHeader = null;
  if (getAuthToken) {
    try {
      const token = await getAuthToken();
      if (token) authHeader = `Bearer ${token}`;
    } catch (e) {
      console.warn('Could not get auth token:', e);
    }
  }

  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${API_BASE_URL}/api/chat/upload`);

    if (authHeader) xhr.setRequestHeader('Authorization', authHeader);

    if (onProgress) {
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) {
          onProgress(Math.round((e.loaded / e.total) * 100));
        }
      };
    }

    xhr.onload = () => {
      if (xhr.status === 401 && onAuthExpired) onAuthExpired();
      try {
        resolve(JSON.parse(xhr.responseText));
      } catch {
        reject(new Error('Invalid response from server'));
      }
    };

    xhr.onerror = () => reject(new Error('Upload failed — network error'));
    xhr.send(formData);
  });
}

export async function streamChatMessage(message, history, files, onEvent, conversationId = null) {
  const headers = await getAuthHeaders();

  const body = {
    query: message,
    history: conversationId ? [] : history,
    uploaded_files: files.map(f => ({
      id: f.id,
      filename: f.filename,
      user_id: f.user_id || 'anonymous',
    })),
  }
  if (conversationId) body.conversation_id = conversationId

  const response = handleResponseStatus(
    await fetch(`${API_BASE_URL}/api/chat/stream`, {
      method: 'POST',
      headers,
      body: JSON.stringify(body),
    })
  );

  if (!response.ok) {
    throw new Error(`Chat request failed (${response.status})`);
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
      if (line.trim() === '' || !line.startsWith('data: ')) continue;
      try {
        const data = JSON.parse(line.substring(6));
        onEvent(data);
      } catch (e) {
        console.error('Error parsing SSE:', e);
      }
    }
  }
}

// ─── Conversation History API ───

export async function getConversations(query = '', limit = 50, lastKey = null) {
  const headers = await getAuthHeaders();
  const params = new URLSearchParams()
  if (query) params.set('q', query)
  if (limit) params.set('limit', String(limit))
  if (lastKey) params.set('last_key', lastKey)

  const qs = params.toString()
  const response = handleResponseStatus(
    await fetch(`${API_BASE_URL}/api/conversations${qs ? '?' + qs : ''}`, { headers })
  );

  if (response.status === 401) return { success: false, conversations: [] }
  if (!response.ok) throw new Error(`Failed to load conversations (${response.status})`)
  return await response.json()
}

export async function getConversation(id) {
  const headers = await getAuthHeaders();
  const response = handleResponseStatus(
    await fetch(`${API_BASE_URL}/api/conversations/${id}`, { headers })
  );
  if (!response.ok) throw new Error(`Failed to load conversation (${response.status})`)
  return await response.json()
}

export async function createConversation(title, messages = []) {
  const headers = await getAuthHeaders();
  const response = handleResponseStatus(
    await fetch(`${API_BASE_URL}/api/conversations`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ title, messages }),
    })
  );
  if (!response.ok) throw new Error(`Failed to create conversation (${response.status})`)
  return await response.json()
}

export async function updateConversation(id, data) {
  const headers = await getAuthHeaders();
  const response = handleResponseStatus(
    await fetch(`${API_BASE_URL}/api/conversations/${id}`, {
      method: 'PUT',
      headers,
      body: JSON.stringify(data),
    })
  );
  if (!response.ok) throw new Error(`Failed to update conversation (${response.status})`)
  return await response.json()
}

export async function deleteConversation(id) {
  const headers = await getAuthHeaders();
  const response = handleResponseStatus(
    await fetch(`${API_BASE_URL}/api/conversations/${id}`, {
      method: 'DELETE',
      headers,
    })
  );
  if (!response.ok) throw new Error(`Failed to delete conversation (${response.status})`)
  return await response.json()
}

// ─── Document Analysis API ───

const ANALYSIS_BASE = `${API_BASE_URL}/api/analysis/projects`

export async function getAnalysisProjects() {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(ANALYSIS_BASE, { headers })
  )
  if (!response.ok) throw new Error(`Failed to load projects (${response.status})`)
  return await response.json()
}

export async function createAnalysisProject(name, description) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(ANALYSIS_BASE, {
      method: 'POST',
      headers,
      body: JSON.stringify({ name, description }),
    })
  )
  if (!response.ok) throw new Error(`Failed to create project (${response.status})`)
  return await response.json()
}

export async function getAnalysisProject(projectId) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${ANALYSIS_BASE}/${projectId}`, { headers })
  )
  if (!response.ok) throw new Error(`Failed to load project (${response.status})`)
  return await response.json()
}

export async function deleteAnalysisProject(projectId) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${ANALYSIS_BASE}/${projectId}`, {
      method: 'DELETE',
      headers,
    })
  )
  if (!response.ok) throw new Error(`Failed to delete project (${response.status})`)
  return await response.json()
}

export async function getPresignedUploadUrls(projectId, files) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${ANALYSIS_BASE}/${projectId}/presigned-upload`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ files }),
    })
  )
  if (!response.ok) throw new Error(`Failed to get upload URLs (${response.status})`)
  return await response.json()
}

export async function confirmUpload(projectId, files) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${ANALYSIS_BASE}/${projectId}/confirm-upload`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ files }),
    })
  )
  if (!response.ok) throw new Error(`Failed to confirm upload (${response.status})`)
  return await response.json()
}

export async function deleteAnalysisDocument(projectId, docId) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${ANALYSIS_BASE}/${projectId}/documents/${docId}`, {
      method: 'DELETE',
      headers,
    })
  )
  if (!response.ok) throw new Error(`Failed to delete document (${response.status})`)
  return await response.json()
}

export async function startIndexing(projectId) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${ANALYSIS_BASE}/${projectId}/index/start`, {
      method: 'POST',
      headers,
    })
  )
  if (!response.ok) throw new Error(`Failed to start indexing (${response.status})`)
  return await response.json()
}

export async function getIndexStatus(projectId, taskId) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${ANALYSIS_BASE}/${projectId}/index/status?task_id=${taskId}`, { headers })
  )
  if (!response.ok) throw new Error(`Failed to get index status (${response.status})`)
  return await response.json()
}

export async function streamAnalysisQuery(projectId, query, conversationId, onEvent, signal) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${ANALYSIS_BASE}/${projectId}/query`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ query, conversation_id: conversationId }),
      signal,
    })
  )
  if (!response.ok) throw new Error(`Query failed (${response.status})`)

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() || ''
    for (const line of lines) {
      if (line.trim() === '' || !line.startsWith('data: ')) continue
      try {
        onEvent(JSON.parse(line.substring(6)))
      } catch (e) {
        console.error('Error parsing analysis SSE:', e)
      }
    }
  }
}

export async function getAnalysisConversations(projectId) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${ANALYSIS_BASE}/${projectId}/conversations`, { headers })
  )
  if (!response.ok) throw new Error(`Failed to load conversations (${response.status})`)
  return await response.json()
}

export async function getAnalysisConversation(projectId, convId) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${ANALYSIS_BASE}/${projectId}/conversations/${convId}`, { headers })
  )
  if (!response.ok) throw new Error(`Failed to load conversation (${response.status})`)
  return await response.json()
}

export async function deleteAnalysisConversation(projectId, convId) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${ANALYSIS_BASE}/${projectId}/conversations/${convId}`, {
      method: 'DELETE',
      headers,
    })
  )
  if (!response.ok) throw new Error(`Failed to delete conversation (${response.status})`)
  return await response.json()
}

export async function renameAnalysisConversation(projectId, convId, title) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${ANALYSIS_BASE}/${projectId}/conversations/${convId}`, {
      method: 'PATCH',
      headers,
      body: JSON.stringify({ title }),
    })
  )
  if (!response.ok) throw new Error(`Failed to rename conversation (${response.status})`)
  return await response.json()
}

// ─── Decfinder API ───

const DECFINDER_BASE = `${API_BASE_URL}/api/decfinder`

export async function listDecfinderDocuments({ page = 1, per_page = 20, sort = 'relevance', signal } = {}) {
  const headers = await getAuthHeaders()
  const params = new URLSearchParams({
    page: String(page),
    per_page: String(per_page),
    sort,
  })
  const response = handleResponseStatus(
    await fetch(`${DECFINDER_BASE}/list?${params.toString()}`, { headers, signal })
  )
  if (!response.ok) throw new Error(`Failed to list documents (${response.status})`)
  return await response.json()
}

export async function searchDecfinderDocuments({ query, filters = {}, page = 1, per_page = 20, sort = 'relevance', signal } = {}) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${DECFINDER_BASE}/search`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ query, filters, page, per_page, sort }),
      signal,
    })
  )
  if (!response.ok) throw new Error(`Failed to search documents (${response.status})`)
  return await response.json()
}

// ─── MEL Agent API ───

const MEL_BASE = `${API_BASE_URL}/api/mel`

async function _streamSse(url, body, onEvent, signal) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(url, {
      method: 'POST',
      headers,
      body: JSON.stringify(body),
      signal,
    })
  )
  if (!response.ok) throw new Error(`Request failed (${response.status})`)
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() || ''
    for (const line of lines) {
      if (line.trim() === '' || !line.startsWith('data: ')) continue
      try {
        onEvent(JSON.parse(line.substring(6)))
      } catch (e) {
        console.error('Error parsing MEL SSE:', e)
      }
    }
  }
}

export async function streamGenerateMelPlan({ programInfo, planId = null, onEvent, signal } = {}) {
  return _streamSse(
    `${MEL_BASE}/generate/stream`,
    { program_info: programInfo, plan_id: planId },
    onEvent,
    signal,
  )
}

export async function streamRegenerateSection({ planId, sectionName, feedback, onEvent, signal } = {}) {
  return _streamSse(
    `${MEL_BASE}/section/regenerate/stream`,
    { plan_id: planId, section_name: sectionName, feedback: feedback || null },
    onEvent,
    signal,
  )
}

export async function streamMelFollowup({ planId, message, onEvent, signal } = {}) {
  return _streamSse(
    `${MEL_BASE}/chat/stream`,
    { plan_id: planId, message },
    onEvent,
    signal,
  )
}

export async function listMelPlans({ limit = 50, lastKey = null } = {}) {
  const headers = await getAuthHeaders()
  const params = new URLSearchParams({ limit: String(limit) })
  if (lastKey) params.set('last_key', lastKey)
  const response = handleResponseStatus(
    await fetch(`${MEL_BASE}/plans?${params.toString()}`, { headers })
  )
  if (response.status === 401) return { success: false, plans: [] }
  if (!response.ok) throw new Error(`Failed to list MEL plans (${response.status})`)
  return await response.json()
}

export async function getMelPlan(planId) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${MEL_BASE}/plans/${planId}`, { headers })
  )
  if (!response.ok) throw new Error(`Failed to load MEL plan (${response.status})`)
  return await response.json()
}

export async function deleteMelPlan(planId) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${MEL_BASE}/plans/${planId}`, { method: 'DELETE', headers })
  )
  if (!response.ok) throw new Error(`Failed to delete MEL plan (${response.status})`)
  return await response.json()
}

export async function formatMelPlan(melPlan) {
  const headers = await getAuthHeaders()
  const response = handleResponseStatus(
    await fetch(`${MEL_BASE}/format`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ mel_plan: melPlan }),
    })
  )
  if (!response.ok) throw new Error(`Failed to format MEL plan (${response.status})`)
  return await response.json()
}
