"""BLACKBOX_LLM_API=openai: answering through a llama-server whose model another service manages (the Orin's sc-llm).

A fake llama-server on loopback stands in for the real one; nothing leaves this machine.
"""
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import library  # noqa: E402

MODELS = {"object": "list", "data": [{"id": "gemma-4-E2B_q4_0-it.gguf", "object": "model", "owned_by": "llamacpp",
                                      "meta": {"n_params": 4628569635, "size": 3333699724}}]}


class FakeLlamaServer(BaseHTTPRequestHandler):
    requests = []
    reason = "stop"

    def log_message(self, *args):
        pass

    def _json(self, status, payload):
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/v1/models":
            return self._json(200, MODELS)
        self._json(404, {"error": {"message": "File Not Found"}})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append((self.path, body))
        if self.path != "/v1/chat/completions":
            return self._json(404, {"error": {"message": "File Not Found"}})
        timings = {"prompt_n": 40, "prompt_ms": 100.0, "predicted_n": 5, "predicted_ms": 50.0}
        if not body.get("stream"):
            return self._json(200, {"choices": [{"index": 0, "finish_reason": type(self).reason, "message": {
                "role": "assistant", "content": "Boil it for one minute. [1]", "reasoning_content": "hmm"}}],
                "timings": timings})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        events = [{"choices": [{"delta": {"reasoning_content": "thinking"}}]},
                  {"choices": [{"delta": {"content": "Boil it "}}]},
                  {"choices": [{"delta": {"content": "for one minute. [1]"}, "finish_reason": type(self).reason}],
                   "timings": timings}]
        for event in events:
            self._chunk(b"data: " + json.dumps(event).encode() + b"\n\n")
        self._chunk(b"data: [DONE]\n\n")
        self._chunk(b"")

    def _chunk(self, data: bytes):
        self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
        self.wfile.flush()


class OpenAIBackend(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeLlamaServer)
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeLlamaServer.requests = []
        FakeLlamaServer.reason = "stop"
        self.client = library.OpenAIClient(self.url)

    def test_factory_picks_the_backend_from_the_environment(self):
        with mock.patch.dict(os.environ, {"BLACKBOX_LLM_API": "openai"}):
            self.assertIsInstance(library.model_client(self.url), library.OpenAIClient)
        with mock.patch.dict(os.environ, {"BLACKBOX_LLM_API": ""}):
            client = library.model_client(self.url)
            self.assertIs(type(client), library.OllamaClient)
        with mock.patch.dict(os.environ, {"BLACKBOX_LLM_API": "cloud"}):
            with self.assertRaises(ValueError):
                library.model_client(self.url)

    def test_lists_only_the_loaded_model(self):
        models = self.client.models()
        self.assertEqual([m["name"] for m in models], ["gemma-4-E2B_q4_0-it:loaded"])
        self.assertEqual(models[0]["capabilities"], ["completion"])
        self.assertEqual(models[0]["size"], 3333699724)
        self.assertEqual(models[0]["parameters"], "4.6B")

    def test_plain_chat_strips_reasoning_and_never_asks_to_load_a_model(self):
        text, stats = self.client.chat("gemma-4-E2B_q4_0-it:loaded", [{"role": "user", "content": "water?"}],
                                       options={"temperature": 0.2, "num_ctx": 8192, "num_predict": 300})
        self.assertEqual(text, "Boil it for one minute. [1]")
        self.assertEqual(stats["done_reason"], "stop")
        self.assertEqual(stats["eval_count"], 5)
        self.assertEqual(stats["thinking_chars"], 3)
        path, body = FakeLlamaServer.requests[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(body["model"], "gemma-4-E2B_q4_0-it")
        self.assertEqual(body["max_tokens"], 300)
        for ollama_only in ("keep_alive", "options", "num_ctx", "think"):
            self.assertNotIn(ollama_only, body)

    def test_streamed_chat_reports_progress_and_the_cut_off(self):
        FakeLlamaServer.reason = "length"
        seen = []
        text, stats = self.client.chat("x:loaded", [{"role": "user", "content": "water?"}],
                                       options={"num_predict": 64}, progress=seen.append)
        self.assertEqual(text, "Boil it for one minute. [1]")
        self.assertEqual(stats["done_reason"], "length")
        self.assertEqual(stats["prompt_eval_count"], 40)
        self.assertEqual(seen[0]["phase"], "thinking")
        self.assertEqual(seen[-1]["phase"], "writing")
        self.assertTrue(FakeLlamaServer.requests[0][1]["stream"])

    def test_entailment_verifier_request_is_translated(self):
        # verify_entailment sends an Ollama-shaped body to _chat_stream: it must reach /v1/chat/completions with
        # thinking off and the JSON schema as response_format, and come back in Ollama's reply shape
        status, data = self.client._chat_stream(
            {"model": "x:loaded", "stream": True, "think": False, "format": {"type": "object"},
             "options": {"temperature": 0, "num_predict": 256}, "messages": [{"role": "user", "content": "[]"}]},
            30, None, None)
        self.assertEqual(status, 200)
        self.assertEqual(data["message"]["content"], "Boil it for one minute. [1]")
        path, body = FakeLlamaServer.requests[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(body["response_format"]["json_schema"]["schema"], {"type": "object"})
        self.assertEqual(body["max_tokens"], 256)
        self.assertNotIn("format", body)

    def test_no_embedding_model_means_keyword_ranking(self):
        with self.assertRaises(library.ServiceError):
            self.client.embed("x", ["a"])
        lib = library.Library(ollama_url=self.url)
        lib.ollama = self.client
        chat, embed = lib.pick_models(self.client.models())
        self.assertEqual(chat, "gemma-4-E2B_q4_0-it:loaded")
        self.assertIsNone(embed)

    def test_unreachable_server_is_a_service_error(self):
        client = library.OpenAIClient("http://127.0.0.1:1")
        with self.assertRaises(library.ServiceError):
            client.models()
        with self.assertRaises(library.ServiceError):
            client.chat("x", [{"role": "user", "content": "q"}], progress=lambda _: None)


if __name__ == "__main__":
    unittest.main()
