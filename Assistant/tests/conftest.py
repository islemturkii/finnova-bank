import os
import sys

# make "import finnova_assistant" work when pytest runs from the Assistant folder
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
