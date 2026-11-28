"""Internal audit services for the critical-change audit trail.

The service is imported lazily by the capture layer (mixin, hooks and
redaction override model) so models/core loads without a services dependency;
module import order is models/core first, then this package.
"""

from . import sgc_audit_internal_service