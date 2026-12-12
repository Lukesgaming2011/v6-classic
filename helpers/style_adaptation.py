"""
helpers/style_adaptation.py - Dynamic User Typing Style & Tone Morphing Engine for Gemma V6.

Observes the user's typing habits over time (casing preference, punctuation habits,
slang, shorthand, elongated words, and cadence) and dynamically guides Gemma to morph
her conversational tone to match the user's authentic vibe without sounding like a textbook.
"""

import os
import sys
import re
import json
import threading
import time
from typing import Dict, Any, List, Optional, Tuple

script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
if project_dir not in sys.path:
    sys.path.insert(0, project_dir)

PROFILE_PATH = os.path.join(project_dir, "data", "user_style_profile.json")

COMMON_SLANG_SET = {
    "u", "ur", "r", "tho", "nth", "meh", "sum", "lol", "lolll", "loll", "lmao",
    "bruh", "burh", "rnn", "xp", "plz", "pls", "wanna", "gonna", "gotta", "kinda",
    "nah", "yea", "yeah", "yep", "idk", "tbh", "ngl", "fr", "sup", "yo", "cuz",
    "bc", "nvm", "bro", "my guy", "dude"
}


class StyleAdaptationEngine:
    """
    Analyzes user typing signatures and maintains an evolving style profile
    to adapt Gemma's conversational responses to the user's writing style.
    """

    def __init__(self):
        self._lock = threading.RLock()
        self.is_enabled = True
        self.mirror_intensity = 0.85  # 0.0 (formal textbook) to 1.0 (full organic mirror)

        # Telemetry & metrics
        self.total_analyzed = 0
        self.lowercase_count = 0
        self.minimal_punct_count = 0
        self.elongated_word_count = 0
        self.slang_hits: Dict[str, int] = {}
        self.recent_turns_style: List[Dict[str, Any]] = []

        # Load persisted profile
        self._load_profile()

    def _load_profile(self):
        """Loads persistent user style profile from disk."""
        if os.path.exists(PROFILE_PATH):
            try:
                with open(PROFILE_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.is_enabled = data.get("is_enabled", True)
                    self.mirror_intensity = data.get("mirror_intensity", 0.85)
                    self.total_analyzed = data.get("total_analyzed", 0)
                    self.lowercase_count = data.get("lowercase_count", 0)
                    self.minimal_punct_count = data.get("minimal_punct_count", 0)
                    self.elongated_word_count = data.get("elongated_word_count", 0)
                    self.slang_hits = data.get("slang_hits", {})
            except Exception:
                pass

    def _save_profile(self):
        """Persists profile to disk."""
        try:
            os.makedirs(os.path.dirname(PROFILE_PATH), exist_ok=True)
            data = {
                "is_enabled": self.is_enabled,
                "mirror_intensity": self.mirror_intensity,
                "total_analyzed": self.total_analyzed,
                "lowercase_count": self.lowercase_count,
                "minimal_punct_count": self.minimal_punct_count,
                "elongated_word_count": self.elongated_word_count,
                "slang_hits": self.slang_hits,
                "last_updated": time.strftime("%Y-%m-%d %H:%M:%S")
            }
            with open(PROFILE_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    def analyze_message(self, text: str):
        """
        Extracts typing style metrics from a single incoming user prompt in sub-1ms.
        """
        raw = text.strip()
        if not raw or raw.startswith("/") or len(raw) < 2:
            return

        with self._lock:
            self.total_analyzed += 1

            # 1. Lowercase vs Proper Casing
            # Count alphabetical characters
            alpha_chars = [c for c in raw if c.isalpha()]
            if alpha_chars:
                lower_ratio = sum(1 for c in alpha_chars if c.islower()) / len(alpha_chars)
                if lower_ratio > 0.85 and not raw[0].isupper():
                    self.lowercase_count += 1

            # 2. Punctuation Style
            # Check if sentence lacks standard ending punctuation (. ! ?)
            has_terminal_punct = raw.endswith(('.', '!', '?', '...'))
            has_mid_punct = bool(re.search(r'[,;:]', raw))
            is_minimal_punct = not has_terminal_punct and not has_mid_punct
            if is_minimal_punct:
                self.minimal_punct_count += 1

            # 3. Trailing / Elongated letters (e.g. 'finee', 'lolll', 'sooo')
            words = re.findall(r'\b[a-zA-Z]+\b', raw.lower())
            has_elongated = any(re.search(r'([a-zA-Z])\1{2,}', w) or re.search(r'(ee|oo|yy)$', w) for w in words)
            if has_elongated:
                self.elongated_word_count += 1

            # 4. Slang & Shorthand Frequency
            for w in words:
                if w in COMMON_SLANG_SET:
                    self.slang_hits[w] = self.slang_hits.get(w, 0) + 1

            # Record turn snapshot
            self.recent_turns_style.append({
                "is_lowercase": lower_ratio > 0.85 if alpha_chars else False,
                "is_minimal_punct": is_minimal_punct,
                "has_elongated": has_elongated,
                "word_count": len(words)
            })
            if len(self.recent_turns_style) > 30:
                self.recent_turns_style.pop(0)

            # Auto-save every 5 analyzed messages
            if self.total_analyzed % 5 == 0:
                self._save_profile()

    def get_style_metrics(self) -> Dict[str, Any]:
        """Calculates current stylistic tendencies and ratios."""
        with self._lock:
            total = max(1, self.total_analyzed)
            # Use rolling recent window if available, blended with lifetime counts
            if self.recent_turns_style:
                recent_total = len(self.recent_turns_style)
                recent_lower = sum(1 for t in self.recent_turns_style if t["is_lowercase"]) / recent_total
                recent_punct = sum(1 for t in self.recent_turns_style if t["is_minimal_punct"]) / recent_total
                recent_elong = sum(1 for t in self.recent_turns_style if t["has_elongated"]) / recent_total
                avg_words = sum(t["word_count"] for t in self.recent_turns_style) / recent_total
            else:
                recent_lower = self.lowercase_count / total
                recent_punct = self.minimal_punct_count / total
                recent_elong = self.elongated_word_count / total
                avg_words = 12.0

            # Formality score: 0.0 (ultra chill / text chat) to 1.0 (formal academic)
            informal_signals = (recent_lower * 0.45) + (recent_punct * 0.35) + (min(1.0, recent_elong * 2.0) * 0.20)
            formality_score = max(0.05, min(0.95, 1.0 - informal_signals))

            top_slang = sorted(self.slang_hits.items(), key=lambda x: x[1], reverse=True)[:8]

            return {
                "total_messages": self.total_analyzed,
                "lowercase_ratio": round(recent_lower, 2),
                "minimal_punct_ratio": round(recent_punct, 2),
                "elongated_ratio": round(recent_elong, 2),
                "formality_score": round(formality_score, 2),
                "avg_words_per_turn": round(avg_words, 1),
                "top_slang": [w for w, _ in top_slang],
                "is_enabled": self.is_enabled,
                "mirror_intensity": self.mirror_intensity
            }

    def get_prompt_directive(self, user_input: str = "") -> str:
        """
        Builds a tailored prompt directive for the current turn based on the user's
        evolved style profile and current prompt casing.
        """
        with self._lock:
            if not self.is_enabled or self.mirror_intensity <= 0.05:
                return ""

            metrics = self.get_style_metrics()
            formality = metrics["formality_score"]
            lower_ratio = metrics["lowercase_ratio"]
            minimal_punct = metrics["minimal_punct_ratio"]
            top_slang = metrics["top_slang"]

            # Check if this specific turn is explicitly lowercase
            raw_input = user_input.strip()
            is_turn_lowercase = (
                raw_input and not raw_input[0].isupper() and
                sum(1 for c in raw_input if c.islower()) >= max(1, int(len([c for c in raw_input if c.isalpha()]) * 0.8))
            )

            # Build adaptive style guidelines
            guidelines = []

            # If user has a strong casual lowercase habit or this message is lowercase
            if is_turn_lowercase or lower_ratio >= 0.50:
                guidelines.append(
                    "Casing: Relax textbook capitalization. Use natural casual casing (lowercase or soft sentence starts) "
                    "rather than stiff formal title case."
                )

            # Punctuation styling
            if minimal_punct >= 0.45:
                guidelines.append(
                    "Punctuation: Avoid rigid, heavy punctuation (e.g. avoid em-dashes (--) and trailing periods on short phrases). "
                    "Keep the delivery relaxed and conversational."
                )

            # Slang & Shorthand style guidance (with strict anti-parroting)
            if top_slang:
                slang_sample = ", ".join(f"'{s}'" for s in top_slang[:4])
                guidelines.append(
                    f"Cadence: The user uses informal phrasing like {slang_sample}. "
                    "Match this cadence naturally without repeating the user's exact sentences."
                )

            # Brevity / conversational length
            if metrics["avg_words_per_turn"] <= 8:
                guidelines.append("Length: Keep replies punchy, natural, and concise—fit the quick chat rhythm.")

            if not guidelines:
                return ""

            joined = " ".join(guidelines)
            return (
                f"\n[Adaptive Tone & Typing Style (Formality: {formality:.2f})]: "
                f"The user's writing style is casual and informal. {joined} "
                "Do NOT sound like an academic paper or customer support bot - talk like a close, smart friend who shares the vibe. "
                "Never repeat the user's previous messages or questions word-for-word. "
                "Never prepend speaker tags like 'Gemma:' or 'You:'—the terminal interface prints 'You:' and 'Gemma:' automatically."
            )

    def reset_profile(self):
        """Resets the style profile back to defaults."""
        with self._lock:
            self.is_enabled = True
            self.mirror_intensity = 0.85
            self.total_analyzed = 0
            self.lowercase_count = 0
            self.minimal_punct_count = 0
            self.elongated_word_count = 0
            self.slang_hits.clear()
            self.recent_turns_style.clear()
            self._save_profile()


# Singleton engine instance
style_engine = StyleAdaptationEngine()
