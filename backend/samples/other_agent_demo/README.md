# HarborMem portability demo (other-agent integration)

`backends/harbormem/` is a **self-contained, portable** memory backend. It has
exactly **one** `from harbor` line -- the ABC contract
(`from harbor.agents.memory.manager import MemoryManager` in `harbor_mem.py`).
Everything else is relative imports within the folder. So another agent can
adopt HarborMem in three steps, with **zero harbor code**.

## Three steps

1. **Vendor the host contract** -- copy `agents/memory/manager.py` (the `MemoryManager`
   ABC + `get_memory_manager()` factory + `_scan_backends()`) into your agent's
   tree. It is small and host-neutral (9 abstract methods + a drop-in factory).
   (A minimal ABC is enough if you instantiate `HarborMem` directly.)

2. **Drop the backend** -- copy the `backends/harbormem/` folder into your agent's
   `backends/`. Change exactly **one line** in `harbor_mem.py`:
   ```python
   # from
   from harbor.agents.memory.manager import MemoryManager
   # to (your agent's vendored contract)
   from <your_agent>.memory.manager import MemoryManager
   ```
   Nothing else in the folder needs editing (all other imports are relative).

3. **Configure** -- drop a `harbormem_manager.yaml` (see below) and call
   `get_memory_manager()` (or construct `HarborMem(backend_config=...)` directly).

HarborMem runs with **zero `backend_config`** (defaults: storage at
`$HARBOR_MEM_DATA_DIR` / `~/.harbormem/`, no LLM so non-LLM ops work; set `model` to
enable memory extraction). See `harbormem_manager.yaml`.

## Proof

`tests/test_harbormem_self_contained.py::test_portability_vendor_to_other_agent`
copies `backends/harbormem/` into a temp package, repoints the one ABC import to
a minimal vendored `manager.py`, imports it, and runs an `import_memory` ->
`get_context` round-trip -- with **zero harbor dependency at runtime**.

## Sample config

`harbormem_manager.yaml`:
```yaml
manager_class: harbormem
backend_config:
  storage_path: ~/.myagent/memory      # empty = $HARBOR_MEM_DATA_DIR / ~/.harbormem/
  model:                               # memory-update LLM (empty = no LLM)
    provider: openai                   # any langchain init_chat_model provider
    model: gpt-4o-mini
    api_key: ${OPENAI_API_KEY}
    base_url: https://api.openai.com/v1
  debounce_seconds: 30
  max_facts: 100
  # callbacks / should_keep_hidden_message: programmatic (cannot come from
  # YAML); the host factory injects them via from_config. Set programmatically
  # only if overriding the host defaults.
```
