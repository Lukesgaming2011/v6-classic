import json
from pathlib import Path
import tempfile
import unittest
from scripts.prepare_weight_training import prepare_data
from scripts.train_weight_adapter import read_data,encode_example,score_result


class Tokenizer:
    eos_token='~'
    def apply_chat_template(self,messages,**kwargs): return 'PROMPT:'+messages[-1]['content']+'|'
    def __call__(self,text,**kwargs): return {'input_ids':list(text.encode())}


class WeightTrainingTests(unittest.TestCase):
    def test_answer_loss_excludes_all_prompt_tokens_and_includes_termination(self):
        result=encode_example(Tokenizer(),dict(prompt='question',answer='[3,5]'),100)
        unmasked=[x for x in result['labels'] if x!=-100]
        self.assertEqual(bytes(unmasked).decode(),'[3,5]~')
        self.assertEqual(len(result['input_ids']),len(result['labels']))
        self.assertEqual(result['labels'][:len('PROMPT:question|')],[-100]*len('PROMPT:question|'))

    def test_overlong_answer_is_rejected_instead_of_truncated(self):
        with self.assertRaises(ValueError): encode_example(Tokenizer(),dict(prompt='x',answer='a'*100),30)
    def test_result_scoring_checks_numeric_value_separately_from_evidence(self):
        expected = {'rows': [1, 4], 'result': 19}
        self.assertTrue(score_result('```json\n{"rows":[2,4],"result":19}\n```', expected, 'result'))
        self.assertFalse(score_result('{"rows":[1,4],"result":18}', expected, 'result'))
        self.assertFalse(score_result('{"result":18,"result":19}', expected, 'result'))
        self.assertFalse(score_result('19', expected, 'result'))

    def test_training_data_disjoint_and_tamper_detected(self):
        with tempfile.TemporaryDirectory() as folder:
            plan=dict(data=prepare_data(Path(folder),38792))
            splits=read_data(plan)
            self.assertGreaterEqual(len(splits['train']),50)
            self.assertTrue(any(t['category']=='uncertainty' for t in splits['test']))
            self.assertFalse(any(t['category']=='uncertainty' for t in splits['train']))
            path=Path(plan['data']['train']['path'])
            path.write_text(path.read_text()+'\n',encoding='utf-8')
            with self.assertRaises(ValueError): read_data(plan)


if __name__=='__main__': unittest.main()
