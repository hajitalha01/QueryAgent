#!/usr/bin/env python
"""Phase 5 fixes script - applies corrections to selected files."""

import re

# ============================================================
# Fix 1: Already done - Date-range prompt in sql_generation_service.py
# ============================================================
# (Completed in previous step)

# ============================================================
# Fix 2: Schema selection coverage - select_for_question_understanding()
# ============================================================
# The function needs to also handle sort targets that are 
# fully qualified schema.table.column references, not just metric aliases.

with open(r'D:\QueryAgent_integrated\queryAgent\backend\app\services\question_understanding_service.py', 'r') as f:
    content = f.read()

# Find the select_for_question_understanding function and add sort target handling
# Look for the section that processes understanding.sort
pattern = r'(    for sort_condition in understanding\.sort:.*?)(?=\n    |\n    def |\nclass |\Z)'
match = re.search(pattern, content, re.DOTALL)
if match:
    sort_section = match.group(1)
    print(f"Found sort section, length: {len(sort_section)}")
    # Print the section for analysis
    print(sort_section[:2000])
else:
    print("Could not find sort section with regex")
    # Try alternative: find by looking for 'understanding.sort'
    idx = content.find('understanding.sort')
    if idx >= 0:
        print(f"Found 'understanding.sort' at position {idx}")
        # Print surrounding context
        start = max(0, idx - 200)
        end = min(len(content), idx + 1000)
        print(content[start:end])
    else:
        print("'understanding.sort' not found")