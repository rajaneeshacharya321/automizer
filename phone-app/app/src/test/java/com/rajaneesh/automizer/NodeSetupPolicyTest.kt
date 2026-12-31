package com.rajaneesh.automizer

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class NodeSetupPolicyTest {
    @Test fun setupRequiresPersistentStorageReadGrant() {
        assertFalse(NodeSetupPolicy.canFinish(storageRead = false, canInstallUpdates = true))
    }

    @Test fun setupRequiresUpdateInstallPermission() {
        assertFalse(NodeSetupPolicy.canFinish(storageRead = true, canInstallUpdates = false))
    }

    @Test fun setupCompletesWhenBothRequiredGrantsAreVerified() {
        assertTrue(NodeSetupPolicy.canFinish(storageRead = true, canInstallUpdates = true))
    }
}
