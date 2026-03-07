/**
 * API Service
 * Centralized API functions for the application
 */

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

/**
 * Get current auth headers
 */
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

/**
 * Upload a file to the chat API
 */
export async function uploadFile(file) {
  const formData = new FormData();
  formData.append('file', file);

  const headers = {};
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

  const response = handleResponseStatus(
    await fetch(`${API_BASE_URL}/api/chat/upload`, {
      method: 'POST',
      headers,
      body: formData,
    })
  );

  return await response.json();
}

/**
 * Stream a chat message with SSE
 */
export async function streamChatMessage(message, history, files, onEvent) {
  const headers = await getAuthHeaders();

  const response = handleResponseStatus(
    await fetch(`${API_BASE_URL}/api/chat/stream`, {
      method: 'POST',
      headers,
      body: JSON.stringify({
        query: message,
        history,
        uploaded_files: files.map(f => ({
          id: f.id,
          filename: f.filename,
          text_content: f.content,
        })),
      }),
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

/**
 * List folders from the proposal navigator API
 */
export async function listFolders(prefix = '') {
  const headers = await getAuthHeaders();

  const response = handleResponseStatus(
    await fetch(`${API_BASE_URL}/api/proposals/folders?prefix=${encodeURIComponent(prefix)}`, {
      headers,
    })
  );

  return await response.json();
}

/**
 * Query for documents missing specific information (streaming)
 */
export async function queryMissingInfoStreaming(query, folder, onEvent) {
  const headers = await getAuthHeaders();

  const response = handleResponseStatus(
    await fetch(`${API_BASE_URL}/api/proposals/query-missing`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ query, folder }),
    })
  );

  if (!response.ok) {
    throw new Error(`Query failed (${response.status})`);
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

export default {
  setAuthTokenGetter,
  setOnAuthExpired,
  uploadFile,
  streamChatMessage,
  listFolders,
  queryMissingInfoStreaming,
};
