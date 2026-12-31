# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A text file as a C++ header that holds it, for a card program that is part of the program that runs it (moonlightipr/src/card_picture.h):
embed_text.py <file> <header> <name>."""
from pathlib import Path
import sys

source, header, name = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
text = source.read_text(encoding='utf-8')
if ')text"' in text:
    raise SystemExit('%s ends the string it would be held in' % source)
header.parent.mkdir(parents=True, exist_ok=True)
# (In pieces: a compiler need not take one string of any length.)
pieces = [text[i:i + 8000] for i in range(0, len(text), 8000)]
header.write_text('#pragma once\n// Made by tools/embed_text.py from %s.\nstatic const char %s[] =\n%s;\n' % (
    source.name, name, '\n'.join('R"text(%s)text"' % piece for piece in pieces)), encoding='utf-8', newline='\n')
