import re
with open(r'D:\QueryAgent_integrated\queryAgent\backend\app\services\question_understanding_service.py', 'r') as f:
    content = f.read()

# Find the select_for_question_understanding function
pattern = r'def select_for_question_understanding\(.*?\):'
match = re.search(pattern, content, re.DOTALL)
if match:
    print("FOUND function definition")
    print(match.group()[:500])
else:
    print("NOT FOUND - trying alternative search")
    # Try finding it by looking for 'def select'
    idx = content.find('def select_for_question_understanding')
    if idx >= 0:
        print(f"Found at position: {idx}")
        print(content[idx:idx+200])
    else:
        print("Function not found in file")
