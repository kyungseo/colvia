"""Create genuine v1-v3 plans for upgrade regression cases."""
from unittest.mock import patch
from colvia.work import WorkService


def _legacy_environment(self,payload,observed):
    from colvia import outside_review as outside
    # A new baseline needs its own proofs. Only carry the requested plan.
    payload={k:payload[k] for k in ('work','workspace','title','goal','scope','checks','excludes')}
    scope=payload['scope']
    if observed.topology.kind == 'git':
        from colvia.git_registration import registered_origin
        payload = dict(payload, git_basis=outside.git_basis(self.workspace),
                       git_origin=registered_origin(self.workspace.git))
    from colvia.configuration_evidence import capture as capture_settings
    evidence = capture_settings(self.workspace.root, observed.snapshot.entries, frozenset(scope))
    if evidence:
        payload = dict(payload, settings_evidence=evidence)
    return payload


def legacy_plan(case):
    patcher = patch.object(WorkService,'_plan_environment',_legacy_environment)
    patcher.start()
    case.addCleanup(patcher.stop)
