import os
import json
import re
import datetime
import math
import threading


from helpers import vector_memory

#/fact <statement>: Manually store a fact about yourself (e.g. /fact My name is Alex).
#/learn <problem> -> <solution>: Log a programming learning manually
#/learn py_compile fails -> use python -m py_compile).
#/memory
MEMORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "memory.json")

from helpers.persistent_lock import PersistentLock
_LOCK = PersistentLock(lambda: MEMORY_FILE+'.lock')

_EMPTY = {
    "user_facts": [],
    "preferences": [],
    "interests": [],
    "moods": [],
    "relationships": [],
    "events": [],
    "learnings": [],
    "past_conversations": []
}

def _ensure_keys(data: dict) -> dict:
    for key in _EMPTY:
        if key not in data:
            data[key] = []
    return data

def load_memory() -> dict:
    with _LOCK:
        if not os.path.exists(MEMORY_FILE):
            return {k: list(v) for k, v in _EMPTY.items()}
        try:
            with open(MEMORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return _ensure_keys(data)
        except Exception:
            return {k: list(v) for k, v in _EMPTY.items()}

def _atomic_json_dump(filepath: str, data):
    """Safely writes JSON to a temporary file before atomically replacing the target."""
    temp_file = filepath + ".tmp"
    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
    os.replace(temp_file, filepath)

def save_memory(data: dict):
    with _LOCK:
        try:
            _atomic_json_dump(MEMORY_FILE, data)
        except Exception:
            pass

# ---- Writers ----

def add_fact(fact: str) -> str:
    with _LOCK:
        data = load_memory()
        fact_clean = fact.strip()
        if fact_clean not in data["user_facts"]:
            data["user_facts"].append(fact_clean)
            save_memory(data)
            return f"Fact saved: '{fact_clean}'"
        return "Fact already remembered."

def add_preference(preference: str) -> str:
    """Save a user preference (likes/dislikes about anything)."""
    with _LOCK:
        data = load_memory()
        pref_clean = preference.strip()
        if pref_clean not in data["preferences"]:
            data["preferences"].append(pref_clean)
            # Keep last 40
            data["preferences"] = data["preferences"][-40:]
            save_memory(data)
            return f"Preference saved: '{pref_clean}'"
        return "Preference already remembered."

def add_interest(interest: str) -> str:
    """Save a user interest or hobby."""
    with _LOCK:
        data = load_memory()
        interest_clean = interest.strip()
        if interest_clean not in data["interests"]:
            data["interests"].append(interest_clean)
            data["interests"] = data["interests"][-30:]
            save_memory(data)
            return f"Interest saved: '{interest_clean}'"
        return "Interest already remembered."

def add_mood(mood: str) -> str:
    """Record current mood/emotional state with timestamp."""
    with _LOCK:
        data = load_memory()
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %I:%M %p")
        entry = f"[{timestamp}] {mood.strip()}"
        data["moods"].append(entry)
        # Keep last 10 mood entries
        data["moods"] = data["moods"][-10:]
        save_memory(data)
        return f"Mood noted: '{mood.strip()}'"

def add_relationship(person: str) -> str:
    """Save a note about someone in the user's life."""
    with _LOCK:
        data = load_memory()
        person_clean = person.strip()
        if person_clean not in data["relationships"]:
            data["relationships"].append(person_clean)
            data["relationships"] = data["relationships"][-20:]
            save_memory(data)
            return f"Relationship noted: '{person_clean}'"
        return "Relationship already remembered."

def add_event(event: str) -> str:
    """Save a notable event or thing that happened in the user's life."""
    with _LOCK:
        data = load_memory()
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %I:%M %p")
        entry = f"[{timestamp}] {event.strip()}"
        data["events"].append(entry)
        data["events"] = data["events"][-20:]
        save_memory(data)
        return f"Event noted: '{event.strip()}'"

def add_learning(problem: str, solution: str) -> str:
    with _LOCK:
        data = load_memory()
        prob_clean = problem.strip()
        sol_clean = solution.strip()
        
        # Extract keywords for simple offline search
        combined = (prob_clean + " " + sol_clean).lower()
        words = re.findall(r'\b[a-z]{3,}\b', combined)
        stopwords = {"the", "and", "for", "with", "this", "that", "from", "your", "will", "have"}
        keywords = list(set(words) - stopwords)
        
        # Check duplicate
        for learn in data["learnings"]:
            if learn["problem"] == prob_clean:
                learn["solution"] = sol_clean
                learn["keywords"] = keywords
                learn["timestamp"] = datetime.datetime.now().isoformat()
                save_memory(data)
                return f"Learning updated for problem: '{prob_clean}'"
                
        new_learning = {
            "problem": prob_clean,
            "solution": sol_clean,
            "keywords": keywords,
            "timestamp": datetime.datetime.now().isoformat()
        }
        data["learnings"].append(new_learning)
        save_memory(data)
        return f"Learning saved: '{prob_clean}' -> '{sol_clean}'"

def add_session_summary(summary: str, topics: list = None):
    with _LOCK:
        data = load_memory()
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %I:%M %p")
        entry = {
            "timestamp": timestamp,
            "summary": summary.strip(),
            "topics": topics or []
        }
        data["past_conversations"].append(entry)
        # Keep last 25 past conversations for search indexing
        data["past_conversations"] = data["past_conversations"][-25:]
        save_memory(data)

# ---- Retrieval ----

def _score_text(text: str, query_words: set) -> int:
    if not text:
        return 0
    text_words = set(re.findall(r'\b[a-z]{3,}\b', str(text).lower()))
    return len(query_words.intersection(text_words))

def compute_time_decay_score(base_score: float, timestamp_str: str, decay_lambda: float = 0.05) -> float:
    """
    Computes time-decay importance score: S(t) = S_0 * e^(-lambda * t_days)
    """
    if not timestamp_str:
        return base_score
    try:
        dt = datetime.datetime.strptime(timestamp_str, "%Y-%m-%d %H:%M:%S")
        days_passed = max(0.0, (datetime.datetime.now() - dt).total_seconds() / 86400.0)
        decay = math.exp(-decay_lambda * days_passed)
        return base_score * decay
    except Exception:
        return base_score

def retrieve_memories(query: str = "", limit: int = 5, *, for_context: bool = True) -> dict:
    with _LOCK:
        data = load_memory()
        query_str = (query or "").strip()

        if not query_str:
            return {
                "user_facts": data.get("user_facts", [])[:10],
                "preferences": data.get("preferences", [])[:10],
                "interests": data.get("interests", [])[:10],
                "moods": data.get("moods", [])[-3:],
                "relationships": data.get("relationships", [])[:5],
                "events": data.get("events", [])[-5:],
                "relevant_learnings": data.get("learnings", [])[-5:],
                "relevant_past_conversations": data.get("past_conversations", [])[-3:],
                "recent_past_conversations": data.get("past_conversations", [])[-2:],
                "past_conversations": data.get("past_conversations", [])
            }

        def search(category, text_key=None):
            return vector_memory.vector_index.rank_items(
                query_str, data.get(category, []), text_key=text_key, top_k=limit, legacy=not for_context)

        lower_q = query_str.lower()
        facts = search("user_facts")
        if not facts and re.fullmatch(r"(?:what(?: is|'s) my name|what do you call me)[?.!]*", lower_q):
            facts = [fact for fact in data.get("user_facts", [])
                     if isinstance(fact, str) and re.match(r"(?:my name is|i am called)\b", fact, re.I)][:1]
        asks_about_people = any(k in lower_q for k in ("friend", "relationship", "who is", "people"))
        relationships = (search("relationships") if for_context else data.get("relationships", [])) if asks_about_people else []

        return {
            "user_facts": facts[:3],
            "preferences": search("preferences")[:3],
            "interests": search("interests")[:3],
            "moods": data.get("moods", [])[-1:] if any(k in lower_q for k in ("feel", "mood", "doing", "how are")) else [],
            "relationships": relationships[:2],
            "events": data.get("events", [])[-2:] if any(k in lower_q for k in ("what happened", "event", "yesterday", "recently")) else [],
            "relevant_learnings": search("learnings")[:2],
            "relevant_past_conversations": search("past_conversations", "summary")[:1],
            "recent_past_conversations": [],
            "past_conversations": []
        }

def format_memory_context(query: str) -> str:
    """Formats relevant memory entries into a clean context block for LLM prompt injection."""
    if not query or len(query.strip()) < 3:
        return ""
    lower = query.strip().lower()
    if lower in ("hi", "hello", "hey", "yo", "good morning", "good evening", "good afternoon", "bye", "exit", "quit"):
        return ""

    mem = retrieve_memories(query)
    kg_context = query_knowledge_graph(query)
    lines = []
    
    if kg_context:
        lines.append(kg_context)

    if mem.get("user_facts"):
        lines.append("- RELEVANT FACTS: " + "; ".join(mem["user_facts"]))
    if mem.get("preferences"):
        lines.append("- PREFERENCES: " + "; ".join(mem["preferences"]))
    if mem.get("interests"):
        lines.append("- INTERESTS: " + "; ".join(mem["interests"]))
    if mem.get("relationships"):
        lines.append("- PEOPLE: " + "; ".join(mem["relationships"]))
    if mem.get("moods"):
        lines.append("- RECENT MOOD: " + "; ".join(mem["moods"]))
    if mem.get("relevant_learnings"):
        learn_strs = [f"{l['problem']} -> {l['solution']}" for l in mem["relevant_learnings"]]
        lines.append("- CODE LEARNINGS: " + " | ".join(learn_strs))
    if mem.get("relevant_past_conversations"):
        formatted_past = [p.get('summary', '') if isinstance(p, dict) else str(p) for p in mem["relevant_past_conversations"]]
        lines.append("- PAST CONTEXT: " + " | ".join(formatted_past))

    if not lines:
        return ""
    return "\n[RECALLED MEMORY CONTEXT]\n" + "\n".join(lines) + "\n"

def get_greeting() -> str:
    with _LOCK:
        now = datetime.datetime.now()
        hour = now.hour
        if hour < 12:
            greeting = "Good morning"
        elif hour < 17:
            greeting = "Good afternoon"
        else:
            greeting = "Good evening"
            
        data = load_memory()
        name = "User"  # default
        for fact in data.get("user_facts", []):
            match = re.search(r"name (?:is|'s)\s+([a-zA-Z]+)", fact, re.IGNORECASE)
            if match:
                name = match.group(1)
                break
        return f"{greeting}, {name}"


# ---- User Rules & Persona Adaptation ----

RULES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "user_rules.json")
KG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "knowledge_graph.json")
LAST_INTERACTION_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "last_interaction.json")

def load_user_rules() -> list:
    with _LOCK:
        if not os.path.exists(RULES_FILE):
            return []
        try:
            with open(RULES_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("rules", [])
        except Exception:
            return []

def add_user_rule(rule_text: str) -> str:
    """Saves a learned user rule/preference constraint (e.g. 'Don't use inline comments in Python')."""
    with _LOCK:
        rule_clean = rule_text.strip()
        if not rule_clean:
            return "Error: Empty rule."
        
        rules = load_user_rules()
        if rule_clean not in rules:
            rules.append(rule_clean)
            try:
                _atomic_json_dump(RULES_FILE, {"rules": rules})
                return f"Saved persona rule: '{rule_clean}'"
            except Exception as e:
                return f"Error saving rule: {e}"
        return "Rule already remembered."

def get_formatted_user_rules() -> str:
    rules = load_user_rules()
    if not rules:
        return ""
    lines = ["DYNAMIC USER RULES & ADAPTATION GUIDELINES:"]
    for idx, r in enumerate(rules, 1):
        lines.append(f"  {idx}. {r}")
    return "\n".join(lines)


# ---- Entity Knowledge Graph Memory ----

def load_knowledge_graph() -> dict:
    with _LOCK:
        if not os.path.exists(KG_FILE):
            return {"entities": {}, "relationships": []}
        try:
            with open(KG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"entities": {}, "relationships": []}

def save_knowledge_graph(kg_data: dict):
    with _LOCK:
        try:
            _atomic_json_dump(KG_FILE, kg_data)
        except Exception:
            pass

def add_entity(entity_name: str, entity_type: str = "Concept", attributes: dict = None) -> str:
    with _LOCK:
        kg = load_knowledge_graph()
        name_clean = entity_name.strip()
        if not name_clean:
            return "Error: Entity name required."
            
        entities = kg.get("entities", {})
        if name_clean not in entities:
            entities[name_clean] = {
                "type": entity_type,
                "attributes": attributes or {},
                "relations": []
            }
        else:
            if attributes:
                entities[name_clean]["attributes"].update(attributes)
            if entity_type:
                entities[name_clean]["type"] = entity_type
                
        kg["entities"] = entities
        save_knowledge_graph(kg)
        return f"Entity '{name_clean}' ({entity_type}) saved in Knowledge Graph."

def add_graph_relationship(source: str, relation: str, target: str) -> str:
    with _LOCK:
        kg = load_knowledge_graph()
        src_clean = source.strip()
        rel_clean = relation.strip().lower()
        tgt_clean = target.strip()
        
        if not src_clean or not tgt_clean:
            return "Error: Source and target entities required."
            
        entities = kg.get("entities", {})
        if src_clean not in entities:
            entities[src_clean] = {"type": "Entity", "attributes": {}, "relations": []}
        if tgt_clean not in entities:
            entities[tgt_clean] = {"type": "Entity", "attributes": {}, "relations": []}
            
        rel_entry = {"relation": rel_clean, "target": tgt_clean}
        if rel_entry not in entities[src_clean].get("relations", []):
            entities[src_clean].setdefault("relations", []).append(rel_entry)
            
        rel_list = kg.get("relationships", [])
        graph_rel = {"source": src_clean, "relation": rel_clean, "target": tgt_clean}
        if graph_rel not in rel_list:
            rel_list.append(graph_rel)
            
        kg["entities"] = entities
        kg["relationships"] = rel_list
        save_knowledge_graph(kg)
        return f"Knowledge Graph relationship added: ({src_clean}) --[{rel_clean}]--> ({tgt_clean})"

def query_knowledge_graph(query_str: str) -> str:
    """Queries the Entity Knowledge Graph for entities and relationships relevant to query_str."""
    kg = load_knowledge_graph()
    entities = kg.get("entities", {})
    relationships = kg.get("relationships", [])
    
    if not entities:
        return ""
        
    query_lower = query_str.lower().strip()
    matched_lines = []
    
    for ent_name, ent_info in entities.items():
        if ent_name.lower() in query_lower or any(word in query_lower for word in ent_name.lower().split() if len(word) >= 3):
            e_type = ent_info.get("type", "Entity")
            attrs = ent_info.get("attributes", {})
            prefs = ent_info.get("preferences", [])
            
            attr_str = ", ".join([f"{k}: {v}" for k, v in attrs.items()]) if attrs else ""
            pref_str = "Preferences: " + "; ".join(prefs) if prefs else ""
            
            info_parts = [p for p in [attr_str, pref_str] if p]
            info_desc = f" ({' | '.join(info_parts)})" if info_parts else ""
            
            matched_lines.append(f"• Entity [{ent_name}] ({e_type}){info_desc}")
            
            for rel in ent_info.get("relations", []):
                matched_lines.append(f"  - Relation: {ent_name} --[{rel.get('relation')}]--> {rel.get('target')}")

    for r in relationships:
        s, rel, t = r.get("source", ""), r.get("relation", ""), r.get("target", "")
        if s.lower() in query_lower or t.lower() in query_lower:
            rel_str = f"  - Graph Link: {s} --[{rel}]--> {t}"
            if rel_str not in matched_lines:
                matched_lines.append(rel_str)
                
    if not matched_lines:
        return ""
        
    return "STRUCTURED KNOWLEDGE GRAPH CONTEXT:\n" + "\n".join(matched_lines[:12])


# ---- Session Time Tracking ----

def get_time_elapsed_since_last_interaction() -> str:
    with _LOCK:
        if not os.path.exists(LAST_INTERACTION_FILE):
            return "First session / Just started"
        try:
            with open(LAST_INTERACTION_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                last_ts = data.get("last_timestamp")
                if not last_ts:
                    return "First session / Just started"
                    
                dt_last = datetime.datetime.fromisoformat(last_ts)
                now = datetime.datetime.now()
                diff_sec = max(0, int((now - dt_last).total_seconds()))
                
                if diff_sec < 60:
                    return "Just now (under 1 minute ago)"
                elif diff_sec < 3600:
                    mins = diff_sec // 60
                    return f"{mins} minute{'s' if mins > 1 else ''} ago"
                elif diff_sec < 86400:
                    hours = diff_sec // 3600
                    mins = (diff_sec % 3600) // 60
                    if mins > 0:
                        return f"{hours} hour{'s' if hours > 1 else ''} {mins} min{'s' if mins > 1 else ''} ago"
                    return f"{hours} hour{'s' if hours > 1 else ''} ago"
                else:
                    days = diff_sec // 86400
                    hours = (diff_sec % 86400) // 3600
                    return f"{days} day{'s' if days > 1 else ''} {hours} hr{'s' if hours > 1 else ''} ago"
        except Exception:
            return "First session / Just started"

def update_last_interaction_timestamp():
    with _LOCK:
        try:
            now_iso = datetime.datetime.now().isoformat()
            _atomic_json_dump(LAST_INTERACTION_FILE, {"last_timestamp": now_iso})
        except Exception:
            pass

def delete_memory_item(category: str, index: int) -> tuple:
    """
    Deletes a specific memory item by category and 1-based index.
    Categories: 'fact', 'preference', 'interest', 'mood', 'relationship', 'event', 'learning', 'rule'
    """
    with _LOCK:
        cat_lower = category.lower().strip()
        idx = int(index) - 1

        # Handle user rules
        if cat_lower in ("rule", "rules"):
            rules = load_user_rules()
            if 0 <= idx < len(rules):
                removed = rules.pop(idx)
                _atomic_json_dump(RULES_FILE, {"rules": rules})
                return True, f"Removed rule #{index}: '{removed}'"
            return False, f"Rule index #{index} out of range (1 to {len(rules)})."

        data = load_memory()
        cat_map = {
            "fact": "user_facts", "facts": "user_facts", "user_facts": "user_facts",
            "preference": "preferences", "preferences": "preferences", "pref": "preferences",
            "interest": "interests", "interests": "interests",
            "mood": "moods", "moods": "moods",
            "relationship": "relationships", "relationships": "relationships",
            "event": "events", "events": "events",
            "learning": "learnings", "learnings": "learnings"
        }

        target_key = cat_map.get(cat_lower)
        if not target_key or target_key not in data:
            valid_cats = ", ".join(["facts", "preferences", "interests", "moods", "relationships", "events", "learnings", "rules"])
            return False, f"Unknown memory category '{category}'. Valid categories: {valid_cats}."

        items = data[target_key]
        if 0 <= idx < len(items):
            removed = items.pop(idx)
            save_memory(data)
            rem_str = f"{removed['problem']} -> {removed['solution']}" if isinstance(removed, dict) and "problem" in removed else str(removed)
            return True, f"Removed {target_key} #{index}: '{rem_str}'"
        return False, f"Index #{index} out of range (1 to {len(items)} items in {target_key})."

def get_memory_summary_dict(query: str = "") -> dict:
    """Returns a consolidated dictionary of all memory categories for dashboard rendering."""
    with _LOCK:
        data = load_memory()
        rules = load_user_rules()
        kg = load_knowledge_graph()

        if query:
            filtered = retrieve_memories(query, limit=15, for_context=False)
            return {
                "user_facts": filtered.get("user_facts", []),
                "preferences": filtered.get("preferences", []),
                "interests": filtered.get("interests", []),
                "moods": filtered.get("moods", []),
                "relationships": filtered.get("relationships", []),
                "events": filtered.get("events", []),
                "learnings": filtered.get("relevant_learnings", []),
                "rules": [r for r in rules if query.lower() in r.lower()] or rules,
                "knowledge_graph": kg,
                "is_filtered": True,
                "query": query
            }

        return {
            "user_facts": data.get("user_facts", []),
            "preferences": data.get("preferences", []),
            "interests": data.get("interests", []),
            "moods": data.get("moods", []),
            "relationships": data.get("relationships", []),
            "events": data.get("events", []),
            "learnings": data.get("learnings", []),
            "rules": rules,
            "knowledge_graph": kg,
            "is_filtered": False,
            "query": ""
        }

ARCHIVE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "memory_archive.json")

def reconcile_and_deduplicate_memories() -> dict:
    """
    Scans user_facts and preferences for duplicates, case-variants, and semantic contradictions.
    Retains the latest facts, archives superseded ones to data/memory_archive.json,
    and saves the cleaned memory.json.
    Returns: dict with summary of actions taken.
    """
    with _LOCK:
        data = load_memory()
        archived_count = 0
        archived_items = []

        for category in ["user_facts", "preferences", "interests"]:
            items = data.get(category, [])
            if not items:
                continue

            cleaned = []
            seen_normalized = set()
            # Walk from newest to oldest so newer facts supersede older ones
            for item in reversed(items):
                norm = re.sub(r'[^a-z0-9 ]', '', str(item).lower()).strip()
                if norm in seen_normalized:
                    archived_items.append({"category": category, "item": item, "reason": "duplicate"})
                    archived_count += 1
                    continue

                # Check for property contradictions (e.g. "prefers dark mode" vs "prefers light mode")
                pref_match = re.match(r'^(prefers?|likes?|dislikes?|favorite|lives in|location is|name is)\s+(.*)', norm)
                conflict = False
                if pref_match:
                    prop_prefix = pref_match.group(1)
                    for existing_norm in seen_normalized:
                        if existing_norm.startswith(prop_prefix + " "):
                            conflict = True
                            break

                if conflict:
                    archived_items.append({"category": category, "item": item, "reason": "superseded_contradiction"})
                    archived_count += 1
                    continue

                seen_normalized.add(norm)
                cleaned.append(item)

            cleaned.reverse()
            data[category] = cleaned

        if archived_items:
            save_memory(data)
            try:
                os.makedirs(os.path.dirname(ARCHIVE_FILE), exist_ok=True)
                existing_archive = []
                if os.path.exists(ARCHIVE_FILE):
                    with open(ARCHIVE_FILE, "r", encoding="utf-8") as af:
                        existing_archive = json.load(af)
                existing_archive.extend(archived_items)
                with open(ARCHIVE_FILE, "w", encoding="utf-8") as af:
                    json.dump(existing_archive, af, indent=2)
            except Exception:
                pass

        return {
            "archived_count": archived_count,
            "archived_items": archived_items
        }


