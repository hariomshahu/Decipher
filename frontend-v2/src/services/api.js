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
    history,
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
