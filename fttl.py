#!/usr/bin/env python3
import zipfile
from src.godox_it32_clean_patch import main

if __name__ == '__main__':
    try:
        main()
    except (ValueError,OSError,zipfile.BadZipFile) as exc:
        raise SystemExit(str(exc))
