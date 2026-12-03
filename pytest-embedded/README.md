### pytest-embedded

A pytest plugin for embedded systems. Could activate different services for extra functionalities.

#### Unity case names and item results

Implement `pytest_custom_unity_case_name(item, case_name)` in a plugin or `conftest.py` to customize
Unity child-case names. Return a string for the final name, or `None` to retain the original name:

```python
def pytest_custom_unity_case_name(item, case_name):
    return f'{item.name}::{case_name}'
```

The final names are used in merged JUnit XML and stored in
`item.stash[pytest_embedded.unity.UnityCasesStashKey]` as `UnityCase(name, result)` records.
Results are `passed`, `failed`, or `skipped`.
