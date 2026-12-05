import os
import subprocess
import sys
import threading
import time
import webbrowser

import uvicorn


def open_browser():
    time.sleep(1.5)
    if os.environ.get("STORY_AUTOGEN_NO_BROWSER") == "1":
        return

    port = os.environ.get("STORY_AUTOGEN_PORT", "8000")
    url = f"http://127.0.0.1:{port}"
    if os.name == "posix" and os.uname().sysname == "Darwin":
        subprocess.run(["open", url], check=False)
    else:
        webbrowser.open(url)


def main():
    threading.Thread(target=open_browser, daemon=True).start()
    port = int(os.environ.get("STORY_AUTOGEN_PORT", "8000"))
    # Importing the API applies migrations before the worker begins claiming jobs.
    from app.api.main import app
    worker = subprocess.Popen([sys.executable, "-m", "studio_worker.worker"])
    try:
        uvicorn.run(app, host="127.0.0.1", port=port, reload=False)
    finally:
        worker.terminate()
        try:
            worker.wait(timeout=5)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.wait()


if __name__ == "__main__":
    main()
