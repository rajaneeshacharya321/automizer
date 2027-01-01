package com.rajaneesh.automizer

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class UpdaterAssetPolicyTest {
    @Test fun acceptsExpectedAssetFilename() {
        assertTrue(isDesiredUpdateAsset("automizer-node.apk", "", "automizer-node.apk"))
    }

    @Test fun acceptsExpectedReleaseAssetLabelWhenFilenameDiffers() {
        assertTrue(isDesiredUpdateAsset("app-node-release.apk", "automizer-node.apk", "automizer-node.apk"))
    }

    @Test fun rejectsWrongEdition() {
        assertFalse(isDesiredUpdateAsset("app-controller-release.apk", "automizer.apk", "automizer-node.apk"))
    }
}
