import http.client
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

from translate import MODEL, PORT


def installed():
    client = http.client.HTTPConnection("127.0.0.1", PORT, timeout=2)
    try:
        client.request("GET", "/api/tags")
        models = json.load(client.getresponse())["models"]
        return [item["name"] for item in models if not item.get("remote_host") and "cloud" not in item["name"]]
    finally:
        client.close()


def check(events, install=False, model=MODEL):
    try:
        try:
            ready = model in installed()
        except OSError:
            binary = Path(os.environ["LOCALAPPDATA"]) / "Programs/Ollama/ollama.exe"
            if not binary.exists() and not shutil.which("ollama"):
                if not install:
                    events.put(("model_missing", None))
                    return
                events.put(("progress", "Installing Ollama…"))
                subprocess.run(["winget", "install", "-e", "--id", "Ollama.Ollama",
                                "--source", "winget", "--silent"], check=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            subprocess.run([str(binary) if binary.exists() else "ollama", "list"],
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=45, check=True)
            ready = model in installed()
        if not ready and not install:
            events.put(("model_missing", None))
            return
        if not ready:
            client = http.client.HTTPConnection("127.0.0.1", PORT, timeout=300)
            try:
                client.request("POST", "/api/pull", json.dumps({"model":model,"stream":True}),
                               {"Content-Type":"application/json"})
                response = client.getresponse()
                if response.status != 200:
                    raise RuntimeError(response.status)
                previous = ""
                for line in response:
                    part = json.loads(line)
                    if "error" in part:
                        raise RuntimeError(part["error"])
                    total = part.get("total",0)
                    message = "Preparing translation…"
                    if total > 100000000:
                        message = f"Downloading · {100*part.get('completed',0)//total}%"
                    if message != previous:
                        events.put(("progress",message))
                        previous = message
            finally:
                client.close()
            if model not in installed():
                raise RuntimeError("Model missing")
        events.put(("model_ok",None))
    except Exception as error:
        events.put(("model_failed",str(error)))
