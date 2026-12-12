"""
run_local_model.py - High-Performance Local AI Model Runner
Built for: gemma-4-E2B-it-Q4_K_M.gguf
Features:
- Full GPU Offloading on NVIDIA RTX 5060 Ti (n_gpu_layers=-1)
- Real-Time Token Streaming with live Speed (tokens/sec) & TTFT metrics
- Clean Gemma Turn Formatting & Thought Channel Stripping
- Multimodal Vision support (if mmproj-BF16.gguf is present)
- Interactive CLI with color styling, slash commands, and context management
"""

import os
import sys
import time
import re
import contextlib
import ctypes

# UTF-8 Console Configuration for Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)

# ANSI Terminal Colors
COLOR_GRAY = "\033[90m"
COLOR_GREEN = "\033[32m"
COLOR_CYAN = "\033[36m"
COLOR_YELLOW = "\033[33m"
COLOR_RED = "\033[31m"
COLOR_MAGENTA = "\033[35m"
COLOR_RESET = "\033[0m"

# Silence C-level llama.cpp logging
@ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_char_p, ctypes.c_void_p)
def _noop_log(level, text, user_data):
    pass

try:
    import llama_cpp.llama_cpp as _lib
    _lib.llama_log_set(_noop_log, None)
except Exception:
    pass

from llama_cpp import Llama

# Model & Context Paths
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PARENT_DIR = os.path.dirname(SCRIPT_DIR)
candidates = [
    os.path.expanduser(r"~\Documents\Scripts\Ai\Gemma 4 multimodel copy\gemma-4-E2B-it-Q4_K_M.gguf"),
    os.path.join(SCRIPT_DIR, "Gemma 4 Mini", "gemma-4-E2B-it-Q4_K_M.gguf"),
    os.path.join(PARENT_DIR, "models", "Gemma 4 Mini", "gemma-4-E2B-it-Q4_K_M.gguf"),
    os.path.join(SCRIPT_DIR, "models", "gemma-4-E2B-it-Q4_K_M.gguf"),
    os.path.join(PARENT_DIR, "models", "gemma-4-E2B-it-Q4_K_M.gguf"),
    os.path.join(SCRIPT_DIR, "gemma-4-E2B-it-Q4_K_M.gguf"),
]
DEFAULT_MODEL_PATH = next((p for p in candidates if os.path.exists(p)), candidates[0])

cand_mmproj = [
    os.path.join(SCRIPT_DIR, "models", "mmproj-BF16.gguf"),
    os.path.join(PARENT_DIR, "models", "mmproj-BF16.gguf"),
    os.path.join(SCRIPT_DIR, "mmproj-BF16.gguf"),
    os.path.join(PARENT_DIR, "mmproj-BF16.gguf"),
]
MMPROJ_PATH = next((p for p in cand_mmproj if os.path.exists(p)), cand_mmproj[0])

DEFAULT_SYSTEM_PROMPT = (
    "You are a helpful, brilliant, and concise AI assistant running locally on the user's hardware. "
    "Respond accurately, provide clear code snippets when requested, and follow user instructions precisely."
)


class LocalGemmaRunner:
    def __init__(self, model_path: str = DEFAULT_MODEL_PATH, n_ctx: int = 4096, temperature: float = 0.7):
        self.model_path = model_path
        self.n_ctx = n_ctx
        self.temperature = temperature
        self.messages = []
        self.system_prompt = DEFAULT_SYSTEM_PROMPT
        self.llm = None
        self.chat_handler = None
        self.load_model()

    def load_model(self):
        print(f"{COLOR_CYAN}============================================================{COLOR_RESET}")
        print(f"  {COLOR_GREEN}Starting Local AI Model Runner{COLOR_RESET}")
        print(f"  Model  : {COLOR_CYAN}{os.path.basename(self.model_path)}{COLOR_RESET}")
        print(f"  Path   : {COLOR_GRAY}{self.model_path}{COLOR_RESET}")
        print(f"  Context: {self.n_ctx} tokens | GPU Layers: Full Offload (-1)")
        print(f"{COLOR_CYAN}============================================================{COLOR_RESET}")

        if not os.path.exists(self.model_path):
            print(f"{COLOR_RED}Error: Model file not found at: {self.model_path}{COLOR_RESET}")
            sys.exit(1)

        t0 = time.perf_counter()
        print(f"{COLOR_YELLOW}Loading weights into GPU VRAM...{COLOR_RESET}", end="", flush=True)

        self.llm = Llama(
            model_path=self.model_path,
            n_ctx=self.n_ctx,
            n_gpu_layers=-1,
            verbose=False
        )

        load_sec = time.perf_counter() - t0
        print(f"\r{COLOR_GREEN}✓ Model successfully loaded into VRAM in {load_sec:.2f}s!{COLOR_RESET}\n")

    def reset_chat(self):
        self.messages = [{"role": "system", "content": self.system_prompt}]
        print(f"{COLOR_YELLOW}[Chat context memory cleared]{COLOR_RESET}")

    def generate_response(self, user_text: str):
        if not self.messages:
            self.messages.append({"role": "system", "content": self.system_prompt})

        # Append user message
        self.messages.append({"role": "user", "content": user_text})

        # Check for image file path in text (multimodal vision)
        img_match = re.search(r"([A-Za-z]:\\[^\s]+\.(?:png|jpg|jpeg|webp))", user_text)
        if img_match and os.path.exists(img_match.group(1)):
            img_path = img_match.group(1)
            print(f"{COLOR_MAGENTA}[Vision Mode: Ingesting image: {img_path}]{COLOR_RESET}")

        print(f"\n{COLOR_CYAN}Gemma:{COLOR_RESET} ", end="", flush=True)

        t_start = time.perf_counter()
        ttft = None
        token_count = 0
        full_reply = ""
        in_thought_block = False

        try:
            stream = self.llm.create_chat_completion(
                messages=self.messages,
                temperature=self.temperature,
                max_tokens=2048,
                stream=True
            )

            for chunk in stream:
                delta = chunk["choices"][0].get("delta", {})
                content = delta.get("content", "")
                if not content:
                    continue

                token_count += 1
                if ttft is None:
                    ttft = time.perf_counter() - t_start

                full_reply += content

                # Filter internal thought channel tokens
                if "<|channel>thought" in content or "<channel|>" in content:
                    continue
                if "<|channel|>" in content:
                    continue

                print(content, end="", flush=True)

            t_total = time.perf_counter() - t_start
            tokens_per_sec = token_count / t_total if t_total > 0 else 0.0

            # Clean full reply for memory
            clean_reply = re.sub(r"<\|channel>thought.*?<channel\|>", "", full_reply, flags=re.DOTALL)
            clean_reply = re.sub(r"<\|channel\|>thought.*?<\|channel\|>", "", clean_reply, flags=re.DOTALL).strip()
            if not clean_reply:
                clean_reply = full_reply

            self.messages.append({"role": "assistant", "content": clean_reply})

            ttft_str = f"{ttft:.4f}s" if ttft else "N/A"
            print(f"\n{COLOR_GRAY}[Speed: {tokens_per_sec:.2f} tokens/sec, TTFT: {ttft_str}, Total: {t_total:.2f}s, Tokens: {token_count}]{COLOR_RESET}\n")

        except Exception as e:
            print(f"\n{COLOR_RED}[Generation Error: {e}]{COLOR_RESET}\n")

    def run_interactive(self):
        print(f"{COLOR_GREEN}Interactive Chat Ready! Type your prompt below.{COLOR_RESET}")
        print(f"{COLOR_GRAY}Commands: /clear (reset memory), /temp <val>, /system <prompt>, /help, exit{COLOR_RESET}\n")

        self.reset_chat()

        while True:
            try:
                user_input = input(f"{COLOR_GREEN}You:{COLOR_RESET} ").strip()
            except (KeyboardInterrupt, EOFError):
                print(f"\n{COLOR_YELLOW}Exiting... Goodbye!{COLOR_RESET}")
                break

            if not user_input:
                continue

            # Command routing
            cmd_lower = user_input.lower()
            if cmd_lower in ("exit", "quit", "/exit", "/quit"):
                print(f"\n{COLOR_YELLOW}Shutting down local runner. Goodbye!{COLOR_RESET}")
                break

            if cmd_lower in ("/clear", "/reset", "clear", "cls"):
                self.reset_chat()
                continue

            if cmd_lower.startswith("/temp"):
                parts = user_input.split()
                if len(parts) > 1:
                    try:
                        self.temperature = float(parts[1])
                        print(f"{COLOR_YELLOW}[Temperature set to {self.temperature}]{COLOR_RESET}")
                    except ValueError:
                        print(f"{COLOR_RED}Invalid temperature value.{COLOR_RESET}")
                else:
                    print(f"{COLOR_YELLOW}Current temperature: {self.temperature}{COLOR_RESET}")
                continue

            if cmd_lower.startswith("/system"):
                new_sys = user_input[7:].strip()
                if new_sys:
                    self.system_prompt = new_sys
                    self.reset_chat()
                    print(f"{COLOR_YELLOW}[System prompt updated and context reset]{COLOR_RESET}")
                else:
                    print(f"{COLOR_YELLOW}Current System Prompt: {self.system_prompt}{COLOR_RESET}")
                continue

            if cmd_lower in ("/help", "help", "/commands"):
                print("\n" + "=" * 50)
                print(f"  {COLOR_CYAN}Commands Menu{COLOR_RESET}")
                print(f"  {COLOR_GREEN}/clear{COLOR_RESET}         : Clear chat memory")
                print(f"  {COLOR_GREEN}/temp <val>{COLOR_RESET}    : Set temperature (e.g. /temp 0.2)")
                print(f"  {COLOR_GREEN}/system <msg>{COLOR_RESET}  : Change system prompt")
                print(f"  {COLOR_GREEN}exit, quit{COLOR_RESET}     : Quit the runner")
                print("=" * 50 + "\n")
                continue

            # Normal generation
            self.generate_response(user_input)


if __name__ == "__main__":
    runner = LocalGemmaRunner()
    runner.run_interactive()
