"""Compare original and trained editor decisions on measured challenge activations."""
import argparse
from contextlib import nullcontext
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.evaluate_weight_repair import EDIT_POLICY, parse_decision


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--challenge-report', type=Path, required=True)
    parser.add_argument('--adapter', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    challenge = json.loads(args.challenge_report.read_text(encoding='utf-8'))
    if challenge['status'] != 'complete' or not challenge['challenge']:
        raise ValueError('A completed measured challenge is required.')
    if args.output.exists():
        raise FileExistsError(args.output)
    plan = json.loads((ROOT/'data/weight-training/gemma4-first-run/preparation.json').read_text(encoding='utf-8'))
    checkpoint = Path(plan['checkpoint'])

    import torch
    import transformers
    from peft import PeftModel

    tokenizer = transformers.AutoTokenizer.from_pretrained(checkpoint, local_files_only=True, trust_remote_code=False)
    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    quantization = transformers.BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type='nf4',
        bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=dtype)
    base = transformers.Gemma4UnifiedForConditionalGeneration.from_pretrained(
        checkpoint, local_files_only=True, trust_remote_code=False,
        quantization_config=quantization, device_map={'':0}, dtype=dtype, attn_implementation='sdpa')
    model = PeftModel.from_pretrained(base, args.adapter, local_files_only=True).eval()
    result = dict(challenge=str(args.challenge_report.resolve()), adapter=str(args.adapter.resolve()), cases=[])
    for index, case in enumerate(challenge['cases']):
        text = tokenizer.apply_chat_template([dict(role='system', content=EDIT_POLICY),
            dict(role='user', content=json.dumps(case['observations']))],
            tokenize=False, add_generation_prompt=True, enable_thinking=False)
        inputs = tokenizer(text, return_tensors='pt', add_special_tokens=False).to('cuda')
        row = dict(trial=case['trial'], fault_layer=case['fault_layer'], observations=case['observations'])
        arms = ('baseline', 'learned') if index % 2 == 0 else ('learned', 'baseline')
        for arm in arms:
            with torch.inference_mode(), (model.disable_adapter() if arm=='baseline' else nullcontext()):
                output = model.generate(**inputs, do_sample=False, max_new_tokens=48, use_cache=True)
            reply = tokenizer.decode(output[0, inputs['input_ids'].shape[1]:], skip_special_tokens=True).strip()
            decision = parse_decision(reply)
            expected_layer = case['fault_layer'] if case['fault_layer'] is not None else -1
            row[arm] = dict(decision, chose_correct_layer=decision.get('layer') == expected_layer)
            print(case['trial'], arm, row[arm], flush=True)
        result['cases'].append(row)
    with args.output.open('x', encoding='utf-8') as output:
        json.dump(result, output, indent=2)


if __name__ == '__main__':
    main()
