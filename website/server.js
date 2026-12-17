const express = require('express');
const cors = require('cors');
const path = require('path');
const axios = require('axios');
require('dotenv').config();

const app = express();
const PORT = process.env.PORT || 5000;
const LOCAL_BACKEND_ORIGIN = process.env.BACKEND_ORIGIN || 'http://127.0.0.1:8000';
const RENDER_BACKEND_ORIGIN = process.env.RENDER_BACKEND_ORIGIN || 'https://pharmatwin-tpee.onrender.com';
const OLLAMA_URL = process.env.OLLAMA_BASE_URL || 'http://127.0.0.1:11434';
const OLLAMA_MODEL = process.env.OLLAMA_MODEL || 'llama3:latest';

app.use(cors());
app.use(express.json());
app.use(express.urlencoded({ extended: true }));
app.use(express.static(path.join(__dirname)));

async function proxyToBackend(method, apiPath, data = null, params = null) {
  const targets = [LOCAL_BACKEND_ORIGIN, RENDER_BACKEND_ORIGIN];
  for (const origin of targets) {
    try {
      const response = await axios({
        method,
        url: `${origin}/api/v1${apiPath}`,
        data,
        params,
        timeout: apiPath.includes('/chat/') || apiPath.includes('/predictions') ? 45000 : 5000,
      });
      return { ok: true, status: response.status, data: response.data, origin };
    } catch (err) {
      if (err.response) {
        return { ok: false, status: err.response.status, data: err.response.data, origin };
      }
    }
  }
  return null;
}

// Provide client configuration for direct WebSocket real-time sync
app.get('/api/client-config', async (req, res) => {
  let activeOrigin = LOCAL_BACKEND_ORIGIN;
  try {
    await axios.get(`${LOCAL_BACKEND_ORIGIN}/health`, { timeout: 1500 });
  } catch {
    activeOrigin = RENDER_BACKEND_ORIGIN;
  }
  const wsOrigin = activeOrigin.replace(/^http/i, 'ws');
  res.json({
    apiBaseUrl: '/api/v1',
    wsUrl: `${wsOrigin}/api/v1/ws/sync?client=web`,
    backendOrigin: activeOrigin,
  });
});

// Proxy all /api/v1/* requests to FastAPI backend (with Llama fallback for chat)
app.all('/api/v1/*', async (req, res) => {
  const subPath = req.originalUrl.replace(/^\/api\/v1/, '') || '/';
  const result = await proxyToBackend(req.method, subPath, req.body);

  if (result) {
    return res.status(result.status).json(result.data);
  }

  // Fallback for chat directly via local Ollama Llama 3 if FastAPI backend is offline
  if (req.method === 'POST' && subPath.startsWith('/chat/ask')) {
    try {
      const { message = '', history = [] } = req.body || {};
      const ollamaResp = await axios.post(
        `${OLLAMA_URL}/api/chat`,
        {
          model: OLLAMA_MODEL,
          stream: false,
          messages: [
            {
              role: 'system',
              content:
                'You are PharmaTwin AI, a pharmaceutical formulation and drug stability assistant.',
            },
            ...history.slice(-8),
            { role: 'user', content: message },
          ],
        },
        { timeout: 45000 }
      );
      const reply = ollamaResp.data?.message?.content || 'No response from Llama 3.';
      return res.json({
        reply,
        source: `Llama 3 (${OLLAMA_MODEL})`,
        model: OLLAMA_MODEL,
        used_llama: true,
      });
    } catch (ollamaErr) {
      return res.status(503).json({
        detail: 'Backend and Ollama Llama 3 are currently unreachable.',
      });
    }
  }

  return res.status(503).json({
    detail: 'PharmaTwin FastAPI backend is currently offline.',
  });
});

app.get('/api/health', async (req, res) => {
  const result = await proxyToBackend('GET', '/health');
  if (result && result.ok) {
    return res.json(result.data);
  }
  res.json({
    status: 'degraded',
    runtime: 'Node.js ' + process.version,
    backend: LOCAL_BACKEND_ORIGIN,
    timestamp: new Date().toISOString(),
  });
});

app.get('*', (req, res) => {
  res.sendFile(path.join(__dirname, 'index.html'));
});

app.listen(PORT, () => {
  console.log(`
====================================================
🚀 PHARMATWIN AI WEB SERVER RUNNING
====================================================
🌐 Local Web App:  http://localhost:${PORT}
📡 FastAPI Backend: ${LOCAL_BACKEND_ORIGIN}
🦙 Ollama Llama 3:  ${OLLAMA_URL} (${OLLAMA_MODEL})
====================================================
  `);
});
