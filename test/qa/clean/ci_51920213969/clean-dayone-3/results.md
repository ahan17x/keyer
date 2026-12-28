| # | Command (as the README gives it) | Exit | Seconds | Note |
|---|---|---|---|---|
| 01 | `DEBIAN_FRONTEND=noninteractive apt-get install -y -qq micropython > /dev/null && micropython -c 'import sys; print(sys.version)'` | 0 | 2 | README: Ubuntu's micropython package |
| 02 | `python3 tools/dayone/run.py` | 0 | 32 | README: before the chips arrive, the same steps against the chip model (needs the micropython binary) |
