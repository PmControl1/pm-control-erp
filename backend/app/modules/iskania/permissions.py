"""Permission keys of the payment-request module.

Reading, uploading and correcting a request reuse the finance keys
(``finance.read`` / ``finance.create`` / ``finance.update``), so a role that
may work with invoices may work with payment requests and nothing new has to be
granted to start. Two steps are binding and get keys of their own, so they can
be delegated or withheld separately from ordinary editing:

* ``iskania.issue`` - confirm a reviewed request: freeze it, give it a number
  and generate its PDF and register row. EDITOR, because the engineer who
  reviewed the scans is the person who confirms them.
* ``iskania.publish`` - write to the official register (live mode) or replace a
  published revision. MANAGER, beside the other financial commitments.

Project settings are administrator-only and use ``RequireRole("admin")``
rather than a permission key, because enabling a project decides what every
engineer on it can issue.
"""

from app.core.permissions import Role, permission_registry

ISSUE = "iskania.issue"
PUBLISH = "iskania.publish"

READ = "finance.read"
CREATE = "finance.create"
UPDATE = "finance.update"


def register_iskania_permissions() -> None:
    """Register the module's own keys; the finance keys are registered by finance."""
    permission_registry.register_module_permissions(
        "iskania",
        {
            "iskania.issue": Role.EDITOR,
            "iskania.publish": Role.MANAGER,
        },
    )
