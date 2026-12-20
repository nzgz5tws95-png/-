"""Local C++17 judge for your own trusted code. Never expose this server publicly."""
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import webbrowser
import threading

ROOT = Path(__file__).resolve().parent
PORT = 8765
HOST = "127.0.0.1"
COMPILER = shutil.which("g++") or shutil.which("clang++")
MAX_REQUEST = 240_000
MAX_CODE = 60_000
MAX_OUTPUT = 64_000

def compare(output, expected, mode="tokens"):
    if mode == "lines":
        # Preserve record/row boundaries, permit whitespace within each row.
        def rows(text):
            return [line.split() for line in text.strip().splitlines()]
        return rows(output) == rows(expected)
    return output.split() == expected.split()

def run_process(args, cwd, stdin, timeout):
    # Do not run untrusted programs. A timeout is not an OS security sandbox.
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors, tempfile.TemporaryFile() as input_file:
        input_file.write(stdin.encode("utf-8"))
        input_file.seek(0)
        try:
            proc = subprocess.Popen(args, cwd=cwd, stdin=input_file, stdout=output,
                                    stderr=errors, shell=False)
            deadline = time.monotonic() + timeout
            status = None
            while proc.poll() is None:
                if (os.fstat(output.fileno()).st_size > MAX_OUTPUT or
                    os.fstat(errors.fileno()).st_size > MAX_OUTPUT):
                    status = "output limit exceeded"
                    proc.kill()
                    break
                if time.monotonic() >= deadline:
                    status = "time limit exceeded"
                    proc.kill()
                    break
                time.sleep(0.01)
            proc.wait()
            if status is None:
                status = "ok" if proc.returncode == 0 else "runtime error (" + str(proc.returncode) + ")"
        except OSError as exc:
            return {"status": "launch error", "output": "", "error": str(exc)}
        output.seek(0, os.SEEK_END)
        outsize = output.tell()
        errors.seek(0, os.SEEK_END)
        errsize = errors.tell()
        output.seek(0)
        errors.seek(0)
        out = output.read(MAX_OUTPUT).decode("utf-8", "replace")
        err = errors.read(MAX_OUTPUT).decode("utf-8", "replace")
        if outsize > MAX_OUTPUT or errsize > MAX_OUTPUT:
            status = "output limit exceeded"
            err += "\nOutput truncated."
        return {"status": status, "output": out, "error": err}

def judge(code, tests):
    if not COMPILER:
        raise ValueError("No g++ or clang++ on PATH. Install a local C++ compiler first.")
    if not isinstance(code, str) or not code.strip() or len(code) > MAX_CODE:
        raise ValueError("Enter 1–60000 characters of C++ source.")
    if not isinstance(tests, list) or not (1 <= len(tests) <= 12):
        raise ValueError("Invalid test list.")
    for t in tests:
        if not isinstance(t, dict) or not isinstance(t.get("input"), str) or len(t["input"]) > 12000:
            raise ValueError("Invalid input.")
        if t.get("mode","tokens") not in ("tokens","lines"):
            raise ValueError("Invalid output comparison mode.")
        if "expected" in t and (not isinstance(t["expected"], str) or len(t["expected"]) > 12000):
            raise ValueError("Invalid expected output.")
    with tempfile.TemporaryDirectory(prefix="cpp-study-") as temp:
        folder = Path(temp)
        source = folder / "main.cpp"
        exe = folder / ("main.exe" if os.name == "nt" else "main")
        source.write_text(code, encoding="utf-8")
        compiled = run_process([COMPILER, "-std=c++17", "-Wall", "-Wextra", "-pedantic-errors",
                                str(source), "-o", str(exe)], folder, "", 15)
        if compiled["status"] != "ok":
            return {"compile_error": compiled["status"] + "\n" + compiled["error"] + compiled["output"], "results":[]}
        results = []
        for t in tests:
            result = run_process([str(exe)], folder, t["input"], 3)
            if "expected" in t:
                result["expected"] = t["expected"]
                result["passed"] = result["status"] == "ok" and compare(result["output"], t["expected"], t.get("mode","tokens"))
            results.append(result)
        return {"warnings": compiled["error"], "results": results}

class Handler(BaseHTTPRequestHandler):
    # Only serve this single HTML file and fixed API routes; no directory listing.
    def send_json(self, value, status=200):
        raw=json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(raw)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def valid_host(self):
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        if not self.valid_host():
            self.send_json({"error":"Invalid host."},403)
            return
        if self.path.split("?")[0] == "/api/status":
            self.send_json({"available":bool(COMPILER),"compiler":Path(COMPILER).name if COMPILER else None})
        elif self.path in ("/", "/index.html"):
            raw=(ROOT / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Cache-Control","no-cache")
            self.end_headers()
            self.wfile.write(raw)
        else:
            self.send_json({"error":"Not found."},404)

    def do_POST(self):
        if not self.valid_host() or self.path != "/api/run":
            self.send_json({"error":"Invalid endpoint."},403)
            return
        origin=self.headers.get("Origin")
        if origin not in (f"http://127.0.0.1:{PORT}",f"http://localhost:{PORT}"):
            self.send_json({"error":"Use the locally served website only."},403)
            return
        if self.headers.get("Content-Type","").split(";")[0] != "application/json":
            self.send_json({"error":"Invalid request type."},415)
            return
        try:
            length=int(self.headers.get("Content-Length","0"))
            if not 0 < length <= MAX_REQUEST:
                raise ValueError("Request too large or empty.")
            req=json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(req, dict):
                raise ValueError("Invalid JSON object.")
            self.send_json(judge(req.get("code"),req.get("tests")))
        except (ValueError, TypeError, UnicodeError) as exc:
            self.send_json({"error":str(exc)},400)
        except Exception as exc:
            self.send_json({"error":"Local service error: "+str(exc)},500)

if __name__ == "__main__":
    url=f"http://{HOST}:{PORT}"
    print("C++ Final Study | "+url)
    print("Compiler:",COMPILER or "not found. Install g++/clang++ and restart.")
    print("Run only code you trust. Stop with Ctrl+C.")
    try:
        server=HTTPServer((HOST,PORT),Handler)
        threading.Timer(0.7,lambda:webbrowser.open(url)).start()
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
