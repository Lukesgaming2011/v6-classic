import os
import sys

_curr_dir = os.path.dirname(os.path.abspath(__file__))
_scripts_dir = os.path.join(_curr_dir, "scripts")
for _p in (_scripts_dir, _curr_dir, os.path.join(_curr_dir, "helpers")):
    if os.path.exists(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

from scripts.api_server import *

if __name__ == "__main__":
    port = 8000
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        port = int(sys.argv[1])
    run_server(port)
