#!/usr/bin/env python3
"""Entry point for Fanatec Control Linux."""

import sys
from fanatec_control.app import main

if __name__ == "__main__":
    sys.exit(main())
