"""Fixed mapped SQL names only; never accept identifiers from a request."""
import re
def ident(value):
 if not isinstance(value,str) or re.fullmatch('[a-z_][a-z_0-9]*',value) is None:raise ValueError('Invalid mapped SQL identifier')
 return value
