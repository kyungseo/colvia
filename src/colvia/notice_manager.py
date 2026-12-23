"""Managed native notice composition; registration and emission are explicit."""
import sys
from .codec import require

def receiver(home):
    if sys.platform=='darwin':
        from .platforms.darwin_notices import DarwinNotices
        return DarwinNotices(home)
    if sys.platform=='win32':
        from .platforms.windows_notices import WindowsNotices
        return WindowsNotices(home)
    require(False,'notice-platform-not-prepared')


class NoticeScope:
    """One connected Windows notification, ending before the system call."""
    active = False

    def adopt(self, entry, authority, inventory):
        require(not hasattr(self, 'entry'), 'slot-file-changed')
        self.entry = entry
        self.store = None
        self.authority = authority
        self.inventory = inventory
        self.active = True

    def _owner(self):
        import os, threading
        require(self.entry._inventory_owner == (os.getpid(), threading.get_ident()), 'slot-file-changed')

    def close(self):
        if self.active:
            self._owner()
            self.active = False
            handles, _ = self.inventory
            self.inventory = self.store = None
            handles.close()

    def checked_slot(self, home):
        require(self.active and home is self.entry.home and home.files is self.authority.files
                and home.slots is self.authority.slots, 'slot-file-changed')
        self._owner()
        lease = self.entry._checked_lease(self.authority, home.slots, self.entry.pointer, self.inventory)
        require(lease is not None, 'runtime-selection-changed')
        return lease.verified


def send(entry, project, delivery, *, scope=None, store=None):
    from .managed_entry import ManagedAuthority, single_pass_slots
    from .notice_routes import NoticeRoutes, RoutedReceiver, UnavailableWorkspace
    from .work import WorkService
    from .delivery.service import DeliveryService
    from .delivery.notices import Notices
    import uuid

    home = entry.home
    if home.os_name == 'windows':
        from .notice_defaults import preference
        require(preference(home) != 'off', 'notice-disabled')
    root = home.authority(project).root
    if scope is None:
        authority = ManagedAuthority(root, project=project, slots=single_pass_slots(home.slots),
                                     pointer=entry.pointer, files=home.files)
        store = authority.store()
    else:
        require(scope.active and scope.entry is entry and scope.authority.root == root and
                scope.authority.project == project == store.project and not store.readonly
                and not store.db.in_transaction, 'notice-identity-mismatch')
        require(scope.store is store, 'notice-identity-mismatch')
        scope.store = None
        pointer = scope.authority.pointer_value()
        require((pointer['instance'], pointer['generation']) == (store.instance, store.generation),
                'active-generation-changed')
    try:
        service = WorkService(store, UnavailableWorkspace())
        target = receiver(home)
        from .platforms.windows_notices import WindowsNotices
        if scope is not None:
            require(isinstance(target, WindowsNotices) and target.home is home, 'notice-receiver-mismatch')
            target._notice_scope = scope
        port = RoutedReceiver(NoticeRoutes(home), target)
        return Notices(DeliveryService(service)).emit(
            operation='notice-'+uuid.uuid4().hex, delivery=delivery, port=port)
    finally:
        if scope is None:
            store.close()
        else:
            scope.close()
