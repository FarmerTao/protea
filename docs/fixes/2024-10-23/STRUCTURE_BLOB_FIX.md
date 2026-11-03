# Structure Blob Format Bug Fix

## Problem Summary

The blob storage refactor broke two critical functions:

1. **Foldseek structure retrieval**: Code expects `ref["path"]` but new records only have `ref["sha256"]` → KeyError
2. **Idempotent retry validation**: evolution.py compares old `{"sha256": "..."}` against new `{"path": "...", "sha256": "..."}` → "different evidence" error

## Root Cause

**evidence.py:160** - New structure records store only hash:
```python
structure = {"sha256": structure_hash}
```

**evolution.py:180** - Old code expects path + hash:
```python
expected_structure = {"path": str(path), "sha256": hashlib.sha256(...).hexdigest()}
```

When comparing at evolution.py:201, `{"sha256": "abc"}` ≠ `{"path": "/...", "sha256": "abc"}` even though content is identical.

## Fixes Applied

### 1. evolution.py - Use sha256-only format (line 180)

**Before:**
```python
expected_structure = {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
```

**After:**
```python
# Use sha256-only format matching evidence.py's blob storage
expected_structure = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
```

**Effect:** Idempotent retry now compares `{"sha256": "abc"}` == `{"sha256": "abc"}` ✅

---

### 2. protein.py - Add evidence_store parameter + backward compatibility (lines 207-262)

**Before:**
```python
def __init__(self, executable: str = "foldseek", *, timeout: int = 120, threads: int = 2):
    ...

# Line 240: Crashes on new format
source = Path(ref["path"])  # KeyError if "path" not present
```

**After:**
```python
def __init__(self, executable: str = "foldseek", *, timeout: int = 120, threads: int = 2, evidence_store=None):
    self.evidence_store = evidence_store
    ...

# Support both formats
if "path" in ref:
    # Old format: direct path reference
    source = Path(ref["path"])
    data = source.read_bytes()
    suffix = source.suffix
else:
    # New format: blob store reference - materialize via evidence_store
    if self.evidence_store is None:
        raise RuntimeError("Structure uses blob storage. Pass evidence_store to FoldseekSearch.")
    source = self.evidence_store.get_structure_path(memory_id, output_dir=...)
    data = source.read_bytes()
    suffix = source.suffix

# Verify hash matches
if hashlib.sha256(data).hexdigest() != ref["sha256"]:
    raise ValueError(f"Structure changed for memory {memory_id}")
```

**Effect:**
- Old records with `{"path": "...", "sha256": "..."}` continue working
- New records with `{"sha256": "..."}` materialize from blob store via `get_structure_path()`
- Hash verification catches any corruption

---

## Unified Structure Reference Format

Going forward, all structure references use **sha256-only format**:

```python
structure = {"sha256": "abc123..."}
```

**Retrieval:** Use `EvidenceStore.get_structure_path(memory_id)` which:
- Returns `Path(structure["path"])` for legacy records
- Extracts from `blob_store.get(sha256)` for new records
- Caches to `staging/structures/{sha256}.cif` to avoid repeated extraction

**Comparison:** Use content hash only:
```python
# Correct
record["structure"]["sha256"] == expected_structure["sha256"]

# Wrong (path is not stable)
record["structure"] == expected_structure
```

---

## Migration Path

### Existing Deployments

1. **Evidence records created before this fix:**
   - Old format: `{"path": "/abs/path", "sha256": "..."}`
   - Still readable via backward compatibility in FoldseekSearch
   - Use `storage_cli.migrate_structures()` to convert to new format

2. **Evidence records created after evidence.py blob change but before this fix:**
   - New format: `{"sha256": "..."}`
   - Were breaking Foldseek → now fixed
   - Were breaking idempotent retries → now fixed

### Code That Consumes Structures

**Always use `get_structure_path()`:**
```python
# Correct
structure_file = evidence_store.get_structure_path(memory_id)
foldseek_search = FoldseekSearch(evidence_store=evidence_store)

# Wrong (will break on new format)
structure_file = Path(record["structure"]["path"])  # KeyError
```

**When comparing structures:**
```python
# Correct - compare content hash only
if record["structure"]["sha256"] == expected_sha256:
    ...

# Wrong - path is not stable across systems
if record["structure"] == {"path": "...", "sha256": "..."}:
    ...
```

---

## Testing Checklist

- [ ] Create evidence record with structure → verifies new format stores correctly
- [ ] Call `observe()` twice with same structure → verifies idempotent retry accepts same hash
- [ ] Call `observe()` twice with different structures → verifies it rejects different content
- [ ] Foldseek search on new-format record → verifies blob materialization works
- [ ] Foldseek search on old-format record → verifies backward compatibility
- [ ] Run `test_evolution.py` → verifies idempotent retry logic

---

## Files Changed

1. `src/protein_memory/memory/evolution.py:180` - Use sha256-only format for structure comparison
2. `src/protein_memory/retrieval/protein.py:207-262` - Add evidence_store parameter + backward compatibility
3. `src/protein_memory/storage/evidence.py:228-263` - `get_structure_path()` already existed, now properly used

---

## Status

✅ **Idempotent retry fix:** evolution.py now uses sha256-only format  
✅ **Foldseek retrieval fix:** protein.py supports both old and new formats  
✅ **Backward compatibility:** Old records with path still work  
✅ **Forward compatibility:** New records with sha256-only now work  

Ready to test.
