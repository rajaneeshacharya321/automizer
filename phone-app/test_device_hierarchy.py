import unittest

from device_hierarchy import (
    CONTROLLER,
    NODE,
    DEVICE_CONTROL,
    STORAGE_READ,
    STORAGE_WRITE,
    ADB_SHELL,
    DeviceIdentity,
    HierarchyError,
    authorize,
    may_control,
    may_read_storage,
    may_write_storage,
    may_run_adb_shell,
)


class DeviceHierarchyTests(unittest.TestCase):
    def setUp(self):
        self.pc_controller = DeviceIdentity("pc-controller-001", "pc", CONTROLLER)
        self.phone_controller = DeviceIdentity("phone-controller-001", "android", CONTROLLER)
        self.pc_node = DeviceIdentity("pc-node-001", "pc", NODE)
        self.phone_node = DeviceIdentity("phone-node-001", "android", NODE)

    def test_controller_can_access_node_only_for_granted_capabilities(self):
        grants = frozenset({DEVICE_CONTROL, STORAGE_READ})
        self.assertTrue(may_control(self.pc_controller, self.phone_node, target_grants=grants))
        self.assertTrue(may_read_storage(self.pc_controller, self.phone_node, target_grants=grants))
        self.assertFalse(may_write_storage(self.pc_controller, self.phone_node, target_grants=grants))

    def test_adb_shell_is_a_separate_controller_to_node_grant(self):
        grants = frozenset({DEVICE_CONTROL, STORAGE_READ})
        self.assertFalse(may_run_adb_shell(self.pc_controller, self.phone_node,
                                           target_grants=grants))
        adb_grants = grants | {ADB_SHELL}
        self.assertTrue(may_run_adb_shell(self.pc_controller, self.phone_node,
                                          target_grants=adb_grants))
        self.assertFalse(may_run_adb_shell(self.phone_node, self.pc_controller,
                                           target_grants=frozenset({ADB_SHELL})))

    def test_controller_peer_adb_shell_requires_mutual_link_and_scope(self):
        self.assertFalse(may_run_adb_shell(self.pc_controller, self.phone_controller,
                                           mutual_controller_link=False,
                                           peer_grants=frozenset({ADB_SHELL})))
        self.assertTrue(may_run_adb_shell(self.pc_controller, self.phone_controller,
                                          mutual_controller_link=True,
                                          peer_grants=frozenset({ADB_SHELL})))

    def test_node_cannot_control_or_read_another_node(self):
        self.assertFalse(may_control(self.pc_node, self.phone_node, target_grants=frozenset({DEVICE_CONTROL})))
        self.assertFalse(may_read_storage(self.pc_node, self.phone_node, target_grants=frozenset({STORAGE_READ})))

    def test_node_cannot_control_or_read_a_controller(self):
        self.assertFalse(may_control(self.phone_node, self.pc_controller, target_grants=frozenset({DEVICE_CONTROL})))
        self.assertFalse(may_read_storage(self.phone_node, self.pc_controller, target_grants=frozenset({STORAGE_READ})))

    def test_equal_tier_controllers_need_mutual_link_and_agreed_scope(self):
        self.assertFalse(may_control(self.pc_controller, self.phone_controller,
                                     target_grants=frozenset({DEVICE_CONTROL})))
        self.assertFalse(may_control(self.pc_controller, self.phone_controller,
                                     mutual_controller_link=True, peer_grants=frozenset({STORAGE_READ})))
        self.assertTrue(may_control(self.pc_controller, self.phone_controller,
                                    mutual_controller_link=True, peer_grants=frozenset({DEVICE_CONTROL})))

    def test_controller_peer_storage_access_is_also_mutual_and_scoped(self):
        self.assertFalse(may_read_storage(self.pc_controller, self.phone_controller,
                                          mutual_controller_link=False,
                                          peer_grants=frozenset({STORAGE_READ})))
        self.assertTrue(may_read_storage(self.pc_controller, self.phone_controller,
                                         mutual_controller_link=True,
                                         peer_grants=frozenset({STORAGE_READ})))

    def test_self_access_is_not_a_remote_hierarchy_operation(self):
        self.assertFalse(may_control(self.pc_controller, self.pc_controller,
                                     target_grants=frozenset({DEVICE_CONTROL})))

    def test_unknown_middle_tier_is_reserved_but_not_enabled(self):
        with self.assertRaises(HierarchyError):
            DeviceIdentity("future-mid-001", "pc", 50)


if __name__ == "__main__":
    unittest.main()
