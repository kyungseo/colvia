"""Native NTFS integration using common reviewed-file semantics."""
from .managed_files import ManagedFiles,ManagedConnect
from .windows_effects import WindowsEffects
from ..storage.windows import WindowsFiles

class WindowsDetach(ManagedFiles):
    def __init__(self,authority,locations,*,files=None,effects=WindowsEffects):
        super().__init__(authority,locations,files=files or WindowsFiles(),effects=effects)

class WindowsConnect(ManagedConnect,WindowsDetach):
    def _step_port(self,step):
        if (not self.replace_locator and step['root']=='project' and step['role']=='entry'
                and self.locations.get('locator')==self.locations['project']
                and step['path']=='AGENTS.md' and step['native']['items'][0]['pre_native'] is not None):
            return self._port('project',connect_agents=True)
        return super()._step_port(step)

class WindowsRebind(WindowsConnect):
    replace_locator=True
