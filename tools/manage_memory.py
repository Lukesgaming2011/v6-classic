import os
import sys

# Append V5 parent folder to sys.path to import helpers package
script_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(script_dir)
if parent_dir not in sys.path:
    sys.path.append(parent_dir)

from helpers import memory_helpers

name = "manage_memory"
description = (
    "Saves information to the persistent long-term memory database. "
    "Use this proactively whenever the user shares something worth remembering — "
    "their name, what they like or dislike, their mood, hobbies, people in their life, "
    "things happening in their life, or coding mistakes and fixes. "
    "The more you save, the more personal and continuous future conversations become."
)
arguments = """\
  action: What type of memory to save. Options:
    save_fact        - A core factual detail about the user (name, age, job, username, location preference, etc.)
    save_preference  - Something the user likes or dislikes (music genre, food, apps, habits, aesthetics, etc.)
    save_interest    - A hobby, passion, topic, or activity the user is into
    save_mood        - The user's current emotional state or how they said they're feeling
    save_relationship - A note about someone in the user's life (friend, family member, etc.)
    save_event       - A notable thing that happened or is happening in the user's life
    save_learning    - A coding/technical mistake and how to fix it (for dev sessions)
    search_experience - Search verified technical lessons; query is required.
  fact: Text of the fact (used with save_fact).
  preference: Text of the preference (used with save_preference).
  interest: Text of the interest (used with save_interest).
  mood: Description of the mood/feeling (used with save_mood).
  relationship: Description of the person (used with save_relationship).
  event: Description of the event (used with save_event).
  problem: Description of the bug/mistake (used with save_learning).
  solution: The fix or solution (used with save_learning).
  query: Technical task or mistake to search (used with search_experience).
"""

import threading

_SYNC_TIMER = None
_SYNC_LOCK = threading.Lock()

def _trigger_rome_weight_sync(delay: float = 0.8):
    """Debounced asynchronous infusion of newly saved facts into model weights via ROME/MEMIT."""
    global _SYNC_TIMER
    with _SYNC_LOCK:
        if _SYNC_TIMER is not None:
            try:
                _SYNC_TIMER.cancel()
            except Exception:
                pass
        def _worker():
            try:
                from helpers import rome_rewriter
                rome_rewriter.rome_rewriter.sync_memory_to_weights(scale=1.0)
            except Exception:
                pass
        _SYNC_TIMER = threading.Timer(delay, _worker)
        _SYNC_TIMER.daemon = True
        _SYNC_TIMER.start()


def execute(args):
    action = args.get("action", "").lower().strip()

    if not action:
        return "Error: 'action' is required."

    res = None
    if action == "save_fact":
        fact = args.get("fact", "").strip()
        if not fact:
            return "Error: 'fact' is required for save_fact."
        res = memory_helpers.add_fact(fact)

    elif action == "save_preference":
        preference = args.get("preference", "").strip()
        if not preference:
            return "Error: 'preference' is required for save_preference."
        res = memory_helpers.add_preference(preference)

    elif action == "save_interest":
        interest = args.get("interest", "").strip()
        if not interest:
            return "Error: 'interest' is required for save_interest."
        res = memory_helpers.add_interest(interest)

    elif action == "save_mood":
        mood = args.get("mood", "").strip()
        if not mood:
            return "Error: 'mood' is required for save_mood."
        res = memory_helpers.add_mood(mood)

    elif action == "save_relationship":
        relationship = args.get("relationship", "").strip()
        if not relationship:
            return "Error: 'relationship' is required for save_relationship."
        res = memory_helpers.add_relationship(relationship)

    elif action == "save_event":
        event = args.get("event", "").strip()
        if not event:
            return "Error: 'event' is required for save_event."
        res = memory_helpers.add_event(event)

    elif action == "save_learning":
        problem = args.get("problem", "").strip()
        solution = args.get("solution", "").strip()
        if not problem:
            return "Error: 'problem' is required for save_learning."
        if not solution:
            return "Error: 'solution' is required for save_learning."
        from helpers import experience_memory
        ident=experience_memory.default_store().record(problem,solution,args.get('tags',()),source='model-proposed learning')
        return f"Proposed experience saved: {ident}. It will not be injected as a verified fix until supported by test evidence."

    elif action == "search_experience":
        import json
        from helpers import experience_memory
        query=str(args.get('query','')).strip()
        if not query:return "Error: 'query' is required."
        return json.dumps(experience_memory.default_store().search(query),ensure_ascii=False)

    elif action in ("save_rule", "save_guideline"):
        rule = args.get("rule", args.get("guideline", "")).strip()
        if not rule:
            return "Error: 'rule' text is required for save_rule."
        res = memory_helpers.add_user_rule(rule)

    elif action == "save_entity":
        entity_name = args.get("name", args.get("entity", "")).strip()
        entity_type = args.get("type", "Concept").strip()
        if not entity_name:
            return "Error: 'name' is required for save_entity."
        res = memory_helpers.add_entity(entity_name, entity_type=entity_type)

    elif action in ("save_graph_link", "save_graph_relation"):
        source = args.get("source", "").strip()
        relation = args.get("relation", "").strip()
        target = args.get("target", "").strip()
        if not source or not target:
            return "Error: 'source' and 'target' are required for save_graph_link."
        res = memory_helpers.add_graph_relationship(source, relation or "relates_to", target)

    else:
        return (
            f"Error: Unknown action '{action}'. "
            "Supported: save_fact, save_preference, save_interest, save_mood, "
            "save_relationship, save_event, save_learning, save_rule, save_entity, save_graph_link."
        )

    if res and not str(res).startswith("Error"):
        _trigger_rome_weight_sync()

    return res


tools = {
    "manage_memory": {
        "description": description,
        "arguments": arguments,
        "execute": execute
    }
}
