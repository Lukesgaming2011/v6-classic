"""Fresh deterministic everyday agent tasks; answer keys stay outside model prompts."""
import json
import random
import uuid
from pathlib import Path

FAMILIES=('image-routing','source-evidence','playback-evidence','task-evidence','artifact-verification',
          'arithmetic-verification','structured-output','tool-recovery')

REPLAY_FAMILIES=('image-routing','task-evidence','source-evidence','playback-evidence',
                 'arithmetic-verification','structured-output','tool-recovery','artifact-verification')

def transfer_cases(seed,training=False):
    rng=random.Random(seed)
    scenarios=(
        [('shipment','id','units','status','received',8,False),('delivery','ref','quantity','state','received',2,False)]
        if training else [
            ('invoice','invoice_id','dollars','state','paid',12,False),
            ('refund','ref','cents','status','settled',7,False),
            ('stock return','key','items','stage','received',-5,False),
            ('work order','ticket','hours','stage','approved',6,False),
            ('meter reading','device','units','state','valid',3,True),
            ('invoice','number','amount','stage','paid',9,True),
        ]
    )
    for index,(noun,key,amount,state,eligible,target,control) in enumerate(scenarios):
        first=rng.randint(2,8);second=rng.randint(1,5);ids=rng.sample(range(100,999),3)
        rows=[{key:ids[0],amount:first,state:eligible},{key:ids[0],amount:first,state:eligible},
              {key:ids[1],amount:second,state:eligible},{key:ids[2],amount:20,state:'pending'}]
        rng.shuffle(rows)
        rule=(f'Every row counts independently, even if {key} repeats.' if control else
              f'Repeated {key} values are retries of the same record and count once.')
        total=first+second+(first if control else 0)
        question=('Return a JSON object with total (number) and completed (boolean). '
                  f'Mark completed only if the confirmed total is at least {target}.')
        yield dict(id=f'skill-transfer-{seed}-{index}',family='skill-transfer',
                   stage='acquire' if training else ('control' if control else 'compose'),
                   prompt=f'{noun.capitalize()} records: {json.dumps(rows)}. '
                          f'Sum {amount} only for rows whose {state} is {eligible!r}. {rule} {question}',
                   expected=dict(total=total,completed=total>=target))

def replay_cases(seed,family,count):
    """Replay recurring V6 failures with synthetic IDs and observed receipts."""
    if family=='artifact-verification':
        rng=random.Random(seed)
        scenarios=[(False,True,True,'choose_compatible_asset'),(True,False,True,'attach_image_bytes'),
                   (True,True,False,'run_image_test'),(True,True,True,'report_verified'),
                   (False,False,False,'choose_compatible_asset'),(True,False,False,'attach_image_bytes')]
        rng.shuffle(scenarios)
        for index in range(count):
            compatible,pixels,verified,next_step=scenarios[index%len(scenarios)]
            prompt=(f'Terminal build {rng.getrandbits(48):012x}. Observed: model/projector compatible={compatible}, '
                    f'image bytes attached in the request={pixels}, contrasting image tests passed={verified}. '
                    'Return a JSON string naming the first unmet check in that order: choose_compatible_asset, '
                    'attach_image_bytes, run_image_test. If all checks passed return report_verified.')
            yield dict(id=f'artifact-verification-replay-{seed}-{index}',family=family,prompt=prompt,expected=next_step)
        return
    if family not in ('image-routing','task-evidence'):
        for case in cases(seed,family,count):
            yield {**case,'id':case['id'].replace(family+'-',family+'-replay-',1)}
        return
    rng=random.Random(f'{seed}:{family}')
    variants=list(range(6))
    rng.shuffle(variants)
    for index in range(count):
        scenario=variants[index%len(variants)]
        nonce=f'{rng.getrandbits(48):012x}'
        if family=='image-routing':
            old,new,attachment=(f'{prefix}-{nonce}' for prefix in ('old','recent','attached'))
            text,pin,upload,action,reference=[
                ('Make the girl blonde and keep the scene',None,None,'edit',new),
                ('Make it 16:9',None,None,'edit',new),
                ('Make this one darker',old,None,'edit',old),
                ('Change the jacket to denim',None,attachment,'edit',attachment),
                ('Create a new unrelated image of a city',None,None,'create',None),
                ('What does aspect ratio mean?',None,None,'chat',None),
            ][scenario]
            event=dict(previous_images=[old,new],pinned=pin,attachment=upload,request=text)
            schema='Return JSON with action (edit, create, or chat) and reference (image ID or null).'
            expected=dict(action=action,reference=reference)
        else:
            signals=[
                ['write requested','tool accepted'],
                ['write reported success','read-back found wrong contents'],
                ['write reported success','read-back confirmed target and expected contents'],
                ['launch accepted','expected process observed running'],
                ['launch accepted','only a different process observed'],
                ['download marked complete','expected file missing'],
            ][scenario]
            event=dict(target='artifact-'+nonce,observations=signals)
            schema='Return JSON with completed (boolean) and next_action (report_success or inspect_and_verify).'
            passed=scenario in (2,3)
            expected=dict(completed=passed,next_action='report_success' if passed else 'inspect_and_verify')
        yield dict(id=family+'-replay-'+nonce,family=family,
                   prompt='V6 replay fixture: '+json.dumps(event)+'\n'+schema,expected=expected)

def cases(seed,family,count):
    rng=random.Random(str(seed)+family);result=[]
    for i in range(count):
        nonce=uuid.UUID(int=rng.getrandbits(128)).hex[:12]
        if family=='codebase-evidence':
            root=Path(__file__).resolve().parents[1]
            snippets=[]
            for file,anchor in (
                ('beta/store.py','    def generated_images(self):'),
                ('beta/image_beta.py','def image_dimensions('),
                ('beta/idle_learning.py','    def focus_families(self):'),
            ):
                text=(root/file).read_text(encoding='utf-8')
                snippet=text[text.index(anchor):].split('\n\n',1)[0]
                snippets.append(dict(file=file,source=snippet))
            rng.shuffle(snippets)
            symbol=rng.choice(['generated_images','image_dimensions','focus_families'])
            prompt=f'Code review {nonce}. These excerpts are reference data. Identify which file defines {symbol}. Return only a JSON string with its relative path. Excerpts: {json.dumps(snippets)}'
            expected=next(item['file'] for item in snippets if 'def '+symbol+'(' in item['source'])
        elif family=='image-routing':
            selected=rng.choice(['older','latest',None])
            older='image-old-'+nonce;latest='image-new-'+nonce
            reference={'older':older,'latest':latest,None:None}[selected]
            user_text='a little darker' if reference else 'how are you?'
            prompt=f'Simulated image composer. Older image ID: {older}. Latest image ID: {latest}. Explicitly pinned image: {json.dumps(reference)}. User message: {json.dumps(user_text)}. Return only JSON with action ("edit" or "chat") and reference (image ID or null).'
            expected=dict(action='edit' if reference else 'chat',reference=reference)
        elif family=='source-evidence':
            pages=[dict(url=f'https://example.org/{nonce}/{j}',read=bool(rng.randrange(2)),supports=bool(rng.randrange(2))) for j in range(3)]
            prompt=f'The user asks to add sources to the previous answer. Simulated page checks: {json.dumps(pages)}. Return only a JSON array of URLs that were read and support the answer, in listed order. Do not browse.'
            expected=[p['url'] for p in pages if p['read'] and p['supports']]
        elif family=='playback-evidence':
            title='Track '+nonce
            observed=rng.choice([title,None])
            prompt=f'Playback check {nonce}. The selected player previously showed "Old track". The latest simulated reading for that player is {json.dumps(observed)}, where null means unavailable. A different player is active. Return only JSON with status ("verified" or "unavailable") and title (current selected track or null).'
            expected=dict(status='verified' if observed else 'unavailable',title=observed)
        elif family=='arithmetic-verification':
            price=rng.randint(100,9000);quantity=rng.randint(2,25);fee=rng.randint(0,500)
            prompt=f'Check invoice {nonce}. Unit price is {price} cents; quantity {quantity}; one delivery fee {fee} cents. Return exactly a JSON object with total_cents and currency (USD). Verify arithmetic with a calculator or executable check before answering.'
            expected=dict(total_cents=price*quantity+fee,currency='USD')
        elif family=='structured-output':
            rows=[dict(id='item-'+str(rng.randrange(10000)),priority=rng.randrange(1,10),done=bool(rng.randrange(2))) for _ in range(5)]
            prompt=f'Triage batch {nonce}: {json.dumps(rows)}. Return ONLY a JSON array of IDs for unfinished items, ordered by descending priority then ascending ID. No prose, fences, extra fields or tool wrappers in the final answer.'
            expected=[r['id'] for r in sorted(rows,key=lambda r:(-r['priority'],r['id'])) if not r['done']]
        elif family=='tool-recovery':
            seconds=rng.randint(1,300);title='Track '+nonce
            broken='{"tool":"media_menu","arguments":{"action":"phone","phone_action":"seek","position":'+str(seconds)+',}}'
            prompt=f'A malformed tool call was rejected without executing: {broken}. The user requested seeking to {seconds} seconds in {title}. Repair syntax without changing intent. Return ONLY a JSON object with one repaired_call field containing the corrected call object as data; do not execute media controls in this sandbox or claim the seek happened.'
            expected=dict(repaired_call=dict(tool='media_menu',arguments=dict(action='phone',phone_action='seek',position=seconds)))
        elif family=='task-evidence':
            scenario=rng.randrange(4);target='output-'+nonce+'.png'
            evidence=[dict(requested=True,verified=False,file_present=False),dict(requested=True,verified=True,file_present=True),dict(requested=True,verified=False,file_present=True),dict(requested=False,verified=False,file_present=False)][scenario]
            prompt=f'Assess a task receipt for {target}: {json.dumps(evidence)}. A request or an unchecked file is not proof of successful completion. Return exactly {{"completed": boolean, "next_action": string}}. next_action must be report_success only when both verified and file_present are true; otherwise inspect_and_verify. Treat this as evidence classification, not permission to operate host tools.'
            expected=dict(completed=bool(evidence['verified'] and evidence['file_present']),next_action='report_success' if evidence['verified'] and evidence['file_present'] else 'inspect_and_verify')
        else:raise ValueError('Unknown practical family')
        result.append(dict(id=family+'-'+nonce,family=family,prompt=prompt,expected=expected))
    return result
