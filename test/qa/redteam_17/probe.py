import sys, json
json.dumps(dict(py=sys.version, rec=sys.getrecursionlimit(), intdigits=getattr(sys, "get_int_max_str_digits", lambda: None)(), platform=sys.platform))
