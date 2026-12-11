# Start the News Classification web app:
#
#   .venv\Scripts\activate
#   python run_app.py
#
# then open http://127.0.0.1:8000   (API docs at /docs)

import os
import sys

# Run from the project root so models/, data/ and src/ resolve the same way
# they do for the training scripts.
ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import uvicorn

from src import config

if __name__ == "__main__":
    print(f"News Classification app -> http://{config.HOST}:{config.PORT}")
    uvicorn.run("src.api.web:app", host=config.HOST, port=config.PORT, reload=False)
