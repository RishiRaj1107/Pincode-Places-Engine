"""Start the app and open it in the browser:  python run.py"""
import os
import sys
import threading
import webbrowser
from pathlib import Path

import uvicorn

HOST, PORT = "127.0.0.1", 8000


def main() -> None:
    root = Path(__file__).resolve().parent
    os.chdir(root)
    sys.path.insert(0, str(root))
    threading.Timer(1.5, lambda: webbrowser.open(f"http://{HOST}:{PORT}")).start()
    uvicorn.run("app.main:app", host=HOST, port=PORT)


if __name__ == "__main__":
    main()
