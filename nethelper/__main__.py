import os
import sys

if not __package__:      # started as a file: pkexec changes the folder, where -m would find nothing
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nethelper.service import main  # noqa: E402

sys.exit(main(sys.argv[1:]))
