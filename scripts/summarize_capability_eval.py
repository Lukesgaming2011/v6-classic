"""Combine domain evidence without treating unavailable capabilities as passes."""
import argparse
import hashlib
import json
import shutil
from collections import defaultdict
from pathlib import Path


def represented_answer(reply):
    """Secondary diagnostic only: unwrap a sole JSON field, retain primary contract grades."""
    text=reply.strip()
    if text.startswith('```'):
        text=text.split('\n',1)[1].split('```',1)[0].strip()
    value,_=json.JSONDecoder().raw_decode(text)
    if isinstance(value,dict) and len(value)==1:value=next(iter(value.values()))
    return value


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('directory',type=Path);args=p.parse_args()
    out=args.directory.resolve();root=Path(__file__).resolve().parents[1]
    report=json.loads((out/'report.json').read_text())
    groups=defaultdict(list)
    for case in report['cases']:groups[case['group']].append(case)
    scores={name:dict(passed=sum(c['passed'] for c in cases),total=len(cases)) for name,cases in groups.items()}
    secondary={}
    for name,cases in groups.items():
        if not name.startswith(('reasoning-','memory-')) or name=='memory-production':continue
        correct=0
        for case in cases:
            try:correct+=represented_answer(case['reply'])==case['expected']
            except (ValueError,IndexError):pass
        secondary[name]=dict(value_correct=correct,total=len(cases),diagnostic_only=True)
    http=json.loads((out/'memory-http-integration.json').read_text())
    for case in http['cases']:
        try:case['value_correct']=represented_answer(case['reply'])==case['expected']
        except (ValueError,IndexError):case['value_correct']=False
    state=json.loads((out/'desktop-state.json').read_text())
    desktop=[]
    for name,key,expected in [('counter','count',2),('text','applied','ORBIT-42')]:
        transcript=json.loads((out/f'desktop-{name}-transcript.json').read_text())
        try:done=represented_answer(transcript[-1]['content'])=='done'
        except ValueError:done=False
        desktop.append(dict(id=name,passed=state.get(key)==expected and done,expected=expected,actual=state.get(key),model_claimed_done=done))
    adapters=json.loads((out/'adapter-effects.json').read_text())
    adapter_scores={name:dict(passed=sum(c['passed'] for c in adapters['cases'] if c['adapter']==name),total=sum(c['adapter']==name for c in adapters['cases']))
                    for name in ['baseline']+list(adapters['adapter_hashes'])}
    summary=dict(scores=scores,secondary_answer_diagnostics=secondary,http_memory=http,desktop_proxy=desktop,adapter_effects=adapter_scores,
                 correction='The original memory-production case bypassed the HTTP handler memory stage. It is a direct-loop diagnostic, not evidence of a production HTTP memory defect. The corrected HTTP preparation plus loop test supersedes it.',
                 limitations=report['limitations']+[
                     'Desktop evidence uses the V6 local model with a human-inspected sky action broker, not V6 native control_desktop, vision, or the full production desktop loop.',
                     'Full personal base rules and saved user rules were used, with a restricted tool catalog. The complete unrestricted tool environment was not enabled.',
                     'File prompt ablation reuses six regression fixtures from the earlier suite; these are not new held-out file tasks.',
                     'Adapter questions are the same reasoning smoke questions; training-corpus provenance is unavailable. Identical accuracy does not prove equivalence.',
                     'Format-tolerant value diagnostics do not replace the original exact output-contract grades.'])
    (out/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    def score(name):
        value=scores[name]
        return f"{value['passed']}/{value['total']}"
    def value_score(name):
        value=secondary[name]
        return f"{value['value_correct']}/{value['total']}"
    adapter_text='; '.join(f"{name}: {s['passed']}/{s['total']}" for name,s in adapter_scores.items())
    lines=['# V6 broader capability evaluation','',
           'Actual local Gemma 4 12B Q4_K_M + MTP inference; temperature 0, seed 42. Independent fixtures and expected outputs determine grades. No single overall score is reported because the domains have different scopes and some remain unavailable.','',
           '| Measurement | Result | Interpretation |','|---|---:|---|',
           f'| Reasoning, minimal prompt | {score("reasoning-minimal")} | Requested JSON shape/value; markdown fences tolerated |',
           f'| Reasoning, personal prompt | {score("reasoning-personal")} | {value_score("reasoning-personal")} represent the correct value after a diagnostic single-field/JSON-prefix unwrap |',
           f'| File regression, restricted prompt | {score("files-minimal")} | Independently checked saved artifacts |',
           f'| Same files, personal prompt | {score("files-personal")} | Inspect artifact checks in report.json for failures |',
           f'| Browser workflows | {score("browser")} | Actual V6 Playwright actions on a loopback fixture |',
           f'| Generated SQL execution | {score("generated-sql")} | Memory-only SQLite; SELECT/READ/function allowlist and instruction budget |',
           f'| Synthetic memory answers | {value_score("memory-on")} fact values; {score("memory-on")} shape/value | Retrieval diagnostics are retained separately |',
           f'| HTTP memory preparation + production loop | {sum(c["value_correct"] for c in http["cases"])}/{len(http["cases"])} facts; {sum(c["passed"] for c in http["cases"])}/{len(http["cases"])} shape/value | Three facts plus persisted correction |',
           f'| Desktop via controlled adapter | {sum(c["passed"] for c in desktop)}/{len(desktop)} | Counter and text application; native V6 desktop engine remains untested |',
           f'| Installed adapter effects | {adapter_text} | Compare baseline and adapter outputs in adapter-effects.json |',
           '| Actual adapter training | Unavailable | Real entry point reports no configured trainer |',
           '| Generated Python execution | Unavailable | No ready OS-isolated runner; host execution was not enabled |','',
           'The minimal-versus-personal runs use the same model, fixtures, seed, token budget, and current guarded API loop. This is a paired prompt comparison, not a full historical-runtime comparison. Earlier 35% → 100% file-suite results are separate historical runs.','',
           'The original direct-loop memory integration failure omitted the HTTP handler’s existing memory injection. The corrected test executes that maintained preparation stage and then the production loop. It confirms recall, including a correction saved to a private fixture store and reloaded in a fresh memory instance. It does not reveal a production memory-retrieval bug.','',
           'Strict response-format failures remain failures. Secondary value diagnostics explain why recall can work while the overall output contract fails. Personal memory contents, automatic memory extraction, and contradictory append-only memories are not evaluated.','',
           'The browser reservation failed after malformed tool output and repeated internal channel markers exhausted its continuation attempts. The counter and table workflows succeeded. The desktop broker executed V6’s proposed actions after inspection and refreshed the UI after each action. One input required a screenshot-backed geometry refresh; a model-server lifecycle restart interrupted and then resumed the text case. These are assisted proxy results.','',
           'Adapter audit: coding_booster, custom_logic_patch, persona_luke, and self_coder_lora contain entirely zero tensors. Other inspected adapters contain nonzero values. All audited tensor dimensions match the base model; nonzero values do not establish training provenance or usefulness. The runtime successfully loaded the four evaluated adapters; endpoint checks confirm activation and deactivation. A zero-adapter control changed one response’s formatting while retaining the same accuracy, so small output differences are not evidence of learning.','',
           'Next priorities from measured failures: dependable structured output, arithmetic/tool verification beyond the supported artifact contracts, browser tool-call recovery, a real isolated Python execution runner, and a configured trainer with independent before/after learning evaluations. General intelligence cannot be certified by this small suite.','',
           '## Evidence','',
           '- `report.json`: original domain cases, exact replies, tool events, artifact checks and settings.',
           '- `memory-http-integration.json`: corrected HTTP memory preparation plus loop cases.',
           '- `desktop-*-transcript.json`, `desktop-state.json`, `desktop-observation.txt`: model choices and independently persisted UI result.',
           '- `adapter-effects.json`, `adapter-audit.json`, `adapter-activation-check.json`: paired model outputs, tensor audit, runtime scales.',
           '- `summary.json`: combined machine-readable interpretation and limitations.','',
           'Rerun: `python scripts/evaluate_capabilities.py --run`; adapter comparisons: `python scripts/evaluate_adapter_effects.py --output <directory>`. Desktop is a supervised computer-use fixture test, not an unattended benchmark. Personal prompt text is hashed and not copied into reports.','']
    (out/'summary.md').write_text('\n'.join(lines),encoding='utf-8')
    snapshots=out/'harness';snapshots.mkdir(exist_ok=True)
    for name in ['evaluate_capabilities.py','evaluate_adapter_effects.py','complete_capability_report.py','summarize_capability_eval.py','desktop_eval_fixture.cs']:
        shutil.copy2(root/'scripts'/name,snapshots/name)
    (snapshots/'sha256.json').write_text(json.dumps({p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in snapshots.iterdir() if p.is_file() and p.name!='sha256.json'},indent=2))
    print(json.dumps(dict(scores=scores,desktop_proxy=desktop,adapter_effects=adapter_scores),indent=2))


if __name__=='__main__':main()
