"""Stand-in for an OpenAI-format AI service. First call asks for the search tool, second writes a reply."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
MODE = {"long": False}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        last = body["messages"][-1]
        users = [m for m in body["messages"] if m["role"] == "user"]
        q = users[-1]["content"] if users else ""
        if last["role"] == "tool":
            got = json.loads(last["content"])
            bank = (got.get("closest_match") or {}).get("bank") or "none"
            text = f"The closest match is {bank}. The choice is yours. Please confirm the rate with the bank."
            if "LONG" in q: text = ("word " * 900).strip()
            msg = {"role": "assistant", "content": text}
        elif "Latur" in q:
            msg = {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "find_deposit_options",
                   "arguments": json.dumps({"amount": 300000, "tenure_months": 6, "profile": "senior", "place": "Latur"})}}]}
        elif "<img" in q:
            msg = {"role": "assistant", "content": '<img src=x onerror="window.__xss=1"><script>window.__xss=1</script> done'}
        else:
            msg = {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "find_deposit_options",
                   "arguments": json.dumps({"amount": 400000, "tenure_months": 24, "profile": "senior"})}}]}
        out = json.dumps({"choices": [{"message": msg}]}).encode()
        self.send_response(200); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out)
HTTPServer(("127.0.0.1", 8012), H).serve_forever()
