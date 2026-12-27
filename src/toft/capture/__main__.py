"""`python -m toft.capture`: the window, as the Start menu's shortcut starts it."""

import sys

from toft.capture.start import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
