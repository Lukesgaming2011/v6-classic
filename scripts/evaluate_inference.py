"""Repeatable inference regressions. Close other V6 instances before --live."""
import argparse,pathlib,subprocess,sys
ROOT=pathlib.Path(__file__).resolve().parents[1]
def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--live',action='store_true',help='Also load the GPU model, test media, and deliberately stop only this run\'s managed MTP server to verify fallback.')
 args=parser.parse_args()
 tests=subprocess.run([sys.executable,'-B','-m','unittest','discover','-s',str(ROOT/'tests'),'-p','test_*backend.py','-v'],cwd=ROOT)
 workflow=subprocess.run([sys.executable,'-B','-m','unittest','discover','-s',str(ROOT/'tests'),'-p','test_workflow.py','-v'],cwd=ROOT)
 if tests.returncode or workflow.returncode:return 1
 if args.live:return subprocess.run([sys.executable,'-B',str(ROOT/'scripts/live_inference_eval.py')],cwd=ROOT).returncode
 return 0
if __name__=='__main__':raise SystemExit(main())
