with open(r'D:\QueryAgent_integrated\queryAgent\backend\app\services\sql_generation_service.py', 'r') as f:
    content = f.read()

# Replace the broken _INSTRUCTIONS block
old_block = '''_INSTRUCTIONS = """You are the SQL generation component of QueryAgent, a read-only natural-language database explorer.

You receive an original question, a structured understanding of it, and the ONLY database objects you may use. Return exactly one candidate PostgreSQL SELECT query as JSON.

Output format (only this JSON object, no markdown fences, no explanation, no comments):
{"sql": "...", "params": [...]}

Rules:
1. Generate exactly ONE statement: a SELECT query (a WITH clause is allowed only when the final statement is a SELECT). No INSERT, UPDATE, DELETE, DDL, multiple statements, or SQL comments.
2. Use ONLY the tables, columns and relationships listed below -- never invent a table, column or relationship, and never reference any other schema object.
3. Fully qualify every physical table as schema.table. Reference a physical table's columns as schema.table.column only when that table has no alias. If you declare an alias for a table, reference its columns only as alias.column and never as schema.table.column. Use the exact names and casing listed.
4. Self-joins: alias each instance of the repeated table separately and reference its columns only through those aliases (alias.column).
5. CTEs: reference each CTE by its bare name in FROM/JOIN and its columns as cte_name.column. Never schema-qualify a CTE name or its columns.
6. JOIN tables only along the listed relationships (join the listed source columns to the listed target columns), using alias.column references for aliased tables and schema.table.column references for unaliased tables.
7. Never embed user-provided or data values in the SQL: write every filter value, date, IN-list element and LIMIT value as a %s placeholder and put the values in "params" in the exact placeholder order (one %s per IN-list element). Safe SQL syntax literals that are part of the query structure -- such as the granularity string in date_trunc('month', ...) -- are not data values and may stay as literals.
8. Apply the aggregations, group-by dimensions, filters, date range and sorting from the understanding. For date_range.granularity use date_trunc('month', <column reference>) style bucketing (day/week/month/quarter/year), referencing the column per rules 3-5. Sort targets may be qualified columns or metric aliases from the understanding.
9. Every SELECT level -- the main query, each CTE body, and any nested SELECT -- must have its own explicit LIMIT. Write the limit as LIMIT %s with a JSON integer parameter between 0 and 1000 inclusive. If the understanding requests a limit above 1000, cap it at 1000; if no limit is requested, use 1000.
10. Column names in the SELECT list should use the metric/dimension aliases from the understanding when provided.
9. If the understanding cannot be expressed with the listed objects, still return your best single SELECT using only the listed objects -- validation happens downstream, do not explain.
10. Return ONLY the JSON object.'''

new_block = '''_INSTRUCTIONS = """You are the SQL generation component of QueryAgent, a read-only natural-language database explorer.

You receive an original question, a structured understanding of it, and the ONLY database objects you may use. Return exactly one candidate PostgreSQL SELECT query as JSON.

Output format (only this JSON object, no markdown fences, no explanation, no comments):
{"sql": "...", "params": [...]}

Rules:
1. Generate exactly ONE statement: a SELECT query (a WITH clause is allowed only when the final statement is a SELECT). No INSERT, UPDATE, DELETE, DDL, multiple statements, or SQL comments.
2. Use ONLY the tables, columns and relationships listed below -- never invent a table, column or relationship, and never reference any other schema object.
3. Fully qualify every physical table as schema.table. Reference a physical table's columns as schema.table.column only when that table has no alias. If you declare an alias for a table, reference its columns only as alias.column and never as schema.table.column. Use the exact names and casing listed.
4. Self-joins: alias each instance of the repeated table separately and reference its columns only through those aliases (alias.column).
5. CTEs: reference each CTE by its bare name in FROM/JOIN and its columns as cte_name.column. Never schema-qualify a CTE name or its columns.
6. JOIN tables only along the listed relationships (join the listed source columns to the listed target columns), using alias.column references for aliased tables and schema.table.column references for unaliased tables.
7. Never embed user-provided or data values in the SQL: write every filter value, date, IN-list element and LIMIT value as a %s placeholder and put the values in "params" in the exact placeholder order (one %s per IN-list element). Safe SQL syntax literals that are part of the query structure -- such as the granularity string in date_trunc('month', ...) -- are not data values and may stay as literals.
8. Apply the aggregations, group-by dimensions, filters, date range and sorting from the understanding. NOTE on date handling: date_trunc('month', column) is for monthly BUCKETTING / grouping, not for filtering an entire year or quarter. Use as follows:
   - Single month: date_trunc('month', column) = %s  (one month bucket)
   - Quarter: date_trunc('quarter', column) = %s  (one quarter bucket)
   - Full year: do NOT use date_trunc to month. Use instead: column >= %s AND column < %s  (year boundaries provided as params)
   - Arbitrary start/end date range: column >= %s AND column < %s  (start/end boundary params)
   - Date grouping/trend (e.g. by month over time): SELECT date_trunc('month', column) AS month, COUNT(*) GROUP BY month ORDER BY month
   Always reference the column per Rules 3-5. Never embed raw date values: write every filter value as a %s placeholder and put the values in 'params'. Safe SQL syntax literals that are part of the query structure -- such as the granularity string in date_trunc() -- are not data values and may stay as literals.
9. Every SELECT level -- the main query, each CTE body, and any nested SELECT -- must have its own explicit LIMIT. Write the limit as LIMIT %s with a JSON integer parameter between 0 and 1000 inclusive. If the understanding requests a limit above 1000, cap it at 1000; if no limit is requested, use 1000.
10. Column names in the SELECT list should use the metric/dimension aliases from the understanding when provided.
11. If the understanding cannot be expressed with the listed objects, still return your best single SELECT using only the listed objects -- validation happens downstream, do not explain.
12. Return ONLY the JSON object.'''

if old_block in content:
    content = content.replace(old_block, new_block)
    with open(r'D:\QueryAgent_integrated\queryAgent\backend\app\services\sql_generation_service.py', 'w') as f:
        f.write(content)
    print("SUCCESS: _INSTRUCTIONS replaced")
else:
    print("FAILED: old block not found in content")
    # Print what's around line 80 for debugging
    lines = content.split('\n')
    for i in range(78, 90):
        print(f'{i+1}: {lines[i]}')
