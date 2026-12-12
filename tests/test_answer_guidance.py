import ast
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from helpers.answer_guidance import product_overview,ground_overview
from unittest.mock import patch
from tools.web_search import execute


class FreshSearchTests(unittest.TestCase):
    def test_iphone_typo_and_search_argument_alias_use_live_lookup(self):
        query='and the newest flagship iphonbe'
        self.assertTrue(product_overview(query))
        with patch('tools.web_search.apple_release_sources',return_value='Apple evidence') as live:
            self.assertEqual(execute({'action':'search','q':query}),'Apple evidence')
        live.assert_called_once_with()


class GuidanceTests(unittest.TestCase):
    def test_grounding_executes_real_runner_and_preserves_failed_lookup(self):
        calls=[];messages=[{'role':'user','content':'List Samsung flagship generations'}]
        def runner(name,args):calls.append((name,args));return 'No search results found'
        self.assertTrue(ground_overview(messages,messages[0]['content'],runner,{'web_search':{}}))
        self.assertEqual(calls[0][0],'web_search');self.assertIn('No search results found',messages[-1]['content'])
        self.assertIn('unchecked',messages[-1]['content'])
        self.assertFalse(ground_overview([], 'hi',runner,{'web_search':{}}));self.assertEqual(len(calls),1)
        self.assertFalse(ground_overview([], 'List GPU generations',runner,{}));self.assertEqual(len(calls),1)

    def test_product_history_is_not_a_phone_control_request(self):
        self.assertTrue(product_overview('what is the newest samsung phone'))
        self.assertTrue(product_overview('Tell me every samsung phone thats came out and flagship and the main features of each generation'))
        self.assertTrue(product_overview('List GPU generations and their features'))
        self.assertFalse(product_overview('Swipe up and tell me my Samsung phone volume'))
        self.assertFalse(product_overview('How is this song?'))

    def test_product_overview_keeps_web_search_even_without_embedding_relevance(self):
        path=Path(__file__).resolve().parents[1]/'helpers/intent_router.py'
        tree=ast.parse(path.read_text(encoding='utf-8'))
        function=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='filter_relevant_tools')
        env={'re':re,'MANDATORY_CORE_TOOLS':set(),'get_tool_embedding':lambda *args:[0.0],
             'vector_memory':SimpleNamespace(get_text_embedding=lambda value:[0.0],cosine_similarity=lambda a,b:0.0),
             'is_coding_query':lambda value:False}
        exec(compile(ast.Module(body=[function],type_ignores=[]),str(path),'exec'),env)
        tools={name:{'description':name} for name in ('web_search','control_phone','irrelevant')}
        result=env['filter_relevant_tools']('List every Samsung flagship phone generation',tools,top_k=0)
        self.assertIn('web_search',result)
        self.assertNotIn('control_phone',result)


if __name__=='__main__':unittest.main()
