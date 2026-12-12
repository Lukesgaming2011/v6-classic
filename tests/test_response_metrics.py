import importlib.util,pathlib,unittest
path=pathlib.Path(__file__).resolve().parents[1]/'helpers/response_metrics.py'
if not path.exists():path=pathlib.Path(__file__).with_name('response_metrics.py')
spec=importlib.util.spec_from_file_location('response_metrics',path);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
class MetricsTests(unittest.TestCase):
    def test_total_includes_first_token_wait(self):
        value=mod.response_metrics(10,12.5823,13.5023,(1,20),(10,200))
        self.assertAlmostEqual(value['total_s'],3.5023);self.assertAlmostEqual(value['ttft_s'],2.5823)
        self.assertEqual(value['decode_tokens_per_second'],50)
    def test_unavailable_or_zero_decode_is_not_invented(self):
        for snapshots in ((None,None),((1,10),(1,10)),((3,20),(1,5))):
            self.assertIsNone(mod.response_metrics(0,1,2,*snapshots)['decode_tokens_per_second'])
    def test_no_first_content(self):
        self.assertIsNone(mod.response_metrics(0,None,1)['ttft_s'])
    def test_missing_model_backend_is_optional(self):
        self.assertIsNone(mod.decode_snapshot(object()))
if __name__=='__main__':unittest.main()
