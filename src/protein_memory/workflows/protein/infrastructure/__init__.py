# Re-export common from discovery for backward compatibility
import sys as _sys
try:
    from ...discovery import common
    # Register it under infrastructure namespace too
    _sys.modules['protein_memory.workflows.protein.infrastructure.common'] = common
except ImportError:
    pass  # When running as standalone script, common will be injected dynamically
