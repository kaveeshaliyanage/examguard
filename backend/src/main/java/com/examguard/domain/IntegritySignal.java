package com.examguard.domain;

public enum IntegritySignal {
    FOCUS_LOSS,
    FOCUS_RETURN,
    VISIBILITY_HIDDEN,
    // Informational signals: recorded for review, never a strike.
    FULLSCREEN_EXIT,
    // Retired: never emitted and refused by IntegrityService (no camera, gaze or sound monitoring
    // during an attempt). Kept only so a legacy row still maps.
    GAZE_AWAY,
    GAZE_RETURN,
    CAMERA_LOST,
    NOISE_HIGH,
    NETWORK_LOST,
    NETWORK_RESTORED
}
