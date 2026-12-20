"""Local APFS retained-original detachment adapter."""
from .managed_files import ManagedFiles

class DarwinDetach(ManagedFiles):
    def _step_port(self,step):
        from .darwin_effects import legacy_effect_volume
        legacy = legacy_effect_volume(step['native']['root']['volume'])
        return self._port(step['root'], legacy=legacy)

    def __init__(self,authority,locations):
        from ..storage.files import PosixFiles
        from .darwin_effects import DarwinEffects
        super().__init__(authority,locations,files=PosixFiles(),effects=DarwinEffects)
