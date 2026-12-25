import py_compile
try:
    py_compile.compile(r'D:\QueryAgent_integrated\queryAgent\backend\app\model\loader.py', doraise=True)
    print('SYNTAX OK')
except py_compile.PyCompileError as e:
    print(f'SYNTAX ERROR: {e}')
