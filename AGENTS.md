## Conventions
- use uv for python package manager. make virtual env using uv, use pyproject.toml for dependency management.
- when fixing the codes, add the change log(what/why/changed files/verify function) to CHANGELOG.md. 
- Use descriptive function names that state what the function does (e.g., get_job_posting_by_id, transform_posting_to_summary_string). variable name also should be descriptive.
- Separate the logical steps inside every function with a blank line, regardless of function length. Group consecutive lines that serve one purpose into a block, and put one blank line between blocks (e.g., in plan_queries: block 1 emits the start event; block 2 sanitizes the posting and calls the LLM; block 3 logs the result and emits the done event). A function with only one logical step needs no blank lines. When a function is longer than 10-15 lines, also add a short comment above each block that explains what the step does.
- Single responsibility: a function must do exactly what its name says, and nothing else. Do not bundle unrelated checks or side effects into it (e.g., redact_sensitive_text only masks sensitive values; it must not also validate input length, and validate_untrusted_content must not also redact). Put each concern in its own function named for that concern, and compose them explicitly at the call site or in a clearly named wrapper (e.g., validate_and_redact_untrusted_content). If a function needs "and" in its description, split it or rename it to say both things.
- Define named input/output schemas for structured data passed between functions or graph nodes; avoid bare dict annotations. Use Pydantic models for runtime validation or TypedDict for type-only contracts, and use the same schema at both the producer and consumer so fields and types are explicit.

### Tests
- Test code is an exception to the descriptive-naming rule above: keep test function names short (`test_<target>_<key_behavior>`, e.g., test_judge_page_short_page; 40 characters or fewer) and do not spell out the whole scenario in the name. Instead, write a Korean comment directly above each test function (above its decorators) that says what it verifies (input condition and expected result). For parametrized tests, the comment covers what the cases check as a group.

테스트 코드는 해피 패스 위주로 작성하고, edge case 는 2-3개만 작성해줘. 테스트 코드도 우리가 유지보수해야 하는 코드다.
