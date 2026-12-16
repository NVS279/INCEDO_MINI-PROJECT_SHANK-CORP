"""Start the local API (+ built UI at http://127.0.0.1:8000 if `frontend/dist` exists).

Start Ollama first (RUNBOOK). Loopback only; dev personas are not production authentication.
"""

from shank_assistant.api.server import main

if __name__ == "__main__":
    main()
