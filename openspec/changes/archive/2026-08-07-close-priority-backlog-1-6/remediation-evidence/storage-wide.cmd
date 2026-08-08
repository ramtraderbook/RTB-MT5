$tests = Get-ChildItem backend/tests/test_storage*.py | ForEach-Object FullName; .venv/Scripts/python.exe -m pytest @tests -q
