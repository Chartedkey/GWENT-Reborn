// Report only whether the runner offers a default CoreAudio output.
#include <CoreAudio/CoreAudio.h>
#include <stdio.h>
int main(void) {
    AudioObjectPropertyAddress addr = {
        kAudioHardwarePropertyDefaultOutputDevice, kAudioObjectPropertyScopeGlobal,
        kAudioObjectPropertyElementMain
    };
    AudioDeviceID id = kAudioObjectUnknown;
    UInt32 size = sizeof(id);
    OSStatus err = AudioObjectGetPropertyData(kAudioObjectSystemObject,
        &addr, 0, NULL, &size, &id);
    printf("CoreAudio status=%d default_output=%s\n", (int)err,
        err ? "unknown" : id == kAudioObjectUnknown ? "absent" : "present");
    return 0;
}
