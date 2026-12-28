<div align="center">

# ⚡ DevPilot AI v2.0

**An Autonomous Developer Platform that Understands Code, Plans, Writes, Tests, Fixes, and Delivers Verified Results.**

---

[![FastAPI](https://img.shields.io/badge/FastAPI-0.122-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.13-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![React](https://img.shields.io/badge/React-19-20232A?style=for-the-badge&logo=react&logoColor=61DAFB)](https://reactjs.org)
[![Vite](https://img.shields.io/badge/Vite-8.2-646CFF?style=for-the-badge&logo=vite&logoColor=white)](https://vitejs.dev)
[![Docker](https://img.shields.io/badge/Docker-Sandboxed-2496ED?style=for-the-badge&logo=docker&logoColor=white)](https://docker.com)
[![MIT License](https://img.shields.io/badge/License-MIT-green?style=for-the-badge)](LICENSE)

</div>

---

## 💡 What is DevPilot AI?

Most AI coding assistants only generate text. If there is a syntax error or a broken import, **you** have to test and fix it yourself.

**DevPilot AI works differently:**
1. It analyzes your repository using **AST-aware Hybrid Search** (finding exact functions and concepts).
2. A team of AI agents (**Planner, Coder, Reviewer**) plans and writes the solution.
3. It runs the code inside an **isolated Docker sandbox**.
4. **Self-Healing Loop**: If the code crashes or fails a test, the **Debugger Agent** automatically fixes the bug and re-runs it until it works.
5. You receive verified code with a 1-click **Git Patch (`.patch`)** ready to apply.

---

## 🏗️ Architecture & End-to-End Flow

<div align="center">

![DevPilot AI v2.0 Architecture and Flow](./assets/devpilot_architecture_flow.png)

</div>

---

## 🧠 AST-Based Hybrid RAG Pipeline

DevPilot AI uses an **AST-Based Hybrid RAG Pipeline with Reciprocal Rank Fusion, Cross-Encoder Reranking, and Redis Caching**:

<div align="center">

![DevPilot AI RAG Pipeline](./assets/rag_pipeline.jpg)

</div>

1. **Hybrid RAG:** Combines **BM25** (exact keyword/symbol search) + **FAISS** (semantic vector search).
2. **AST-Based Code RAG:** Parses Python AST to keep functions and classes intact during chunking (rather than Graph RAG).
3. **Reranked RAG:** Merges top-20 results via **Reciprocal Rank Fusion (RRF)** and filters to the top 8 with a **Cross-Encoder** (`ms-marco-MiniLM-L-6-v2`) within a 4,500-token budget.
4. **Cached RAG:** Uses **Redis** to cache repeated retrieval queries for low-latency responses.

---

## ✨ Key Features (To The Point)

* 🔄 **LangGraph Closed-Loop Self-Healing**: Orchestrated via a compiled **LangGraph `StateGraph`** with typed `DevPilotGraphState` and conditional repair edges that automatically diagnose runtime errors and re-verify code in a sandbox (up to 2 auto-repair iterations).
* 🛠️ **Native Function Calling & Few-Shot Planning**: OpenAI-compatible `tools` schema execution (`rag_search`, `code_executor`, `web_search`, `memory_search`), MCP server support, and few-shot structured planning via `instructor`.
* 🌿 **1-Click Git Branch & PR Automation**: Isolate changes onto a dedicated branch, auto-draft conventional commits/PR markdown, and launch GitHub PRs directly from the UI.
* 🧠 **Hybrid Code RAG + Token Budgets**: Combines BM25 keyword search and FAISS semantic vectors with Reciprocal Rank Fusion (RRF), Cross-Encoder reranking, and context-window token budgeting.
* 🎙️ **Voice-to-Code Input & Multi-Model Switcher**: Native Speech-to-Text input plus hot-swapping across OpenRouter models (**DeepSeek**, **Llama 3.3**, **Gemini**, **Qwen**) from the header.
* 🛡️ **Enterprise Security & Access Control**:
  * Blocks destructive terminal commands (`rm -rf`, disk wipes, fork bombs) and prompt injection/jailbreak attempts.
  * Strict workspace path-confinement against directory traversal (`../`) and secret file exposure (`.env`, `.git`).
  * Optional API Key authentication (`DEVPILOT_API_KEY`) and CORS origin controls (`ALLOWED_ORIGINS`).
  * Real-time credential redaction (`[REDACTED_SECRET]`) and air-gapped Docker execution (`--network none`, CPU/RAM limits).
* 🎨 **Obsidian Dark UI & Touch Gestures**:
  * **2-finger pinch-to-zoom (35% to 400%)** and **1-finger pan** on architecture diagrams (works on mobile, tablets, and Mac trackpads).
  * **Rock-solid streaming**: Screen text stays static without jitter or shaking while AI streams.
  * **1-click Git Patch export**: Download `.patch` file or copy to clipboard to apply with `git apply`.
* 📊 **Built-in Telemetry**: Tracks response latency, cache hits, token usage, and LangSmith traces.

---

## 🚀 Quick Start

### Option 1: Docker (Recommended — 1 Command)

```bash
# 1. Clone the repo
git clone https://github.com/harshitgangwar/devpilot-ai.git
cd devpilot-ai

# 2. Add your OpenRouter API Key
cp .env.example .env
# Open .env and set OPENROUTER_API_KEY=your_key_here

# 3. Start everything
docker-compose up --build
```

* **Frontend UI**: [http://localhost:5173](http://localhost:5173)
* **Backend API**: [http://localhost:8000](http://localhost:8000)
* **API Documentation**: [http://localhost:8000/docs](http://localhost:8000/docs)

---

### Option 2: Manual Local Setup

#### Backend (Python)
```bash
# Setup virtual environment
python3 -m venv venv
source venv/bin/activate    # On Windows: venv\Scripts\activate

# Install dependencies & configure env
pip install -r requirements.txt
cp .env.example .env

# Run FastAPI server
uvicorn app.main:app --reload --port 8000
```

#### Frontend (React)
```bash
cd ui
npm install
npm run dev
```

Open [http://localhost:5173](http://localhost:5173) in your browser.

---

## ⚙️ Environment Configuration (`.env`)

Only `OPENROUTER_API_KEY` is required to start:

```env
# Primary LLM API Key (Defaults to fast google/gemini-2.5-flash-lite via OpenRouter)
OPENROUTER_API_KEY=sk-or-v1-xxxxxxxxxxxxxxxx

# Optional Direct Ultra-Fast Providers (Auto-prioritized when configured)
GROQ_API_KEY=
GEMINI_API_KEY=
OPENAI_API_KEY=
DEFAULT_FAST_MODEL=

# Optional: Cache & Task Queue (Defaults to local)
REDIS_URL=redis://localhost:6379/0

# Optional: API Access Control & CORS (Leave DEVPILOT_API_KEY empty for open local dev)
DEVPILOT_API_KEY=
ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000

# Optional: Observability
LANGSMITH_TRACING=false
LANGSMITH_API_KEY=
LANGSMITH_PROJECT=devpilot-ai
```

---

## 🧪 Testing, Evaluations & CI/CD

Automated **GitHub Actions CI/CD** (`.github/workflows/ci.yml`) runs on every push and pull request to verify Python compilation, all 15 backend security/API tests, offline LangGraph & tool-calling trajectory evaluations, and the TypeScript/Vite frontend build.

Run all backend security, access control, tool-calling, and self-healing tests:

```bash
PYTHONPATH=. ./venv/bin/python tests/test_api_endpoints.py
```

Run automated Agent Trajectory & Native Function-Calling Evaluation (add `--live` for LLM-as-a-judge runs):

```bash
PYTHONPATH=. ./venv/bin/python tests/eval_agent.py
```

Run RAG Retrieval Evaluation (MRR & Hit@K) and RAG Faithfulness (LLM-as-a-Judge):

```bash
PYTHONPATH=. ./venv/bin/python tests/eval_rag.py
PYTHONPATH=. ./venv/bin/python tests/test_eval.py
```

### 📈 RAG Retrieval Benchmark (`tests/rag_eval_report.md`)

| Retrieval Pipeline | MRR | Hit@1 | Hit@3 | Hit@5 | Avg Latency |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **BM25 Keyword Search** | `1.0000` | `100.0%` | `100.0%` | `100.0%` | `0.8ms` |
| **FAISS Vector Search** | `0.8542` | `75.0%` | `100.0%` | `100.0%` | `71.5ms` |
| **Hybrid RAG (BM25 + FAISS + Reranker)** | **`0.8750`** | **`87.5%`** | **`87.5%`** | **`87.5%`** | `463.9ms` |

Build the frontend to verify zero errors:
```bash
cd ui && npm run build
```

---

## 🔌 Main API Endpoints

| Method | Endpoint | What It Does |
| :--- | :--- | :--- |
| `POST` | `/ask/stream` | Streams answer with dynamic model and RAG context |
| `POST` | `/agent/run/stream` | Runs multi-agent team with self-healing feedback |
| `POST` | `/upload-repo` | Indexes a local folder using AST code chunking |
| `POST` | `/upload-github` | Clones and indexes a public GitHub repository |
| `POST` | `/api/diff/preview` | Generates a unified git diff (path-confined) |
| `POST` | `/api/diff/apply` | Applies validated diff safely to workspace files |
| `GET` | `/api/git/status` | Inspects active git branch, dirty state, and GitHub remote |
| `POST` | `/api/git/draft-pr` | Synthesizes conventional commit & PR description via LLM |
| `POST` | `/api/git/create-pr` | Opens 1-click GitHub PR compare URL or submits via API |
| `GET` | `/api/observability/overview` | Live metrics, latency, and system health status |

---

## 📁 Project Structure

```
devpilot-ai/
├── .github/workflows/   # GitHub Actions CI/CD (backend tests, agent eval, Vite build)
├── app/
│   ├── agents/          # Multi-agent orchestrator, planner, coder, debugger, executor
│   ├── core/            # Guardrails (injection defense, secret redaction, rate limiter)
│   ├── rag/             # BM25, FAISS VectorStore, AST chunker, Cross-Encoder
│   ├── routes/          # FastAPI API routes (ask, stream, agent, diff, upload)
│   └── tasks/           # Celery execution tasks & sandboxed Docker runner
├── tests/               # API/security tests, RAG benchmarks, & LLM-as-a-judge evals
├── ui/
│   ├── src/components/  # React components (AskWorkspace, AgentWorkspace, MermaidBlock)
│   └── src/index.css    # Cyber Obsidian dark theme & touch gesture styles
├── assets/              # Architecture and flow diagram
├── docker-compose.yml   # Multi-container setup
└── requirements.txt     # Python dependencies
```

---

## 🧑‍💻 Author & License

* **Built By**: [Harshit Gangwar](https://github.com/harshitgangwar)
* **License**: [MIT License](LICENSE)
