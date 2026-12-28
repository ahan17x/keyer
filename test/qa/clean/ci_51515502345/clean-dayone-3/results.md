| # | Command (as the README gives it) | Exit | Seconds | Note |
|---|---|---|---|---|
| 01 | `python3 tools/dayone/run.py` | 2 | 0 | README: before the chips arrive, the same steps against the chip model (needs the micropython binary) |
| 02 | `DEBIAN_FRONTEND=noninteractive apt-get install -y -qq micropython && micropython -c 'import sys; print(sys.version)'` | 0 | 3 | finding: the README does not say where micropython comes from; tried the distribution package |
| 03 | `python3 tools/dayone/run.py` | 0 | 58 | README's command again, micropython from the distribution |
