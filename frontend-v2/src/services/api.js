const API_BASE_URL = import.meta.env.VITE_API_URL || '';

let getAuthToken = null;

export function setAuthTokenGetter(getter) {
  getAuthToken = getter;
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

  const response = await fetch(`${API_BASE_URL}/api/chat/upload`, {
    method: 'POST',
    headers,
    body: formData,
  });

  return await response.json();
}

export async function streamChatMessage(message, history, files, onEvent) {
  const headers = await getAuthHeaders();

  const response = await fetch(`${API_BASE_URL}/api/chat/stream`, {
    method: 'POST',
    headers,
    body: JSON.stringify({
      query: message,
      history,
      uploaded_files: files.map(f => ({
        id: f.id,
        filename: f.filename,
        user_id: f.user_id || 'anonymous',
      })),
    }),
  });

  if (!response.ok) {
    const errorText = await response.text();
    throw new Error(`Chat request failed: ${errorText}`);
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
