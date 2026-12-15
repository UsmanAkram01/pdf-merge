import runpy
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
runpy.run_module("pdfmrg", run_name="__main__")
