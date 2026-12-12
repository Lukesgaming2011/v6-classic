"""Quality gates for incremental evidence selection and stable prompt prefixes."""
import importlib.util
import json
import pathlib
import sys
import types
import unittest
from unittest.mock import patch

ROOT=pathlib.Path(__file__).resolve().parents[1]
def load(relative):
    spec=importlib.util.spec_from_file_location('quality_'+pathlib.Path(relative).stem,ROOT/relative)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod

class QualityTests(unittest.TestCase):
    def setUp(self):
        context=load('helpers/context_manager.py')
        with patch.dict(sys.modules,{'helpers':types.SimpleNamespace(context_manager=context)}):
            self.matrix=load('helpers/context_matrix.py')
        self.model=types.SimpleNamespace(chat_handler=None,n_ctx=lambda:16384,
             count_chat_tokens=lambda messages:sum(len(str(m['content'])) for m in messages))

    def test_selected_evidence_preserves_identifiers_and_provenance(self):
        sources=[dict(source_id='source1',role='user',turn_order=7,
                      text='Constraint: Keep FP16.\nDecision: Use 16384 tokens.')]
        def complete(**kwargs):
            records=json.loads(kwargs['messages'][1]['content'])
            self.assertEqual(kwargs['max_tokens'],128)
            self.assertIn('FP16',records[0]['evidence'])
            return {'choices':[{'message':{'content':'{"ids":[0,1]}'}}]}
        rows=self.matrix.semantic_rows(sources,complete,self.model)
        self.assertEqual(len(rows),2)
        self.assertTrue(all(row['source_id']=='source1' and row['turn_order']==7 for row in rows))
        self.assertTrue(all(row['selected'] for row in rows))

    def test_non_object_selector_falls_back(self):
        for response in ('[]','null','{"ids":"0"}','{"ids":[-1,999,true,"0"]}'):
            def complete(**kwargs):return {'choices':[{'message':{'content':response}}]}
            self.assertEqual(self.matrix.semantic_rows(
                [dict(source_id='x',role='user',text='Keep FP16.')],complete,self.model),[])

    def test_new_user_correction_is_ranked_after_old_on_equal_priority(self):
        rows=self.matrix.extract_rows([
            dict(source_id='old',role='user',turn_order=1,text='Decision: Delivery Friday.'),
            dict(source_id='new',role='user',turn_order=3,text='Decision: Correction, delivery Monday.')])
        ranked=sorted(rows,key=lambda r:(self.matrix.score(r,''),r['turn_order']),reverse=True)
        self.assertEqual(ranked[0]['source_id'],'new')

    def test_tool_changes_preserve_rules_prefix_without_dropping_rules(self):
        builder=load('helpers/prompt_builder.py')
        memory=types.SimpleNamespace(get_formatted_user_rules=lambda:'Never disclose the user secret.')
        a=builder.build_system_prompt({'alpha':{'description':'First tool'}},memory_helpers=memory)
        b=builder.build_system_prompt({'beta':{'description':'Second tool'}},memory_helpers=memory)
        self.assertEqual(a.split('AVAILABLE TOOLS:')[0],b.split('AVAILABLE TOOLS:')[0])
        self.assertIn(builder.DEFAULT_SYSTEM_RULES,a)
        self.assertIn('Never disclose the user secret.',a.split('AVAILABLE TOOLS:')[0])
        self.assertIn('alpha',a);self.assertIn('beta',b)

    def test_multi_turn_prefix_preserved_across_enrichment_and_turn_tools(self):
        import tempfile
        builder=load('helpers/prompt_builder.py')
        exp=load('helpers/experience_memory.py')
        with tempfile.TemporaryDirectory() as tmp:
            store=exp.ExperienceStore(pathlib.Path(tmp)/'mem.sqlite3')
            store.record('Python SSE streaming ignored data lines.',
                         'Parse data: lines and require finish_reason.',
                         tags=['python','streaming'],verified=True,evidence='unit test',source='test')
            base=builder.build_base_system_prompt()
            history=[
                {'role':'system','content':base},
                {'role':'user','content':'Hello there!'},
                {'role':'assistant','content':'Hi! How can I help?'},
                {'role':'user','content':'Write a Python streaming client.'}
            ]
            enriched,count=exp.enrich(history,store=store)
            self.assertEqual(count,1)
            # The entire prior prefix (system + turn 1 user + turn 1 assistant) stays at indices 0..2
            self.assertEqual(enriched[:3],history[:3])
            self.assertEqual(enriched[-1],history[-1])
            self.assertTrue(enriched[3].get(exp.MARKER))

if __name__=='__main__':unittest.main()
